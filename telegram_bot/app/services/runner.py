import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..config import Settings
from ..domain.consistency import compare_runs
from ..domain.context_analysis import (
    analyze_contexts,
    gap_search_summary,
    quality_context,
)
from ..domain.coverage import (
    apply_fact_status,
    check_coverage,
    move_coverage_before_conclusion,
    parse_topic_aspects,
    pct_from_statuses,
    strip_coverage,
)
from ..domain.deepen import write_parent_snapshot
from ..domain.facts import (
    all_facts,
    collect_distribution,
    collect_sheets,
    facts_json,
    llm_seconds,
    summarize,
)
from ..domain.grounding import (
    analyze_citations,
    annotate_report_with_grounding,
    append_references,
    count_cjk_fragments,
    ensure_sources_section,
    parse_source_map,
    remove_sources_sections,
    verify_grounding,
)
from ..domain.library import LIBRARY_FILE, LibraryPlan, load_library, resolve
from ..domain.models import (
    ProgressSnapshot,
    ResearchRequest,
    RunResult,
    RunStatus,
    Stage,
    generate_run_id,
)
from ..domain.profiles import get_profile
from ..services.deepen import suggest_aspects
from .artifacts import organize_research_task
from .aspects import resolve_aspects
from .gptr_client import BackendDisconnected, BackendError, BackendStalled, GPTRClient, classify_core_error
from .judge import judge_banner_line, judge_report
from .progress import apply_event
from .quality import (
    add_prompt_truncation_banner,
    add_sources_banner,
    check_report_quality,
    check_report_truncated,
    extract_llm_stats,
    quality_v2,
    sources_banner_line,
)

logger = logging.getLogger("researchlab-runner")

# R-5.1: the core stops a detailed run with this code when the model returns no subtopics
NO_SUBTOPICS_CODE = "no_subtopics"
NO_SUBTOPICS_MESSAGE = "Не удалось разбить тему на подтемы. Попробуйте research_report или повторите запрос."
# R-2.2: the core stops with this code when the search found no source at all (plan limit, search error)
NO_SOURCES_CODE = "no_sources"
NO_SOURCES_MESSAGE = "Поиск не дал источников (лимит или ошибка поиска). Повторите позже."


