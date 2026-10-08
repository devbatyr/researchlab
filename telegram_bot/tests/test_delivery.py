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
