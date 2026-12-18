#!/usr/bin/env python3
"""CLI tool to import a WordPress Recipe Book Manager JSON export into SQLite."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running directly as `python3 migration/import_wp.py ...` from repo root.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from recipe_manager import db, importer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import a WordPress Recipe Book Manager JSON export into Recipe Manager CT."
    )
    parser.add_argument(
        "export_json",
        type=Path,
        help="Path to recipe-book-export-*.json downloaded from WordPress Admin.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=REPO_ROOT / "instance" / "recipes.db",
        help="Path to the target SQLite database (default: instance/recipes.db).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview import counts and warnings without writing to the database.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Update/replace existing records with matching names instead of skipping them.",
    )
    args = parser.parse_args(argv)

    if not args.export_json.exists():
        print(f"ERROR: Export file not found: {args.export_json}", file=sys.stderr)
        return 1

    try:
        payload = json.loads(args.export_json.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid JSON file: {exc}", file=sys.stderr)
        return 1

    db.init_db(args.db)
    conn = db.connect(args.db)
    try:
        summary = importer.import_wp_export(
            conn,
            payload,
            dry_run=args.dry_run,
            skip_existing=not args.overwrite,
        )
    except importer.ImportValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    mode = "DRY RUN (no changes saved)" if summary["dry_run"] else "IMPORT COMPLETE"
    print(f"=== {mode} ===")
    if summary["source_site"]:
        print(f"Source site:  {summary['source_site']}")
    if summary["exported_at"]:
        print(f"Exported at:  {summary['exported_at']}")
    print(
        f"Ingredients:  {summary['ingredients_imported']} imported, "
        f"{summary['ingredients_skipped']} skipped"
    )
    print(
        f"Recipes:      {summary['recipes_imported']} imported, "
        f"{summary['recipes_skipped']} skipped"
    )
    print(
        f"Pantry items: {summary['pantry_imported']} imported, "
        f"{summary['pantry_skipped']} skipped"
    )
    print(
        f"History log:  {summary['history_imported']} imported, "
        f"{summary['history_skipped']} skipped"
    )

    if summary["warnings"]:
        print(f"\nWarnings ({len(summary['warnings'])}):")
        for w in summary["warnings"]:
            print(f"  - {w}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
