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

