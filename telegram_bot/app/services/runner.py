import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..config import Settings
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
                            sources_count=len(snapshot.sources),
                            duration_seconds=duration,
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
