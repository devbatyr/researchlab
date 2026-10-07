import os
from dataclasses import dataclass
from typing import List, Optional

import aiohttp


@dataclass
class HealthStatus:
    ollama_ok: bool
    ollama_status: str
    models_status: List[str]
    tavily_ok: bool
    tavily_status: str
    gptr_ok: bool
    gptr_status: str
    docs_count: int
    outputs_count: int


async def check_health(
    ollama_base_url: str,
    fast_model: str,
    smart_model: str,
    embed_model: str,
    tavily_api_key: Optional[str],
    gptr_http_url: str,
    my_docs_dir: str,
    outputs_dir: str,
    has_active_tasks: bool = False
) -> HealthStatus:
    ollama_ok = False
    ollama_status = "❌ Недоступен"
    models_status: List[str] = []
    tavily_ok = False
    tavily_status = "⚠️ Ключ TAVILY_API_KEY не задан"
    gptr_ok = False
    gptr_status = "❌ Недоступен"

    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        # 1. Check Ollama
        try:
            async with session.get(f"{ollama_base_url.rstrip('/')}/api/tags") as resp:
                if resp.status == 200:
                    ollama_ok = True
                    ollama_status = "✅ Онлайн"
                    data = await resp.json()
                    model_names = [m.get("name", "") for m in data.get("models", [])]
                    for target in [smart_model, fast_model, embed_model]:
                        found = any(m.startswith(target) for m in model_names)
                        status_str = "✅ Готов" if found else "⚠️ Не найдена"
                        models_status.append(f"• <code>{target}</code>: {status_str}")
                else:
                    ollama_status = f"⚠️ HTTP {resp.status}"
        except Exception as e:
            ollama_status = f"❌ Ошибка ({type(e).__name__})"

        # 2. Check Tavily key
        if tavily_api_key and tavily_api_key.strip():
            tavily_ok = True
            tavily_status = "✅ Ключ TAVILY_API_KEY сконфигурирован"

        # 3. Check GPT-Researcher
        try:
            async with session.get(f"{gptr_http_url.rstrip('/')}/docs") as resp:
                if resp.status == 200:
                    gptr_ok = True
                    gptr_status = "✅ Онлайн"
                else:
                    gptr_status = f"⚠️ HTTP {resp.status}"
        except Exception as e:
            if has_active_tasks:
                gptr_ok = True
                gptr_status = "⏳ Занято генерацией (активная задача)"
            else:
                gptr_status = f"❌ Ошибка ({type(e).__name__})"

    docs_count = 0
    if os.path.exists(my_docs_dir):
        docs_count = len([f for f in os.listdir(my_docs_dir) if os.path.isfile(os.path.join(my_docs_dir, f))])

    outputs_count = 0
    if os.path.exists(outputs_dir):
        outputs_count = len([f for f in os.listdir(outputs_dir) if os.path.isfile(os.path.join(outputs_dir, f))])

    return HealthStatus(
        ollama_ok=ollama_ok,
        ollama_status=ollama_status,
        models_status=models_status,
        tavily_ok=tavily_ok,
        tavily_status=tavily_status,
        gptr_ok=gptr_ok,
        gptr_status=gptr_status,
        docs_count=docs_count,
        outputs_count=outputs_count,
    )
