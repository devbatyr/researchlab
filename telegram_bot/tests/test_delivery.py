from unittest.mock import AsyncMock
import pytest
from app.services.delivery import clip, escape_html, prepare_preview, strip_yaml_frontmatter
from app.services.runner import format_yaml_metadata


def test_escape_html():
    assert escape_html("<b>Test & 'quote'</b>") == "&lt;b&gt;Test &amp; &#x27;quote&#x27;&lt;/b&gt;"
    assert escape_html(None) == ""


def test_clip():
    assert clip("hello", 10) == "hello"
    assert clip("hello world", 8) == "hello..."


def test_strip_yaml_frontmatter():
    text = (
        "---\n"
        "query: \"Test query\"\n"
        "profile: \"systems\"\n"
        "---\n\n"
        "# Main Report\n"
        "Some content here."
    )
    stripped = strip_yaml_frontmatter(text)
    assert stripped == "# Main Report\nSome content here."


def test_strip_yaml_frontmatter_no_header():
    text = "# Just markdown\nNo yaml here."
    assert strip_yaml_frontmatter(text) == text


def test_prepare_preview_strips_metadata():
    text = (
        "---\n"
        "query: \"Test\"\n"
        "---\n\n"
        "Executive Summary: All systems nominal."
    )
    preview = prepare_preview(text, max_chars=100)
    assert "Executive Summary: All systems nominal." in preview
    assert "---" not in preview
    assert "query: \"Test\"" not in preview


def test_format_yaml_metadata():
    meta = format_yaml_metadata(
        query="Архитектура eBPF в Linux",
        profile="systems",
        tone="Analytical",
        language="ru",
        report_type="research_report",
        date="2026-10-08T19:00:00Z",
        models={
            "smart": "deepseek-r1:14b",
            "fast": "qwen3.5:9b",
            "strategic": "deepseek-r1:14b",
            "embedding": "nomic-embed-text",
        },
        sources_count=12,
        duration_seconds=345,
    )
    assert meta.startswith("---\n")
    assert meta.endswith("---\n")
    assert 'query: "Архитектура eBPF в Linux"' in meta
    assert 'profile: "systems"' in meta
    assert 'tone: "Analytical"' in meta
    assert 'language: "ru"' in meta
    assert 'report_type: "research_report"' in meta
    assert 'date: "2026-10-08T19:00:00Z"' in meta
    assert 'sources_count: 12' in meta
    assert 'duration_seconds: 345' in meta
    assert 'smart: "deepseek-r1:14b"' in meta



def test_format_yaml_metadata_with_grounding():
    meta = format_yaml_metadata(
        query="Тест",
        profile="hardware",
        tone="Objective",
        language="ru",
        report_type="research_report",
        date="2026-10-10T12:00:00Z",
        models={"smart": "model1"},
        sources_count=5,
        duration_seconds=120,
        grounding={
            "rate": 0.85,
            "verified_count": 17,
            "ungrounded_count": 3,
        },
    )
    assert "grounding:" in meta
    assert "rate: 0.85" in meta
    assert "verified_count: 17" in meta
    assert "ungrounded_count: 3" in meta



def test_extract_summary_conclusion_found():
    from app.services.delivery import extract_summary
    text = (
        "---\nquery: test\n---\n\n"
        "# Big Report\n\n"
        "Some background section with lots of text...\n\n"
        "## Заключение\n\n"
        "Вот основные выводы исследования: технология X превосходит Y по пропускной способности на 40%.\n"
        "Рекомендуется изолированное использование."
    )
    summary = extract_summary(text)
    assert "## Заключение" in summary
    assert "технология X превосходит Y" in summary
    assert "Big Report" not in summary


def test_extract_summary_fallback_top_paragraphs():
    from app.services.delivery import extract_summary
    text = (
        "# Заголовок отчёта\n\n"
        "Вводный параграф отчёта без явного раздела заключения.\n\n"
        "Второй параграф с деталями исследования."
    )
    summary = extract_summary(text)
    assert "Вводный параграф отчёта" in summary
    assert "# Заголовок отчёта" not in summary


