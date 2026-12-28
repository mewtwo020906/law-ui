"""Import a local billvsme/law_ai Law-Book into the current workbench."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from law_ai_importer import import_law_books  # noqa: E402
from storage import Storage  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir", default=os.environ.get("LAW_AI_LAW_BOOK_DIR"),
        help="law_ai 仓库或其 Law-Book 目录。也可设置 LAW_AI_LAW_BOOK_DIR。",
    )
    parser.add_argument("--data-dir", type=Path, help="工作台数据目录，默认使用 WORKBENCH_DATA_DIR 或项目 data")
    parser.add_argument("--limit", type=int, help="只导入前 N 个 Markdown 文件，适合先做小规模验收")
    parser.add_argument("--dry-run", action="store_true", help="只扫描文件，不写入工作台数据库")
    args = parser.parse_args(argv)
    if not args.source_dir:
        parser.error("请提供 --source-dir，或设置 LAW_AI_LAW_BOOK_DIR")
    db_path = (args.data_dir / "workbench.sqlite3") if args.data_dir else None
    storage = Storage(db_path)
    try:
        report = import_law_books(storage, args.source_dir, limit=args.limit, dry_run=args.dry_run)
    finally:
        storage.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
