import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import aiohttp

from ..config import Settings
from ..domain.grounding import (
    annotate_report_with_grounding,
    count_cjk_fragments,
    ensure_sources_section,
    mark_cjk_fragments,
    verify_grounding,
)
from ..domain.language import detect_language
from ..domain.models import ProgressSnapshot, ResearchRequest, RunResult, RunStatus, Stage, generate_run_id
from ..domain.profiles import get_profile
from .artifacts import organize_research_task
from .gptr_client import BackendDisconnected, BackendError, BackendStalled, GPTRClient
from .progress import apply_event
from .quality import check_report_quality

logger = logging.getLogger("researchlab-runner")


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
    lines.extend([
        "---",
        "",
    ])
    return "\n".join(lines)



class ResearchRunner:
    def __init__(self, settings: Settings, gptr_client: GPTRClient) -> None:
        self.settings = settings
        self.gptr_client = gptr_client
        self.semaphore = asyncio.Semaphore(settings.max_concurrent_runs)
        self.waiting_queue: List[int] = []
        self.active_tasks: Dict[int, asyncio.Task] = {}
        self.is_shutting_down = False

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
        lang = detect_language(req.query)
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

        payload = req.to_gptr_payload(profile=profile, language=lang)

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

                # Rule C2: Translate CJK blocks via FAST model
                report_md_content, cjk_before, cjk_after = await self.translate_report_cjk(
                    report_md_content, target_lang=lang
                )

                # Grounding verification and inline annotations (R1-R3, R7, C2)
                grounding_res = verify_grounding(report_md_content, context_chunks)
                if grounding_res.ungrounded_facts or cjk_after > 0:
                    report_md_content = annotate_report_with_grounding(
                        report_md_content, grounding_res.ungrounded_facts, cjk_count_after=cjk_after
                    )

                # Deterministic sources list appended if missing (R4/P15, C4)
                report_md_content = ensure_sources_section(report_md_content, all_sources)

                grounding_dict = {
                    "rate": grounding_res.grounding_rate,
                    "verified_count": len(grounding_res.verified_facts),
                    "ungrounded_count": len(grounding_res.ungrounded_facts),
                    "ungrounded_facts": grounding_res.ungrounded_facts[:50],
                    "ungrounded_registers_hex": grounding_res.ungrounded_registers_hex[:50],
                    "cjk_before": cjk_before,
                    "cjk_after": cjk_after,
                }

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
                        )
                        report_md_content = f"{frontmatter}\n{report_md_content}"

                    def _write():
                        with open(report_md_path, "w", encoding="utf-8") as f:
                            f.write(report_md_content)
                    await asyncio.to_thread(_write)

                return RunResult(
                    success=True,
                    status=RunStatus.COMPLETED,
                    report_content=report_md_content,
                    organized_files=organized_files,
                    raw_paths=file_paths,
                    duration_s=time.time() - start_time,
                    report_chars=raw_chars,
                    grounding=grounding_dict,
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
        except (BackendError, BackendDisconnected, BackendStalled, asyncio.TimeoutError) as e:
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

    async def translate_report_cjk(
        self,
        report_md: str,
        target_lang: str = "russian",
    ) -> Tuple[str, int, int]:
        """Rule C2: Translate paragraphs/cells with CJK using the FAST model."""
        cjk_before = count_cjk_fragments(report_md)
        if cjk_before == 0:
            return report_md, 0, 0

        logger.info(
            f"Report contains {cjk_before} CJK fragments; "
            f"translating via FAST model ({self.settings.fast_llm_model})"
        )
        blocks = report_md.split("\n\n")
        new_blocks = []

        lang_name = "русский язык" if target_lang == "russian" else "English"
        system_prompt = (
            f"Переведи следующий фрагмент отчёта на {lang_name}. "
            "Сохраняй технические термины, регистры, имена функций, код и Markdown-разметку без изменений. "
            "Верни ТОЛЬКО переведённый текст без каких-либо пояснений и вводных слов."
        )

        async with aiohttp.ClientSession() as session:
            for block in blocks:
                if count_cjk_fragments(block) > 0 and not block.strip().startswith("```"):
                    try:
                        payload = {
                            "model": self.settings.fast_llm_model,
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": block},
                            ],
                            "stream": False,
                        }
                        url = f"{self.settings.ollama_base_url.rstrip('/')}/api/chat"
                        async with session.post(
                            url,
                            json=payload,
                            timeout=aiohttp.ClientTimeout(total=90),
                        ) as resp:
                            if resp.status == 200:
                                res_json = await resp.json()
                                translated_text = res_json.get("message", {}).get("content", "").strip()
                                if translated_text:
                                    block = translated_text
                            else:
                                logger.warning(f"Ollama translation returned HTTP {resp.status}")
                    except Exception as e:
                        logger.warning(f"Failed to translate CJK block with FAST model: {e}")

                new_blocks.append(block)

        translated_md = "\n\n".join(new_blocks)
        cjk_after = count_cjk_fragments(translated_md)
        if cjk_after > 0:
            translated_md = mark_cjk_fragments(translated_md)

        logger.info(f"CJK translation completed: {cjk_before} -> {cjk_after} fragments")
        return translated_md, cjk_before, cjk_after
