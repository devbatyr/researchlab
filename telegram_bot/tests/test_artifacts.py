import os
from pathlib import Path
from app.services.artifacts import organize_research_task, update_catalog


def test_organize_research_task_moves_files(tmp_path: Path):
    outputs_dir = tmp_path / "outputs"
    outputs_dir.mkdir()

    # Create dummy files simulating GPTR output
    pdf_file = outputs_dir / "task_123_Тестовый_отчет.pdf"
    docx_file = outputs_dir / "task_123_Тестовый_отчет.docx"
    md_file = outputs_dir / "task_123_Тестовый_отчет.md"

    pdf_file.write_text("dummy pdf", encoding="utf-8")
    docx_file.write_text("dummy docx", encoding="utf-8")
    md_file.write_text("# Test Report", encoding="utf-8")

    file_paths = {
        "pdf": f"outputs/{pdf_file.name}",
        "docx": f"outputs/{docx_file.name}",
        "md": f"outputs/{md_file.name}",
    }

    organized = organize_research_task(
        query="Тестовый отчёт по системам",
        file_paths=file_paths,
        outputs_dir=str(outputs_dir),
        run_id="abcdef"
    )

    assert "md" in organized
    assert "pdf" in organized
    assert "docx" in organized

    assert os.path.exists(organized["md"])
    assert not os.path.exists(md_file)  # original file was moved

    # Verify CATALOG.md was created
    catalog_path = outputs_dir / "CATALOG.md"
    assert catalog_path.exists()
    content = catalog_path.read_text(encoding="utf-8")
    assert "Тестовый отчёт по системам" in content or "Тестовый" in content
    assert "[MD]" in content
    assert "[PDF]" not in content
    assert "[DOCX]" not in content


def test_organize_research_task_unquotes_filenames(tmp_path: Path):
    outputs_dir = tmp_path / "outputs"
    outputs_dir.mkdir()

    # File on disk in UTF-8
    md_file = outputs_dir / "task_123_Архитектура ядра.md"
    md_file.write_text("# Kernel Arch", encoding="utf-8")

    # URL-encoded path in file_paths
    file_paths = {
        "md": "outputs/task_123_%D0%90%D1%80%D1%85%D0%B8%D1%82%D0%B5%D0%BA%D1%82%D1%83%D1%80%D0%B0%20%D1%8F%D0%B4%D1%80%D0%B0.md"
    }

    organized = organize_research_task(
        query="Архитектура ядра",
        file_paths=file_paths,
        outputs_dir=str(outputs_dir),
        run_id="fe4321"
    )

    assert "md" in organized
    assert os.path.exists(organized["md"])
    assert not os.path.exists(md_file)


def test_organize_research_task_base32_run_id(tmp_path: Path):
    outputs_dir = tmp_path / "outputs"
    outputs_dir.mkdir()

    md_file = outputs_dir / "task_456_QUIC.md"
    md_file.write_text("# Report", encoding="utf-8")

    run_id = "a2b3c4d5"
    organized = organize_research_task(
        query="Исследование протокола QUIC",
        file_paths={"md": f"outputs/{md_file.name}"},
        outputs_dir=str(outputs_dir),
        run_id=run_id,
    )

    task_dir = os.path.dirname(organized["md"])
    assert task_dir.endswith(f"_{run_id}")

    catalog_path = outputs_dir / "CATALOG.md"
    assert catalog_path.exists()
    content = catalog_path.read_text(encoding="utf-8")
    for line in content.splitlines():
        if line.startswith("|") and "Исследование протокола QUIC" in line:
            parts = [p.strip() for p in line.split("|")]
            topic_col = parts[2]
            assert run_id not in topic_col
            assert "Исследование протокола QUIC" in topic_col
