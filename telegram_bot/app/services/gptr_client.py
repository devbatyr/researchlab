import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

import websockets
import websockets.exceptions

logger = logging.getLogger("researchlab-gptr-client")


class BackendError(Exception):
    """Raised when GPT-Researcher backend sends type == 'error'."""
    pass


class BackendDisconnected(Exception):
    """Raised when GPT-Researcher backend closes connection prematurely or without path."""
    pass


class BackendStalled(Exception):
    """Raised when idle timeout expires waiting for data from GPT-Researcher backend."""
    pass


class GPTRClient:
    def __init__(
        self,
        ws_url: str,
        idle_timeout_s: float = 1800.0,
        total_timeout_s: float = 14400.0,
        max_size_mb: int = 50
    ) -> None:
        self.ws_url = ws_url
        self.idle_timeout_s = idle_timeout_s
        self.total_timeout_s = total_timeout_s
        self.max_size_bytes = max_size_mb * 1024 * 1024

    async def run(
        self,
        payload: Dict[str, Any],
        on_event: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None
    ) -> Dict[str, str]:
        path_received = False
        file_paths: Dict[str, str] = {}

        async with asyncio.timeout(self.total_timeout_s):
            async with websockets.connect(
                self.ws_url,
                max_size=self.max_size_bytes,
                ping_interval=None,
                close_timeout=120
            ) as ws:
                await ws.send(f"start {json.dumps(payload)}")

                while True:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=self.idle_timeout_s)
                    except asyncio.TimeoutError:
                        raise BackendStalled(
                            f"Превышен idle-таймаут ожидания данных от ядра ({int(self.idle_timeout_s)} с)"
                        )
                    except websockets.exceptions.ConnectionClosed as cc:
                        close_code = getattr(getattr(cc, "rcvd", None), "code", getattr(cc, "code", "unknown"))
                        close_reason = getattr(getattr(cc, "rcvd", None), "reason", getattr(cc, "reason", "не указана"))
                        raise BackendDisconnected(
                            f"Соединение с ядром закрыто (код: {close_code}, причина: {close_reason or 'не указана'})"
                        )

                    try:
                        data = json.loads(raw)
                    except Exception:
                        continue

                    msg_type = data.get("type")

                    if msg_type == "error":
                        error_out = data.get("output", "Неизвестная ошибка бэкенда")
                        raise BackendError(str(error_out))

                    if msg_type == "path":
                        file_paths = data.get("output", {})
                        path_received = True
                        break

                    if on_event:
                        try:
                            await on_event(data)
                        except Exception as e:
                            logger.debug(f"Error in on_event callback: {e}")

        if not path_received or not file_paths:
            raise BackendDisconnected(
                "Соединение завершено без получения файлов отчета (сообщение 'path' не получено)"
            )

        return file_paths
