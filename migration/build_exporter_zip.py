#!/usr/bin/env python3
"""Build migration/recipe-book-exporter.zip for upload via WordPress Admin."""

from __future__ import annotations

import zipfile
from pathlib import Path

MIGRATION_DIR = Path(__file__).resolve().parent
PHP_SOURCE = MIGRATION_DIR / "wp_exporter" / "recipe-book-exporter" / "recipe-book-exporter.php"
ZIP_OUTPUT = MIGRATION_DIR / "recipe-book-exporter.zip"


def build_zip(output_path: Path = ZIP_OUTPUT) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(PHP_SOURCE, "recipe-book-exporter/recipe-book-exporter.php")
    return output_path


if __name__ == "__main__":
    out = build_zip()
    print(f"Built WordPress exporter plugin zip: {out}")
