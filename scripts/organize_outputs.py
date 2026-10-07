#!/usr/bin/env python3
import os
import sys
from pathlib import Path

# Add telegram_bot directory to python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))

from organizer import update_catalog, organize_research_task  # noqa: E402

OUTPUTS_DIR = os.getenv("OUTPUTS_DIR", str(ROOT_DIR / "outputs"))

if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else OUTPUTS_DIR
    print(f"Updating catalog and verifying outputs in {out_dir}...")
    update_catalog(out_dir)
    print("Done.")
