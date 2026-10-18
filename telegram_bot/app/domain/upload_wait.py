"""MP-52: the wait for a document after «📎 Добавить документ и повторить».

One pending wait per user: the run it repeats, the message with the prompt, and the time it expires (UPLOAD_WAIT_S, 10 minutes). The wait
is taken by the first document of the user inside the time (of an allowed type: PDF, MD or TXT); a document of another type keeps the
wait; /cancel and the cancel button drop it; an expired wait is as if it had never been armed.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Dict, Optional

UPLOAD_WAIT_S = 600.0
ALLOWED_EXT = (".pdf", ".md", ".txt")


@dataclass
class PendingUpload:
    run_id: str
    chat_id: int
    prompt_message_id: int
    expires_at: float


def allowed_type(file_name: Optional[str]) -> bool:
    return os.path.splitext(file_name or "")[1].lower() in ALLOWED_EXT


class UploadWait:
    def __init__(self, ttl_s: float = UPLOAD_WAIT_S) -> None:
        self.ttl_s = ttl_s
        self._pending: Dict[int, PendingUpload] = {}

    def arm(self, user_id: int, run_id: str, chat_id: int, prompt_message_id: int, now: Optional[float] = None) -> PendingUpload:
        now = time.monotonic() if now is None else now
        entry = PendingUpload(run_id=run_id, chat_id=chat_id, prompt_message_id=prompt_message_id, expires_at=now + self.ttl_s)
        self._pending[user_id] = entry
        return entry

    def get(self, user_id: int, now: Optional[float] = None) -> Optional[PendingUpload]:
        """The live wait of the user; an expired one is dropped and gives None."""
        now = time.monotonic() if now is None else now
        entry = self._pending.get(user_id)
        if entry is None:
            return None
        if now >= entry.expires_at:
            self._pending.pop(user_id, None)
            return None
        return entry

    def has(self, user_id: int, now: Optional[float] = None) -> bool:
        return self.get(user_id, now) is not None

    def take(self, user_id: int, now: Optional[float] = None) -> Optional[PendingUpload]:
        entry = self.get(user_id, now)
        if entry is not None:
            self._pending.pop(user_id, None)
        return entry

    def cancel(self, user_id: int) -> bool:
        return self._pending.pop(user_id, None) is not None


upload_wait = UploadWait()  # the bot's one instance (the handlers of documents, research and base share it)