def format_yaml_metadata(
    query: str,
    profile: str,
    tone: str,
    language: str,
    report_type: str,
    date: str,
    models: Dict[str, str],
    sources_count: int,
    duration_seconds: int,
    grounding: Optional[Dict[str, Any]] = None,
    quality: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate YAML frontmatter for report.md."""
    lines = [
        "---",
        f"query: {json.dumps(query, ensure_ascii=False)}",
        f"profile: {json.dumps(profile, ensure_ascii=False)}",
        f"tone: {json.dumps(tone, ensure_ascii=False)}",
        f"language: {json.dumps(language, ensure_ascii=False)}",
        f"report_type: {json.dumps(report_type, ensure_ascii=False)}",
        f"date: {json.dumps(date, ensure_ascii=False)}",
        "models:",
    ]
    for k, v in models.items():
        lines.append(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    lines.extend([
        f"sources_count: {sources_count}",
        f"duration_seconds: {duration_seconds}",
    ])
    if grounding:
        lines.append("grounding:")
        for k, v in grounding.items():
            lines.append(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    if quality:
        lines.append("quality:")
        for k, v in quality.items():
            if k != "grounding":
                lines.append(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    library_version = ((quality or {}).get("library") or {}).get("version") if isinstance(quality, dict) else None
    if library_version:  # MP-62: the card line «Library: …»
        lines.append(f"library: {json.dumps(library_version, ensure_ascii=False)}")
    lines.extend([
        "---",
        "",
    ])
    return "\n".join(lines)



def _add_reason(quality: Dict[str, Any], reason: str) -> None:
    quality.setdefault("degraded_reasons", []).append(reason)


class ResearchRunner:
    def __init__(self, settings: Settings, gptr_client: GPTRClient) -> None:
        self.settings = settings
        self.gptr_client = gptr_client
        self.semaphore = asyncio.Semaphore(settings.max_concurrent_runs)
        self.waiting_queue: List[int] = []
        self.active_tasks: Dict[int, asyncio.Task] = {}
        self.is_shutting_down = False

    def _library_plan(self, req: "ResearchRequest") -> LibraryPlan:
        """MP-62: the plan of the run from my-docs/library.yaml; a broken file is logged and the run goes on as the user chose it."""
        my_docs = self.settings.my_docs_dir
        if req.extra_document:  # MP-52: the repeat with a file: hybrid, the user's documents and the file the user sent
            from ..domain.library import user_documents

            docs = user_documents(self.settings.my_docs_dir)
            return LibraryPlan(report_source="hybrid", document_files=list(dict.fromkeys(docs + [req.extra_document])), notes=["repeat with a document"])
        if req.parent_run_id:  # MP-50: a deepening run reads the snapshot of its parent as its one document (hybrid)
            try:
                rel = write_parent_snapshot(self.settings.outputs_dir, req.run_id or "", req.parent_run_id)
            except Exception as e:
                logger.warning(f"Parent snapshot not written: {type(e).__name__}: {e}")
                rel = None
            return LibraryPlan(report_source="hybrid", document_files=[rel] if rel else None, notes=["deepen"])
        try:
            entries = load_library(os.path.join(my_docs, LIBRARY_FILE))
            return resolve(req.query, req.report_source, entries, my_docs)
        except Exception as e:
            logger.warning(f"Library not used: {type(e).__name__}: {e}")
            return LibraryPlan(report_source="local" if req.report_source == "my_docs" else req.report_source)

    def is_running(self, user_id: int) -> bool:
        task = self.active_tasks.get(user_id)
        return task is not None and not task.done()

    def try_reserve(self, user_id: int) -> bool:
        task = self.active_tasks.get(user_id)
        if task is not None and not task.done():
            return False
        future: asyncio.Future = asyncio.Future()
        self.active_tasks[user_id] = future  # type: ignore[assignment]
        return True

    def get_queue_position(self, user_id: int) -> Optional[int]:
        if user_id in self.waiting_queue:
            return self.waiting_queue.index(user_id) + 1
        return None

    def register_placeholder(self, user_id: int) -> asyncio.Future:
        future: asyncio.Future = asyncio.Future()
        self.active_tasks[user_id] = future  # type: ignore[assignment]
        return future

    def set_task(self, user_id: int, task: asyncio.Task) -> None:
        self.active_tasks[user_id] = task

    def remove_task(self, user_id: int) -> None:
        self.active_tasks.pop(user_id, None)
        if user_id in self.waiting_queue:
            self.waiting_queue.remove(user_id)

    async def cancel(self, user_id: int) -> bool:
        task = self.active_tasks.get(user_id)
        if task and not task.done():
            task.cancel()
            try:
                await asyncio.wait({task}, timeout=10.0)
            except Exception:
                pass
            self.remove_task(user_id)
            return True
        return False

    async def run_task(
        self,
        req: ResearchRequest,
        on_progress: Optional[Callable[[ProgressSnapshot], Awaitable[None]]] = None,
        on_queue_update: Optional[Callable[[int], Awaitable[None]]] = None
    ) -> RunResult:
        user_id = req.user_id
        start_time = time.time()
        lang = self.settings.report_language
        profile = get_profile(req.profile_id, language=lang, tone=req.tone)
        snapshot = ProgressSnapshot(stage=Stage.IDLE)

        # Check semaphore / queue
        if self.semaphore.locked():
            if user_id not in self.waiting_queue:
                self.waiting_queue.append(user_id)
            pos = len(self.waiting_queue)
            snapshot = snapshot.with_stage(Stage.QUEUED)
            if on_queue_update:
                await on_queue_update(pos)

        # MP-31: aspects of the topic (parsed from the text; a model is asked only for fewer than 2)
        if not req.aspects:
            try:
                if self.settings.aspects_model_enabled:
                    req.aspects = await resolve_aspects(req.query, self.settings.ollama_base_url, self.settings.fast_llm_model, self.settings.smart_llm_model)
                else:
                    req.aspects = parse_topic_aspects(req.query)
            except Exception as e:
                logger.warning(f"Could not resolve aspects: {type(e).__name__}: {e}")
        if len(req.aspects) < 2:  # one aspect is no list: no coverage table is asked for or checked
            req.aspects = []
        library_plan = self._library_plan(req)  # MP-62: the library of primary sources (my-docs/library.yaml)
        payload = req.to_gptr_payload(profile=profile, language=lang, plan=library_plan)

        try:
            async with self.semaphore:
                if user_id in self.waiting_queue:
                    self.waiting_queue.remove(user_id)

                snapshot = snapshot.with_stage(Stage.PLANNING)
                if on_progress:
                    await on_progress(snapshot)

                async def handle_event(ev: Dict[str, Any]) -> None:
                    nonlocal snapshot
                    snapshot = apply_event(snapshot, ev)
                    if on_progress:
                        await on_progress(snapshot)

                file_paths = await self.gptr_client.run(payload=payload, on_event=handle_event)

                # Organize files
                run_id = req.run_id or generate_run_id()
                organized_files = await asyncio.to_thread(
                    organize_research_task,
                    req.query,
                    file_paths,
                    self.settings.outputs_dir,
                    run_id
                )

                if not organized_files or "md" not in organized_files:
                    return RunResult(
                        success=False,
                        status=RunStatus.FAILED,
                        error_type="ArtifactError",
                        error_message="Не удалось переместить файлы отчёта в директорию outputs/. Проверьте права и свободное место на диске.",
                        raw_paths=file_paths,
                        duration_s=time.time() - start_time
                    )

                # Read Markdown report
                report_md_path = organized_files.get("md")
                report_md_content = ""
                if report_md_path and os.path.exists(report_md_path):
                    def _read():
                        with open(report_md_path, "r", encoding="utf-8") as f:
                            return f.read()
                    report_md_content = await asyncio.to_thread(_read)

                # Validate quality on body BEFORE prepending YAML metadata (P22)
                raw_chars = len(report_md_content.strip())
                ok, err = check_report_quality(report_md_content, min_chars=self.settings.min_report_chars)
                if not ok:
                    return RunResult(
                        success=False,
                        status=RunStatus.FAILED,
                        error_type="QualityValidationError",
                        error_message=err or "Отчёт не прошёл проверку качества",
                        report_content=report_md_content,
                        organized_files=organized_files,
                        raw_paths=file_paths,
                        duration_s=time.time() - start_time,
                        report_chars=raw_chars,
                    )

                # Load gathered research context and sources from trace.json (R5)
                context_chunks: List[str] = []
                trace_sources: List[str] = []
                trace_data: Dict[str, Any] = {}
                trace_json_path = organized_files.get("json")
                if trace_json_path and os.path.exists(trace_json_path):
                    def _read_trace():
                        with open(trace_json_path, "r", encoding="utf-8") as f:
                            return json.load(f)
                    try:
                        trace_data = await asyncio.to_thread(_read_trace)
                        if isinstance(trace_data, dict):
                            raw_ctx = trace_data.get("content", {}).get("context")
                            if isinstance(raw_ctx, list):
                                context_chunks = [c for c in raw_ctx if isinstance(c, str)]
                            elif isinstance(raw_ctx, str):
                                context_chunks = [raw_ctx]
                            raw_srcs = trace_data.get("content", {}).get("sources", []) or trace_data.get("sources", [])
                            if isinstance(raw_srcs, list):
                                trace_sources = [s for s in raw_srcs if isinstance(s, str)]
                    except Exception as e:
                        logger.warning(f"Could not load context from trace {trace_json_path}: {e}")

                all_sources = list(snapshot.sources) or trace_sources
                if not all_sources:
                    local_sources = set()
                    for chunk in context_chunks:
                        for src_match in re.findall(r"^[ \t]*(?:\[\d+\]\s*)?Source:\s*([^\n\r|]+?)(?:\s+\|[^\n\r]*)?$", chunk, re.M):
                            s = src_match.strip()
                            if s:
                                local_sources.add(s)
                    output_val = trace_data.get("content", {}).get("output") if isinstance(trace_data, dict) else None
                    if isinstance(output_val, str) and output_val.strip() and not output_val.startswith("http"):
                        local_sources.add(output_val.strip())
                    if local_sources:
                        all_sources = sorted(list(local_sources))

                # MP-20: numbered sources. With a source map from the core the model's own sources section (if any)
                # is dropped before validation and `## References` is built from the map at the end.
                source_map: Dict[int, str] = {}
                citations: Dict[str, Any] = {}
                if isinstance(trace_data, dict):
                    source_map = parse_source_map((trace_data.get("content") or {}).get("source_map"))
                if source_map:
                    report_md_content, removed_sections = remove_sources_sections(report_md_content)
                    citations = {**analyze_citations(report_md_content, source_map), "model_refs_removed": removed_sections > 0}
                    all_sources = [source_map[n] for n in sorted(source_map)]

                # D4: Count CJK fragments as metric (C2 translation removed)
                cjk_count = count_cjk_fragments(report_md_content)
                cjk_before = cjk_count
                cjk_after = cjk_count

                # G5: Check if report was truncated before sources / conclusions
                is_truncated, trunc_reasons = check_report_truncated(report_md_content)
                run_status = RunStatus.DEGRADED if is_truncated else RunStatus.COMPLETED

                # MP-31: the `## Coverage` table must list every aspect; missing ones are appended (the table is not read by the fact check)
                coverage_info: Dict[str, Any] = {}
                sheets = collect_sheets(trace_data)
                if req.aspects:
                    report_md_content, coverage_move = move_coverage_before_conclusion(report_md_content)  # R-4.1
                    report_md_content, coverage_info = check_coverage(report_md_content, req.aspects)
                    coverage_info["position_before"], coverage_info["position_after"] = coverage_move["before"], coverage_move["after"]
                    coverage_info["overridden"] = []
                    if sheets and all_facts(sheets) and coverage_info.get("has_section"):  # MP-30: the status comes from the sheet, not from the model
                        report_md_content, coverage_info["overridden"], final = apply_fact_status(report_md_content, req.aspects, all_facts(sheets))
                        coverage_info["matched"] = {**coverage_info.get("matched", {}), **final}
                        coverage_info["coverage_pct"] = pct_from_statuses(coverage_info["matched"], len(req.aspects))

                # Grounding verification and inline annotations (R1-R3, R7, E4, G5)
                grounding_res = verify_grounding(strip_coverage(report_md_content), context_chunks, source_map)
                if (grounding_res.ungrounded_facts or grounding_res.grounded_elsewhere or grounding_res.uncited_numbers
                        or grounding_res.code_ungrounded or is_truncated):
                    report_md_content = annotate_report_with_grounding(
                        report_md_content,
                        grounding_res.ungrounded_facts,
                        cjk_count_after=cjk_after,
                        is_truncated=is_truncated,
                        truncation_reasons=trunc_reasons,
                        elsewhere_facts=grounding_res.grounded_elsewhere,
                        uncited_numbers=grounding_res.uncited_numbers,
                        code_ungrounded=grounding_res.code_ungrounded,
                    )

                # Deterministic sources list appended if missing (R4/P15, C4, D3)
                if source_map:
                    report_md_content = append_references(report_md_content, source_map)
                else:
                    report_md_content = ensure_sources_section(report_md_content, all_sources)

                grounding_dict = {
                    "rate": grounding_res.grounding_rate,
                    "verified_count": len(grounding_res.verified_facts),
                    "ungrounded_count": len(grounding_res.ungrounded_facts),
                    "ungrounded_facts": grounding_res.ungrounded_facts[:50],
                    "ungrounded_registers_hex": grounding_res.ungrounded_registers_hex[:50],
                    "mode": grounding_res.mode,
                    "grounded_by_cited_count": len(grounding_res.grounded_by_cited),
                    "grounded_elsewhere_count": len(grounding_res.grounded_elsewhere),
                    "grounded_elsewhere": grounding_res.grounded_elsewhere[:50],
                    "uncited_facts_count": len(grounding_res.uncited_facts),
                    "uncited_numbers": grounding_res.uncited_numbers[:50],
                    "code_ungrounded": grounding_res.code_ungrounded[:50],
                    "cjk_before": cjk_before,
                    "cjk_after": cjk_after,
                }
                quality_dict = {
                    "passed": True,
                    "truncated": is_truncated,
                    "truncation_reasons": trunc_reasons,
                    "grounding": grounding_dict,
                }
                if citations:
                    quality_dict["citations"] = citations
                # MP-11 / MP-21: composition of the context the writer got (tiers, types, stale versions, duplicates)
                if context_chunks:
                    try:
                        _content = trace_data.get("content") or {} if isinstance(trace_data, dict) else {}
                        _, ctx_summary = analyze_contexts(context_chunks, get_profile(req.profile_id), _content.get("source_map"))
                        quality_dict["context"] = quality_context(ctx_summary, _content.get("context_stats"))
                    except Exception as e:
                        logger.warning(f"Could not compute context metrics: {e}")
                # MP-14: the second search pass on the gaps of the fact sheet (counters from the core; absent when it did not run)
                if isinstance(trace_data, dict):
                    _gap = gap_search_summary((trace_data.get("content") or {}).get("context_stats"))
                    if _gap is not None:
                        quality_dict["gap_search"] = _gap
                # MP-03: prompt size from the core's llm_calls trace; absent for an old core
                llm_stats = extract_llm_stats(trace_data, self.settings.ollama_num_ctx)
                quality_dict.update(llm_stats)
                if llm_stats.get("prompt_truncation_risk"):
                    report_md_content = add_prompt_truncation_banner(
                        report_md_content, llm_stats["max_prompt_tokens"], self.settings.ollama_num_ctx
                    )

                # MP-42 / MP-45: stale and weak cited sources, quality gates v2 (no citations in a numbered run = degraded)
                try:
                    v2 = quality_v2(report_md_content, context_chunks, source_map, citations.get("cited", []),
                                    len(grounding_res.uncited_facts), quality_dict.get("context"))  # type: ignore[arg-type]
                    banner_line = sources_banner_line(v2["stale_sources"], v2["weak_sources"])
                    report_md_content = add_sources_banner(report_md_content, banner_line)
                    quality_dict.update(v2)
                    if source_map and v2["citations_per_1k"] == 0:
                        _add_reason(quality_dict, "no_citations")
                        run_status = RunStatus.DEGRADED
                except Exception as e:
                    logger.warning(f"Could not compute quality v2: {e}")

                # MP-31: aspects, coverage_pct, the rows the validator added; no section = degraded (not failed)
                if req.aspects:
                    quality_dict["aspects"] = list(req.aspects)
                    if library_plan.library is not None:  # MP-62: version, files, missing (and the card line `library:`)
                        quality_dict["library"] = library_plan.library
                    quality_dict["coverage_pct"] = coverage_info.get("coverage_pct")
                    quality_dict["coverage"] = {k: coverage_info.get(k) for k in ("has_section", "position", "position_before", "position_after", "matched",
                                                                                  "added", "extra", "unknown_status", "overridden")}
                    if not coverage_info.get("has_section"):
                        _add_reason(quality_dict, "no_coverage")
                        run_status = RunStatus.DEGRADED

                # MP-30: fact sheets of the core (facts.json next to report.md); a sheet that failed or came back empty = no_fact_sheet (degraded)
                if self.settings.fact_sheet_enabled:
                    fs = summarize(sheets, True)
                    fs["fact_sheet"]["seconds"] = llm_seconds(trace_data, "fact_sheet") or fs["fact_sheet"]["seconds"]
                    quality_dict.update(fs)
                    if sheets and report_md_path:
                        facts_path = os.path.join(os.path.dirname(report_md_path), "facts.json")
                        try:
                            await asyncio.to_thread(lambda: open(facts_path, "w", encoding="utf-8").write(json.dumps(facts_json(run_id, sheets, collect_distribution(trace_data)), ensure_ascii=False, indent=1)))
                        except Exception as e:
                            logger.warning(f"Could not write facts.json: {e}")
                    # MP-43: the second run of the same topic: the diff of the two fact sheets (quality.consistency, the message after the run)
                    if req.repeat_of and report_md_path:
                        quality_dict["consistency"] = await asyncio.to_thread(
                            compare_runs, self.settings.outputs_dir, req.repeat_of, os.path.dirname(report_md_path)
                        )
                    if not sheets or fs["fact_sheet"]["failed"]:
                        _add_reason(quality_dict, "no_fact_sheet")
                        run_status = RunStatus.DEGRADED

                # MP-50: the aspects offered for deepening (quality.deepen): a short model call, the Coverage rows when it fails
                try:
                    deepen_aspects, deepen_src = await suggest_aspects(
                        report_md_content, all_facts(sheets) if sheets else [], self.settings.ollama_base_url, self.settings.smart_llm_model
                    )
                except Exception as e:
                    logger.warning(f"Deepen offer failed: {type(e).__name__}: {e}")
                    deepen_aspects, deepen_src = [], "none"
                quality_dict["deepen"] = deepen_aspects
                quality_dict["deepen_source"] = deepen_src

                # MP-41: claim judge, an experiment behind JUDGE_ENABLED (off by default); never changes the text of the report, never fails the run
                if self.settings.judge_enabled and source_map:
                    try:
                        judge = await judge_report(
                            report_md_content, context_chunks, source_map, base_url=self.settings.ollama_base_url, model=self.settings.judge_model,
                            think=self.settings.judge_think, timeout_s=self.settings.judge_timeout_s, profile=get_profile(req.profile_id))
                        quality_dict["judge"] = judge
                        quality_dict["judge_unsupported"] = judge["unsupported"]
                        report_md_content = add_sources_banner(report_md_content, judge_banner_line(judge))
                    except Exception as e:  # Ollama down, bad answer: the report goes out as it is
                        logger.warning(f"Judge failed: {type(e).__name__}: {e}")
                        quality_dict["judge"] = {"model": self.settings.judge_model, "error": f"{type(e).__name__}: {e}"[:300]}

                # Prepend YAML frontmatter if not already present (only for validated reports)
                if report_md_path and os.path.exists(report_md_path):
                    if not report_md_content.strip().startswith("---"):
                        duration = int(time.time() - start_time)
                        models_dict = {
                            "smart": self.settings.smart_llm_model,
                            "fast": self.settings.fast_llm_model,
                            "strategic": self.settings.strategic_llm_model,
                            "embedding": self.settings.ollama_embedding_model,
                        }
                        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        frontmatter = format_yaml_metadata(
                            query=req.query,
                            profile=req.profile_id,
                            tone=req.tone,
                            language=lang,
                            report_type=req.report_type,
                            date=now_iso,
                            models=models_dict,
                            sources_count=len(all_sources),
                            duration_seconds=duration,
                            grounding={
                                "rate": grounding_res.grounding_rate,
                                "verified_count": len(grounding_res.verified_facts),
                                "ungrounded_count": len(grounding_res.ungrounded_facts),
                                "cjk_before": cjk_before,
                                "cjk_after": cjk_after,
                            },
                            quality=quality_dict,
                        )
                        report_md_content = f"{frontmatter}\n{report_md_content}"

                    def _write():
                        with open(report_md_path, "w", encoding="utf-8") as f:
                            f.write(report_md_content)
                    await asyncio.to_thread(_write)

                return RunResult(
                    success=True,
                    status=run_status,
                    report_content=report_md_content,
                    organized_files=organized_files,
                    raw_paths=file_paths,
                    duration_s=time.time() - start_time,
                    report_chars=raw_chars,
                    grounding=grounding_dict,
                    quality=quality_dict,
                )


        except asyncio.CancelledError:
            logger.info(f"Research run for user {user_id} cancelled.")
            return RunResult(
                success=False,
                status=RunStatus.CANCELLED,
                error_type="CancelledError",
                error_message="Исследование было остановлено пользователем или системой",
                duration_s=time.time() - start_time
            )
        except BackendError as e:
            logger.error(f"Backend error for user {user_id}: {type(e).__name__}: {e}")
            no_subtopics = str(e).startswith(NO_SUBTOPICS_CODE)
            no_sources = str(e).startswith(NO_SOURCES_CODE)
            if no_subtopics:
                error_type, error_message = "Нет подтем", NO_SUBTOPICS_MESSAGE
            elif no_sources:
                error_type, error_message = "Нет источников", NO_SOURCES_MESSAGE
            else:
                error_type, error_message = type(e).__name__, str(e)
            # B9-1: the core reports a failed task as `search_cache_miss: …` or `core_error: …`; the reason goes to quality
            core_code = classify_core_error(str(e))
            core_quality: Optional[Dict[str, Any]] = {"core_error": core_code, "core_error_detail": str(e)[:200]} if core_code else None
            return RunResult(
                success=False,
                status=RunStatus.FAILED,
                error_type=error_type,
                error_message=error_message,
                duration_s=time.time() - start_time,
                quality=core_quality or {},
            )
        except (BackendDisconnected, BackendStalled, asyncio.TimeoutError) as e:
            logger.error(f"Backend error for user {user_id}: {type(e).__name__}: {e}")
            return RunResult(
                success=False,
                status=RunStatus.FAILED,
                error_type=type(e).__name__,
                error_message=str(e),
                duration_s=time.time() - start_time
            )
        except Exception as e:
            logger.error(f"Unexpected error in runner for user {user_id}: {e}", exc_info=True)
            return RunResult(
                success=False,
                status=RunStatus.FAILED,
                error_type=type(e).__name__,
                error_message=str(e),
                duration_s=time.time() - start_time
            )
        finally:
            if user_id in self.waiting_queue:
                self.waiting_queue.remove(user_id)

    async def shutdown(self) -> None:
        self.is_shutting_down = True
        tasks_to_wait = []
        for user_id, task in list(self.active_tasks.items()):
            if task and not task.done():
                task.cancel()
                tasks_to_wait.append(task)
        if tasks_to_wait:
            await asyncio.wait(tasks_to_wait, timeout=5.0)