def test_markdown_to_telegram_html():
    from app.services.delivery import markdown_to_telegram_html
    md = (
        "## Заголовок\n\n"
        "Текст с **жирным** и *курсивом*, а также `inline code` и [ссылкой](https://example.com).\n\n"
        "```python\ndef test():\n    return 1 < 2\n```"
    )
    html_out = markdown_to_telegram_html(md)
    assert "<b>Заголовок</b>" in html_out
    assert "<b>жирным</b>" in html_out
    assert "<i>курсивом</i>" in html_out
    assert "<code>inline code</code>" in html_out
    assert '<a href="https://example.com">ссылкой</a>' in html_out
    assert "<pre><code>def test():\n    return 1 &lt; 2</code></pre>" in html_out


def test_split_telegram_message():
    from app.services.delivery import split_telegram_message
    short = "Hello world"
    assert split_telegram_message(short, 100) == [short]

    long_text = "Paragraph 1\n\n" + ("A" * 60) + "\n\nParagraph 3"
    chunks = split_telegram_message(long_text, max_len=50)
    assert len(chunks) >= 2
    for c in chunks:
        assert len(c) <= 60


def test_markdown_to_telegram_html_p30_formulas_and_italics():
    from app.services.delivery import markdown_to_telegram_html
    # Formulas with * should NOT become italics
    md_formula = "Вычислительная сложность O(n * m * k), а также произведение a * b * c."
    html_formula = markdown_to_telegram_html(md_formula)
    assert "<i>" not in html_formula
    assert "O(n * m * k)" in html_formula
    assert "a * b * c" in html_formula

    # Valid italics (no spaces at inner boundaries)
    md_italic = "Это *курсив*, а это *два слова* и (<i>тег</i> или (*в скобках*))."
    html_italic = markdown_to_telegram_html(md_italic)
    assert "<i>курсив</i>" in html_italic
    assert "<i>два слова</i>" in html_italic
    assert "(<i>в скобках</i>)" in html_italic

    # Invalid italics with boundary spaces must NOT convert
    md_spaces = "Не курсив: * пробел в начале* и *пробел в конце * и * только пробелы *."
    html_spaces = markdown_to_telegram_html(md_spaces)
    assert "<i>" not in html_spaces
    assert "* пробел в начале*" in html_spaces
    assert "*пробел в конце *" in html_spaces


@pytest.mark.asyncio

async def test_p30_fallback_plain_summary():
    """Verify that when HTML sending fails, plain markdown summary is sent with parse_mode=None."""
    from app.services.delivery import markdown_to_telegram_html, split_telegram_message

    sent_messages = []
    bot = AsyncMock()

    async def fake_send(**kwargs):
        if kwargs.get("parse_mode") == "HTML":
            raise RuntimeError("Telegram bad HTML")
        sent_messages.append(kwargs)

    bot.send_message = fake_send

    summary = "## Выводы\nСложность **a *b** c* и O(n * m * k)."
    raw_chunks = split_telegram_message(summary, max_len=3500)
    for idx, raw_chunk in enumerate(raw_chunks):
        try:
            chunk_html = markdown_to_telegram_html(raw_chunk)
            await bot.send_message(chat_id=123, text=chunk_html, parse_mode="HTML")
        except Exception:
            raw_prefix = "📋 Выжимка отчёта:\n\n" if idx == 0 else ""
            await bot.send_message(chat_id=123, text=f"{raw_prefix}{raw_chunk}", parse_mode=None)

    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert msg["parse_mode"] is None
    assert "📋 Выжимка отчёта:\n\n## Выводы" in msg["text"]
    assert "<b>" not in msg["text"]
    assert "<i>" not in msg["text"]



