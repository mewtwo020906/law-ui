"""Import a local billvsme/law_ai Law-Book into the workbench database.

The upstream repository is treated as a user-provided local source. This
module never downloads it, writes to it, or copies it into the application.
"""

from __future__ import annotations

from datetime import date
import re
from pathlib import Path
from typing import Any

try:
    from .storage import Storage
except ImportError:
    from storage import Storage


LAW_AI_SOURCE = "billvsme/law_ai Law-Book"
_DATE_RE = re.compile(r"(?:（|\()((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?:）|\))")
_SUPPORTED = {".md", ".markdown"}


def resolve_law_book_dir(source_dir: str | Path) -> Path:
    candidate = Path(source_dir).expanduser().resolve()
    if (candidate / "Law-Book").is_dir():
        candidate = (candidate / "Law-Book").resolve()
    if not candidate.is_dir():
        raise FileNotFoundError(f"Law-Book 目录不存在：{candidate}")
    return candidate


def discover_law_books(source_dir: str | Path) -> tuple[Path, list[Path]]:
    root = resolve_law_book_dir(source_dir)
    files = []
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in _SUPPORTED:
            continue
        files.append(path)
    return root, files


def _effective_date(filename: str) -> str | None:
    match = _DATE_RE.search(filename)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


def _category(root: Path, path: Path) -> str:
    relative = path.relative_to(root)
    return relative.parts[0] if len(relative.parts) > 1 else "法律手册"


def import_law_books(storage: Storage, source_dir: str | Path, *, limit: int | None = None,
                     dry_run: bool = False) -> dict[str, Any]:
    root, files = discover_law_books(source_dir)
    if limit is not None:
        if limit < 0:
            raise ValueError("limit 不能小于 0")
        files = files[:limit]
    report: dict[str, Any] = {
        "source_dir": str(root), "discovered": len(files), "imported": 0,
        "versioned": 0, "duplicate": 0, "failed": 0, "dry_run": dry_run,
        "items": [],
    }
    for path in files:
        relative = path.relative_to(root).as_posix()
        item: dict[str, Any] = {"filename": relative, "status": "planned" if dry_run else ""}
        if not dry_run:
            try:
                result = storage.import_file(
                    relative, path.read_bytes(), visibility="public",
                    metadata={
                        "category": _category(root, path),
                        "source": LAW_AI_SOURCE,
                        "effective_date": _effective_date(path.name),
                    },
                )
                item.update({key: result.get(key) for key in ("status", "title", "document_id", "version_id", "reason")})
                status = result.get("status")
                if status == "imported":
                    report["imported"] += 1
                elif status == "versioned":
                    report["versioned"] += 1
                elif status == "duplicate":
                    report["duplicate"] += 1
            except Exception as error:
                item.update({"status": "failed", "reason": str(error)})
                report["failed"] += 1
        report["items"].append(item)
    return report


__all__ = ["LAW_AI_SOURCE", "discover_law_books", "import_law_books", "resolve_law_book_dir"]
