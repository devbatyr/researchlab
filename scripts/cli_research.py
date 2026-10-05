#!/usr/bin/env python3
"""
CLI helper for initiating research tasks against the running GPT-Researcher service.
"""

import sys
import json
import urllib.request
import urllib.parse
import time

GPTR_URL = "http://localhost:8000"

def check_service():
    try:
        with urllib.request.urlopen(f"{GPTR_URL}", timeout=5) as response:
            return response.status == 200
    except Exception:
        return False

def main():
    if len(sys.argv) < 2:
        print("Использование: ./scripts/cli_research.py \"Ваш запрос для исследования\" [report_type]")
        print("Пример: ./scripts/cli_research.py \"Сравнение локальных моделей DeepSeek R1 и Qwen 2.5\" detailed_report")
        print("\nТипы отчетов:")
        print("  - research_report (по умолчанию)")
        print("  - detailed_report")
        print("  - outline_report")
        print("  - resource_report")
        sys.exit(1)

    query = sys.argv[1]
    report_type = sys.argv[2] if len(sys.argv) > 2 else "research_report"

    print(f"🔎 Проверка доступности GPT-Researcher ({GPTR_URL})...")
    if not check_service():
        print(f"❌ GPT-Researcher недоступен на {GPTR_URL}. Запустите стек: ./scripts/start.sh")
        sys.exit(1)

    print(f"✓ GPT-Researcher доступен!")
    print(f"📌 Тема: {query}")
    print(f"📋 Тип: {report_type}")
    print(f"🌐 Для интерактивного отслеживания в реальном времени откройте браузер: {GPTR_URL}")

if __name__ == "__main__":
    main()
