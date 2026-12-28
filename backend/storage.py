"""SQLite-backed document, case, search and task storage for the local workbench.

The module deliberately keeps the storage format boring and inspectable.  Private
documents are scoped by ``case_id`` and are never returned for another case.
"""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import uuid
import zipfile
import xml.etree.ElementTree as ET
from typing import Any


EMPTY_BODY_ERROR = "文件没有可检索的正文，请检查文件内容"
PDF_NO_TEXT_ERROR = "PDF 没有文字层，可能是扫描件。当前未执行 OCR，请先进行 OCR 后再导入"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _clean(value: Any, limit: int = 500) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def _backup_digest(payload: dict[str, Any]) -> str:
    """Return a stable SHA-256 digest for a backup payload.

    The integrity envelope is excluded from the input so that the digest can
    be recomputed before a restore. Sorting object keys and using compact JSON
    keeps the digest independent of whitespace or object insertion order.
    """
    unsigned = {key: value for key, value in payload.items() if key != "integrity"}
    encoded = json.dumps(
        unsigned,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _synchronised(method):
    """Serialize use of the single SQLite connection across HTTP threads."""
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    wrapped.__name__ = method.__name__
    wrapped.__doc__ = method.__doc__
    return wrapped


def _plain_metadata(text: str, filename: str) -> tuple[dict[str, str], str]:
    """Read the historical ``标题：/类别：/来源：.../正文：`` format."""
    fields = {
        "标题": "title", "类别": "category", "来源": "source", "原链接": "url",
        "发布日期": "published_at", "施行日期": "effective_date",
    }
    metadata: dict[str, str] = {}
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body_start = None
    for index, line in enumerate(lines[:30]):
        match = re.match(r"^\s*(标题|类别|来源|原链接|发布日期|施行日期)\s*[：:]\s*(.*)$", line)
        if match:
            metadata[fields[match.group(1)]] = match.group(2).strip()
        if re.match(r"^\s*正文\s*[：:]", line):
            value = re.split(r"[：:]", line, maxsplit=1)[1].strip()
            if value:
                lines[index] = value
            else:
                lines[index] = ""
            body_start = index
            break
    if body_start is not None:
        body = "\n".join(lines[body_start:]).strip()
    else:
        body = text.strip()
    metadata.setdefault("title", Path(filename).stem or "未命名资料")
    metadata.setdefault("category", "其他")
    metadata.setdefault("source", filename)
    return metadata, body


def _extract_docx_paragraphs(raw: bytes) -> list[str]:
    """Extract basic Word paragraphs without requiring python-docx.

    This intentionally reads only ``word/document.xml`` from the OOXML ZIP.
    It is enough for ordinary text documents and keeps the macOS launcher
    usable with a standard Python installation.
    """

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            xml = archive.read("word/document.xml")
        root = ET.fromstring(xml)
    except (KeyError, OSError, ET.ParseError, zipfile.BadZipFile) as exc:
        raise ValueError("DOCX 文件无法读取，请确认文件未损坏") from exc
    word_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in root.iter(word_ns + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(word_ns + "t")).strip()
        if text:
            paragraphs.append(text)
    return paragraphs


def extract_bytes(filename: str, raw: bytes) -> tuple[dict[str, str], str, str]:
    suffix = Path(filename).suffix.lower()
    if suffix in {".txt", ".md", ".markdown", ".wxml", ".wxss", ".wxs", ".js", ".ts",
                  ".json", ".css", ".less", ".scss", ""}:
        text = raw.decode("utf-8-sig", errors="replace")
        metadata, body = _plain_metadata(text, filename)
        return metadata, body, suffix.lstrip(".") or "txt"
    if suffix == ".docx":
        try:
            from docx import Document  # type: ignore
            document = Document(io.BytesIO(raw))
            paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        except ImportError:
            paragraphs = _extract_docx_paragraphs(raw)
        except Exception as exc:
            raise ValueError("DOCX 文件无法读取，请确认文件未损坏") from exc
        metadata, body = _plain_metadata("\n".join(paragraphs), filename)
        return metadata, body, "docx"
    if suffix == ".pdf":
        text = ""
        pages: list[str] = []
        try:
            import fitz  # type: ignore
            pdf = fitz.open(stream=raw, filetype="pdf")
            pages = [page.get_text("text") for page in pdf]
            text = "\n\n".join(pages)
        except Exception:
            try:
                from pypdf import PdfReader  # type: ignore
                pages = [(page.extract_text() or "") for page in PdfReader(io.BytesIO(raw)).pages]
                text = "\n\n".join(pages)
            except Exception as exc:
                raise ValueError(PDF_NO_TEXT_ERROR) from exc
        metadata, body = _plain_metadata(text, filename)
        if not body.strip():
            raise ValueError(PDF_NO_TEXT_ERROR)
        metadata["_pages"] = json.dumps(pages, ensure_ascii=False)
        return metadata, body, "pdf"
    raise ValueError(f"不支持的文件格式：{suffix or '未知'}，支持 PDF、DOCX、TXT、MD")


def _terms(query: str) -> list[str]:
    query = re.sub(r"[《》“”‘’\"'，。！？；：、,.!?;:()（）\[\]{}]", " ", query.lower())
    words = re.findall(r"[a-z0-9][a-z0-9_-]{1,}|[\u3400-\u9fff]{2,}", query)
    result: list[str] = []
    for word in words:
        if re.fullmatch(r"[\u3400-\u9fff]+", word) and len(word) > 2:
            result.extend(word[i:i + 2] for i in range(len(word) - 1))
        result.append(word)
    return list(dict.fromkeys(result))[:80]


def _compact_cjk(text: str) -> str:
    """Remove layout spaces between adjacent CJK characters for matching."""

    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text.lower())


class Storage:
    def __init__(self, path: str | Path | None = None):
        configured = path or os.environ.get("WORKBENCH_DB_PATH")
        self.path = Path(configured) if configured else Path(__file__).resolve().parents[1] / "data" / "workbench.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        configured_export_dir = os.environ.get("WORKBENCH_EXPORT_DIR")
        self.export_dir = Path(configured_export_dir) if configured_export_dir else self.path.parent / "exports"
        self.export_dir.mkdir(parents=True, exist_ok=True)
        configured_originals_dir = os.environ.get("WORKBENCH_ORIGINALS_DIR")
        self.originals_dir_configured = bool(configured_originals_dir)
        self.originals_dir = Path(configured_originals_dir) if configured_originals_dir else self.path.parent / "originals"
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self._schema()

    def _schema(self) -> None:
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS cases (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS case_members (
          case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
          user_id TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'viewer',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          PRIMARY KEY(case_id, user_id)
        );
        CREATE INDEX IF NOT EXISTS case_members_user_idx ON case_members(user_id, case_id);
        CREATE TABLE IF NOT EXISTS documents (
          id TEXT PRIMARY KEY, case_id TEXT REFERENCES cases(id), visibility TEXT NOT NULL,
          title TEXT NOT NULL, category TEXT, source TEXT, url TEXT, published_at TEXT,
          effective_date TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS document_versions (
          id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), version_no INTEGER NOT NULL,
          content_hash TEXT NOT NULL, filename TEXT NOT NULL, file_format TEXT NOT NULL,
          content TEXT NOT NULL, original_path TEXT, original_size INTEGER NOT NULL DEFAULT 0,
          original_sha256 TEXT, imported_at TEXT NOT NULL, deleted_at TEXT, UNIQUE(document_id, version_no),
          UNIQUE(document_id, content_hash)
        );
        CREATE TABLE IF NOT EXISTS passages (
          id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES document_versions(id),
          ordinal INTEGER NOT NULL, page INTEGER, heading TEXT, text TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS passages_text_idx ON passages(text);
        CREATE INDEX IF NOT EXISTS documents_case_idx ON documents(case_id, visibility);
        CREATE TABLE IF NOT EXISTS tasks (
          id TEXT PRIMARY KEY, case_id TEXT REFERENCES cases(id), question TEXT NOT NULL,
          status TEXT NOT NULL, external_allowed INTEGER NOT NULL DEFAULT 0,
          external_confirmed INTEGER NOT NULL DEFAULT 0, answer TEXT, steps_json TEXT NOT NULL,
          citations_json TEXT NOT NULL, external_materials_json TEXT NOT NULL DEFAULT '[]',
          answer_meta_json TEXT NOT NULL DEFAULT '{}', error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS cards (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, content TEXT NOT NULL, source TEXT,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS case_records (
          id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents(id), case_id TEXT REFERENCES cases(id),
          title TEXT NOT NULL, case_number TEXT, court TEXT, judgment_date TEXT, source TEXT, url TEXT,
          body_status TEXT NOT NULL, identity_hash TEXT NOT NULL UNIQUE,
          original_filename TEXT, original_path TEXT, original_size INTEGER NOT NULL DEFAULT 0,
          original_sha256 TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS case_records_number_idx ON case_records(case_number);
        CREATE INDEX IF NOT EXISTS case_records_date_idx ON case_records(judgment_date);
        CREATE TABLE IF NOT EXISTS law_versions (
          id TEXT PRIMARY KEY, law_name TEXT NOT NULL, article TEXT, version_label TEXT NOT NULL,
          effective_from TEXT NOT NULL, effective_to TEXT, text TEXT NOT NULL,
          source_url TEXT NOT NULL, source_name TEXT NOT NULL, source_status TEXT NOT NULL,
          content_hash TEXT NOT NULL, created_at TEXT NOT NULL,
          UNIQUE(law_name, article, effective_from, content_hash)
        );
        CREATE INDEX IF NOT EXISTS law_versions_lookup ON law_versions(law_name, article, effective_from);
        CREATE TABLE IF NOT EXISTS provider_configs (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, protocol TEXT NOT NULL,
          base_url TEXT NOT NULL, model TEXT NOT NULL, key_ref TEXT NOT NULL,
          active INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS provider_configs_active_idx ON provider_configs(active, updated_at);
        CREATE TABLE IF NOT EXISTS audit_events (
          id TEXT PRIMARY KEY, event_type TEXT NOT NULL, task_id TEXT,
          case_id TEXT, provider TEXT, model TEXT, status TEXT NOT NULL,
          duration_ms INTEGER, material_count INTEGER NOT NULL DEFAULT 0,
          error TEXT, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_events_case_idx ON audit_events(case_id, created_at);
        CREATE TABLE IF NOT EXISTS export_records (
          id TEXT PRIMARY KEY, task_id TEXT NOT NULL, case_id TEXT,
          file_format TEXT NOT NULL, filename TEXT NOT NULL, relative_path TEXT NOT NULL,
          status TEXT NOT NULL, file_size INTEGER NOT NULL DEFAULT 0,
          citations_count INTEGER NOT NULL DEFAULT 0, warnings_json TEXT NOT NULL DEFAULT '[]',
          error TEXT, created_at TEXT NOT NULL, completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS export_records_task_idx ON export_records(task_id, created_at);
        CREATE INDEX IF NOT EXISTS export_records_case_idx ON export_records(case_id, created_at);
        """)
        # Cards were intentionally kept backwards compatible with the first
        # milestone.  These columns describe reusable method metadata only.
        existing_columns = {row[1] for row in self.db.execute("PRAGMA table_info(cards)").fetchall()}
        additions = {
            "applicable_document": "TEXT",
            "issues": "TEXT NOT NULL DEFAULT '[]'",
            "steps_json": "TEXT NOT NULL DEFAULT '[]'",
            "forbidden_json": "TEXT NOT NULL DEFAULT '[]'",
            "confirmed": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, definition in additions.items():
            if name not in existing_columns:
                self.db.execute(f"ALTER TABLE cards ADD COLUMN {name} {definition}")
        provider_columns = {row[1] for row in self.db.execute("PRAGMA table_info(provider_configs)").fetchall()}
        if "key_ref" not in provider_columns:
            self.db.execute("ALTER TABLE provider_configs ADD COLUMN key_ref TEXT NOT NULL DEFAULT ''")
        task_columns = {row[1] for row in self.db.execute("PRAGMA table_info(tasks)").fetchall()}
        if "external_materials_json" not in task_columns:
            self.db.execute("ALTER TABLE tasks ADD COLUMN external_materials_json TEXT NOT NULL DEFAULT '[]'")
        if "answer_meta_json" not in task_columns:
            self.db.execute("ALTER TABLE tasks ADD COLUMN answer_meta_json TEXT NOT NULL DEFAULT '{}'")
        for table in ("documents", "document_versions", "tasks"):
            columns = {row[1] for row in self.db.execute(f"PRAGMA table_info({table})").fetchall()}
            if "deleted_at" not in columns:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN deleted_at TEXT")
        version_columns = {row[1] for row in self.db.execute("PRAGMA table_info(document_versions)").fetchall()}
        for name, definition in {
            "original_path": "TEXT",
            "original_size": "INTEGER NOT NULL DEFAULT 0",
            "original_sha256": "TEXT",
        }.items():
            if name not in version_columns:
                self.db.execute(f"ALTER TABLE document_versions ADD COLUMN {name} {definition}")
        case_record_columns = {row[1] for row in self.db.execute("PRAGMA table_info(case_records)").fetchall()}
        for name, definition in {
            "original_filename": "TEXT",
            "original_path": "TEXT",
            "original_size": "INTEGER NOT NULL DEFAULT 0",
            "original_sha256": "TEXT",
        }.items():
            if name not in case_record_columns:
                self.db.execute(f"ALTER TABLE case_records ADD COLUMN {name} {definition}")
        self.db.commit()

    @_synchronised
    def close(self) -> None:
        self.db.close()

    @_synchronised
    def list_cases(self, user_id: str | None = None, user_role: str | None = None) -> list[dict[str, Any]]:
        if user_role == "admin":
            rows = self.db.execute("SELECT id,name,created_at FROM cases ORDER BY created_at").fetchall()
        elif user_id:
            rows = self.db.execute(
                "SELECT c.id,c.name,c.created_at FROM cases c JOIN case_members m ON m.case_id=c.id "
                "WHERE m.user_id=? ORDER BY c.created_at", (user_id,)
            ).fetchall()
        else:
            rows = self.db.execute("SELECT id,name,created_at FROM cases ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    @_synchronised
    def create_case(self, name: str, case_id: str | None = None, *, owner_user_id: str | None = None) -> dict[str, Any]:
        name = _clean(name, 120) or "未命名案件"
        case_id = _clean(case_id, 80) or _id("case")
        with self.db:
            self.db.execute("INSERT INTO cases(id,name,created_at) VALUES(?,?,?)", (case_id, name, now()))
            if _clean(owner_user_id, 200):
                timestamp = now()
                self.db.execute(
                    "INSERT INTO case_members(case_id,user_id,role,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (case_id, _clean(owner_user_id, 200), "owner", timestamp, timestamp),
                )
        return {"id": case_id, "name": name}

    @_synchronised
    def grant_case_access(self, case_id: str, user_id: str, role: str = "viewer") -> dict[str, Any]:
        case_id = _clean(case_id, 80) or ""
        user_id = _clean(user_id, 200) or ""
        role = _clean(role, 40) or "viewer"
        if role not in {"owner", "editor", "viewer"}:
            raise ValueError("案件成员角色无效")
        if not self.db.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
            raise ValueError("案件不存在")
        timestamp = now()
        with self.db:
            self.db.execute(
                "INSERT INTO case_members(case_id,user_id,role,created_at,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(case_id,user_id) DO UPDATE SET role=excluded.role,updated_at=excluded.updated_at",
                (case_id, user_id, role, timestamp, timestamp),
            )
        return {"case_id": case_id, "user_id": user_id, "role": role}

    @_synchronised
    def list_case_access(self, case_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT case_id,user_id,role,created_at,updated_at FROM case_members WHERE case_id=? ORDER BY user_id",
            (case_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    @_synchronised
    def case_access(self, case_id: str | None, user_id: str | None, user_role: str | None = None) -> str | None:
        if not case_id:
            return "public"
        if user_role == "admin":
            return "admin"
        if not user_id:
            return None
        row = self.db.execute(
            "SELECT role FROM case_members WHERE case_id=? AND user_id=?", (case_id, user_id),
        ).fetchone()
        return str(row["role"]) if row else None

    @_synchronised
    def list_provider_configs(self) -> list[dict[str, Any]]:
        """Return provider metadata without any API key material."""
        rows = self.db.execute(
            "SELECT id,name,protocol,base_url,model,key_ref,active,created_at,updated_at "
            "FROM provider_configs ORDER BY active DESC, updated_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    @_synchronised
    def upsert_provider_config(self, *, provider_id: str | None = None,
                               name: str | None = None, protocol: str | None = None,
                               base_url: str, model: str, key_ref: str | None = None,
                               active: bool = True) -> dict[str, Any]:
        """Persist non-secret provider metadata and optionally mark it active."""
        provider_id = _clean(provider_id, 120) or _id("provider")
        name = _clean(name, 120) or "外部模型服务"
        protocol = _clean(protocol, 60) or "openai_compatible"
        base_url = _clean(base_url, 200) or ""
        model = _clean(model, 160) or ""
        # Only this process-generated reference is allowed to reach storage.
        # An explicit empty value records that the key is unavailable. Any
        # caller-provided non-empty reference is replaced with the safe memory
        # marker so a secret cannot be smuggled into SQLite as key_ref.
        if key_ref is None:
            key_ref = f"memory:{provider_id}"
        else:
            key_ref = "" if not _clean(key_ref, 200) else f"memory:{provider_id}"
        if not base_url or not model:
            raise ValueError("base_url 和 model 必填")
        timestamp = now()
        with self.db:
            if active:
                self.db.execute("UPDATE provider_configs SET active=0")
            self.db.execute(
                """INSERT INTO provider_configs
                   (id,name,protocol,base_url,model,key_ref,active,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name, protocol=excluded.protocol,
                     base_url=excluded.base_url, model=excluded.model, key_ref=excluded.key_ref,
                     active=excluded.active, updated_at=excluded.updated_at""",
                (provider_id, name, protocol, base_url, model, key_ref, int(active), timestamp, timestamp),
            )
        row = self.db.execute(
            "SELECT id,name,protocol,base_url,model,key_ref,active,created_at,updated_at "
            "FROM provider_configs WHERE id=?", (provider_id,)
        ).fetchone()
        return dict(row)

    @_synchronised
    def set_active_provider(self, provider_id: str) -> dict[str, Any]:
        provider_id = _clean(provider_id, 120) or ""
        with self.db:
            row = self.db.execute("SELECT id FROM provider_configs WHERE id=?", (provider_id,)).fetchone()
            if not row:
                raise ValueError("供应商配置不存在")
            self.db.execute("UPDATE provider_configs SET active=0")
            self.db.execute("UPDATE provider_configs SET active=1, updated_at=? WHERE id=?", (now(), provider_id))
        row = self.db.execute(
            "SELECT id,name,protocol,base_url,model,key_ref,active,created_at,updated_at "
            "FROM provider_configs WHERE id=?", (provider_id,)
        ).fetchone()
        return dict(row)

    @_synchronised
    def clear_provider_key_ref(self, provider_id: str) -> dict[str, Any] | None:
        """Remove the non-secret credential reference for one provider."""
        provider_id = _clean(provider_id, 120) or ""
        row = self.db.execute(
            "SELECT id FROM provider_configs WHERE id=?", (provider_id,)
        ).fetchone()
        if not row:
            return None
        with self.db:
            self.db.execute(
                "UPDATE provider_configs SET key_ref='', updated_at=? WHERE id=?",
                (now(), provider_id),
            )
        row = self.db.execute(
            "SELECT id,name,protocol,base_url,model,key_ref,active,created_at,updated_at "
            "FROM provider_configs WHERE id=?", (provider_id,)
        ).fetchone()
        return dict(row) if row else None

    @_synchronised
    def record_audit_event(self, *, event_type: str, task_id: str | None = None,
                           case_id: str | None = None, provider: str | None = None,
                           model: str | None = None, status: str,
                           duration_ms: int | None = None, material_count: int = 0,
                           error: str | None = None) -> dict[str, Any]:
        """Store external-call metadata without prompts, excerpts, or secrets."""
        event_id = _id("audit")
        created_at = now()
        event_type = _clean(event_type, 80) or "event"
        status = _clean(status, 40) or "unknown"
        safe_duration = max(0, int(duration_ms or 0))
        safe_count = max(0, int(material_count or 0))
        error = _clean(error, 500)
        with self.db:
            self.db.execute(
                """INSERT INTO audit_events
                (id,event_type,task_id,case_id,provider,model,status,duration_ms,material_count,error,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (event_id, event_type, _clean(task_id, 120), _clean(case_id, 120),
                 _clean(provider, 200), _clean(model, 200), status,
                 safe_duration, safe_count, error, created_at),
            )
        return {
            "id": event_id, "event_type": event_type,
            "task_id": _clean(task_id, 120), "case_id": _clean(case_id, 120),
            "provider": _clean(provider, 200), "model": _clean(model, 200),
            "status": status, "duration_ms": safe_duration,
            "material_count": safe_count, "error": error, "created_at": created_at,
        }

    @_synchronised
    def list_audit_events(self, case_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        if case_id:
            rows = self.db.execute(
                "SELECT id,event_type,task_id,case_id,provider,model,status,duration_ms,material_count,error,created_at "
                "FROM audit_events WHERE case_id=? OR case_id IS NULL ORDER BY created_at DESC LIMIT ?",
                (case_id, limit),
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT id,event_type,task_id,case_id,provider,model,status,duration_ms,material_count,error,created_at "
                "FROM audit_events WHERE case_id IS NULL ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _format_export_record(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        try:
            item["warnings"] = json.loads(item.pop("warnings_json") or "[]")
        except (TypeError, ValueError, json.JSONDecodeError):
            item["warnings"] = []
            item.pop("warnings_json", None)
        return item

    @_synchronised
    def create_export_record(self, task_id: str, case_id: str | None = None,
                             *, file_format: str = "docx", filename: str | None = None,
                             relative_path: str | None = None) -> dict[str, Any]:
        """Create a pending export record before writing the stable file."""
        task_id = _clean(task_id, 120) or ""
        if not task_id:
            raise ValueError("task_id 必填")
        record_id = _id("export")
        file_format = _clean(file_format, 20) or "docx"
        if not filename:
            filename = f"research-{task_id}.docx" if file_format == "docx" else f"{file_format}-{task_id}.{file_format}"
        filename = _clean(filename, 240) or f"{file_format}-{task_id}.{file_format}"
        relative_path = _clean(relative_path, 500) or f"{record_id}/{filename}"
        created_at = now()
        with self.db:
            self.db.execute(
                """INSERT INTO export_records
                (id,task_id,case_id,file_format,filename,relative_path,status,file_size,citations_count,warnings_json,error,created_at,completed_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (record_id, task_id, _clean(case_id, 120), file_format, filename, relative_path,
                 "pending", 0, 0, "[]", None, created_at, None),
            )
        return self._format_export_record(self.db.execute(
            "SELECT * FROM export_records WHERE id=?", (record_id,)
        ).fetchone()) or {}

    @_synchronised
    def finish_export_record(self, record_id: str, *, status: str = "completed",
                             file_size: int = 0, citations_count: int = 0,
                             warnings: list[str] | None = None,
                             error: str | None = None) -> dict[str, Any] | None:
        record_id = _clean(record_id, 120) or ""
        status = _clean(status, 40) or "failed"
        safe_warnings = [str(item).strip() for item in (warnings or []) if str(item).strip()]
        completed_at = now()
        with self.db:
            self.db.execute(
                """UPDATE export_records
                   SET status=?,file_size=?,citations_count=?,warnings_json=?,error=?,completed_at=?
                   WHERE id=?""",
                (status, max(0, int(file_size or 0)), max(0, int(citations_count or 0)),
                 json.dumps(safe_warnings, ensure_ascii=False), _clean(error, 500), completed_at, record_id),
            )
        return self._format_export_record(self.db.execute(
            "SELECT * FROM export_records WHERE id=?", (record_id,)
        ).fetchone())

    @_synchronised
    def list_export_records(self, case_id: str | None = None, task_id: str | None = None,
                            limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        conditions = ["(case_id IS NULL OR case_id=?)" if case_id else "case_id IS NULL"]
        params: list[Any] = [case_id] if case_id else []
        if task_id:
            conditions.append("task_id=?")
            params.append(_clean(task_id, 120) or "")
        rows = self.db.execute(
            f"SELECT * FROM export_records WHERE {' AND '.join(conditions)} ORDER BY created_at DESC LIMIT ?",
            [*params, limit],
        ).fetchall()
        records = []
        for row in rows:
            record = self._format_export_record(row)
            if record:
                records.append(record)
        return records

    @_synchronised
    def get_export_record(self, record_id: str, case_id: str | None = None) -> dict[str, Any] | None:
        record_id = _clean(record_id, 120) or ""
        if case_id:
            row = self.db.execute(
                "SELECT * FROM export_records WHERE id=? AND (case_id IS NULL OR case_id=?)",
                (record_id, case_id),
            ).fetchone()
        else:
            row = self.db.execute(
                "SELECT * FROM export_records WHERE id=? AND case_id IS NULL", (record_id,)
            ).fetchone()
        return self._format_export_record(row)

    def resolve_export_path(self, relative_path: str) -> Path:
        """Resolve a persisted export path while keeping it inside export_dir."""
        root = self.export_dir.resolve()
        path = (root / relative_path).resolve()
        if path != root and root not in path.parents:
            raise ValueError("导出文件路径无效")
        return path

    @staticmethod
    def _safe_original_filename(filename: str) -> str:
        candidate = re.split(r"[\\/]", str(filename or ""))[-1]
        candidate = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", candidate).strip(" .")
        return candidate[:240] or "original.bin"

    def resolve_original_path(self, relative_path: str) -> Path:
        """Resolve a persisted original path while keeping it inside originals_dir."""
        root = self.originals_dir.resolve()
        path = (root / relative_path).resolve()
        if path != root and root not in path.parents:
            raise ValueError("原始文件路径无效")
        return path

    def _store_original(self, owner_id: str, filename: str, raw: bytes) -> dict[str, Any] | None:
        if not raw:
            return None
        relative_path = f"{owner_id}/{self._safe_original_filename(filename)}"
        path = self.resolve_original_path(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
        try:
            temporary_path.write_bytes(raw)
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)
        return {
            "original_filename": str(filename),
            "original_path": relative_path,
            "original_size": len(raw),
            "original_sha256": hashlib.sha256(raw).hexdigest(),
        }

    def _scope(self, case_id: str | None) -> tuple[str, ...]:
        if case_id:
            return (case_id, "public")
        return ("public",)

    @_synchronised
    def import_file(self, filename: str, raw: bytes, *, case_id: str | None = None,
                    visibility: str = "public", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(raw, (bytes, bytearray)):
            raise ValueError("原始文件必须是二进制内容")
        raw = bytes(raw)
        if visibility not in {"public", "private"}:
            raise ValueError("visibility 必须是 public 或 private")
        if visibility == "private" and not case_id:
            raise ValueError("私人资料必须指定 case_id")
        if case_id and not self.db.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
            self.create_case(case_id, case_id)
        parsed, content, file_format = extract_bytes(filename, raw)
        if metadata:
            parsed.update({k: str(v) for k, v in metadata.items() if v is not None})
        content = content.strip()
        if not content:
            raise ValueError(PDF_NO_TEXT_ERROR if file_format == "pdf" else EMPTY_BODY_ERROR)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        existing_version = self.db.execute("""
          SELECT d.id,d.title,v.id AS version_id,v.filename,v.original_path,v.original_size,v.original_sha256 FROM documents d JOIN document_versions v ON v.document_id=d.id
          WHERE d.case_id IS ? AND d.visibility=? AND v.content_hash=?
        """, (case_id, visibility, digest)).fetchone()
        if existing_version:
            return {"status": "duplicate", "document_id": existing_version[0], "version_id": existing_version[2],
                    "title": existing_version[1], "filename": filename, "reason": "内容已导入",
                    "original_filename": existing_version[3], "original_path": existing_version[4],
                    "original_size": existing_version[5], "original_sha256": existing_version[6]}
        title = _clean(parsed.get("title"), 300) or Path(filename).stem
        existing = self.db.execute("""
          SELECT id FROM documents WHERE case_id IS ? AND visibility=? AND title=? AND COALESCE(source,'')=COALESCE(?, '')
          ORDER BY updated_at DESC LIMIT 1
        """, (case_id, visibility, title, parsed.get("source"))).fetchone()
        document_id = existing[0] if existing else _id("doc")
        version_no = 1
        if existing:
            version_no = self.db.execute("SELECT COALESCE(MAX(version_no),0)+1 FROM document_versions WHERE document_id=?", (document_id,)).fetchone()[0]
        version_id = _id("ver")
        original_info = self._store_original(version_id, filename, raw)
        try:
            with self.db:
                if not existing:
                    self.db.execute("""INSERT INTO documents(id,case_id,visibility,title,category,source,url,published_at,effective_date,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (document_id, case_id, visibility, title, _clean(parsed.get("category")),
                      _clean(parsed.get("source")), _clean(parsed.get("url"), 2000), _clean(parsed.get("published_at")),
                      _clean(parsed.get("effective_date")), now(), now()))
                else:
                    self.db.execute("UPDATE documents SET updated_at=? WHERE id=?", (now(), document_id))
                self.db.execute("""INSERT INTO document_versions
                  (id,document_id,version_no,content_hash,filename,file_format,content,original_path,original_size,original_sha256,imported_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (version_id, document_id, version_no, digest, filename, file_format, content,
                  (original_info or {}).get("original_path"), (original_info or {}).get("original_size", 0),
                  (original_info or {}).get("original_sha256"), now()))
                # PDF extraction retains page text in metadata.  Keep page numbers
                # on passages so a search hit can be opened at the correct PDF page
                # instead of falling back to an ambiguous paragraph-only locator.
                page_texts: list[str] = []
                if parsed.get("_pages"):
                    try:
                        candidate_pages = json.loads(parsed["_pages"])
                        if isinstance(candidate_pages, list):
                            page_texts = [str(page or "") for page in candidate_pages]
                    except (TypeError, ValueError, json.JSONDecodeError):
                        page_texts = []
                ordinal = 0
                if page_texts:
                    for page_number, page_text in enumerate(page_texts, 1):
                        for part in re.split(r"\n\s*\n+", page_text):
                            text = re.sub(r"\s+", " ", part).strip()
                            if not text:
                                continue
                            ordinal += 1
                            self.db.execute("INSERT INTO passages(id,version_id,ordinal,page,heading,text) VALUES(?,?,?,?,?,?)",
                                            (_id("pass"), version_id, ordinal, page_number, None, text))
                else:
                    for part in re.split(r"\n\s*\n+", content):
                        text = re.sub(r"\s+", " ", part).strip()
                        if not text:
                            continue
                        ordinal += 1
                        self.db.execute("INSERT INTO passages(id,version_id,ordinal,page,heading,text) VALUES(?,?,?,?,?,?)",
                                        (_id("pass"), version_id, ordinal, None, None, text))
        except Exception:
            if original_info:
                self.resolve_original_path(original_info["original_path"]).unlink(missing_ok=True)
            raise
        return {"status": "imported" if version_no == 1 else "versioned", "document_id": document_id,
                "version_id": version_id, "version_no": version_no, "title": title, "filename": filename,
                "format": file_format, **(original_info or {"original_path": None, "original_size": 0, "original_sha256": None})}

    @_synchronised
    def import_payload(self, item: dict[str, Any], *, case_id: str | None = None,
                       visibility: str = "public") -> dict[str, Any]:
        filename = _clean(item.get("filename") or item.get("name"), 240) or "import.txt"
        if item.get("content_base64") is not None:
            try:
                raw = base64.b64decode(item["content_base64"], validate=True)
            except Exception as exc:
                raise ValueError("content_base64 无效") from exc
        else:
            content = item.get("content", "")
            if not isinstance(content, str):
                raise ValueError("content 必须是文本或 content_base64")
            raw = content.encode("utf-8")
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else None
        return self.import_file(filename, raw, case_id=case_id, visibility=visibility, metadata=metadata)

    @_synchronised
    def list_documents(self, case_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.execute(f"""SELECT d.id,d.case_id,d.visibility,d.title,d.category,d.source,d.url,d.published_at,d.effective_date,
          d.updated_at, v.id AS version_id,v.version_no,v.filename, length(v.content) AS content_length,
          v.original_path,v.original_size,v.original_sha256,
          (SELECT COUNT(*) FROM document_versions WHERE document_id=d.id AND deleted_at IS NULL) AS version_count
          FROM documents d JOIN document_versions v ON v.document_id=d.id
          WHERE (d.visibility='public' OR (d.visibility='private' AND d.case_id=?))
          AND d.deleted_at IS NULL AND v.deleted_at IS NULL
          AND v.version_no=(SELECT MAX(version_no) FROM document_versions WHERE document_id=d.id AND deleted_at IS NULL)
          ORDER BY d.updated_at DESC""", ((case_id,) if case_id else (None,))).fetchall()
        documents: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["versions"] = [dict(version) for version in self.db.execute(
                "SELECT id,version_no,filename,original_path,original_size,original_sha256,imported_at FROM document_versions "
                "WHERE document_id=? AND deleted_at IS NULL ORDER BY version_no DESC",
                (item["id"],),
            ).fetchall()]
            documents.append(item)
        return documents

    @_synchronised
    def get_document_original(self, document_id: str, version_id: str,
                              case_id: str | None = None) -> dict[str, Any] | None:
        scope = "d.visibility='public'" if not case_id else "(d.visibility='public' OR (d.visibility='private' AND d.case_id=?))"
        params: list[Any] = [case_id] if case_id else []
        params.extend([_clean(document_id, 120) or "", _clean(version_id, 120) or ""])
        row = self.db.execute(
            f"""SELECT d.id AS document_id,d.case_id,d.visibility,v.id AS version_id,v.filename,v.file_format,
                       v.original_path,v.original_size,v.original_sha256
                FROM documents d JOIN document_versions v ON v.document_id=d.id
               WHERE {scope} AND d.deleted_at IS NULL AND v.deleted_at IS NULL
                 AND d.id=? AND v.id=?""", params).fetchone()
        return dict(row) if row else None

    @_synchronised
    def get_case_record_original(self, record_id: str, case_id: str | None = None) -> dict[str, Any] | None:
        if case_id:
            row = self.db.execute(
                """SELECT r.* FROM case_records r LEFT JOIN documents d ON d.id=r.document_id
                   WHERE r.id=? AND d.deleted_at IS NULL AND
                     ((d.id IS NULL AND (r.case_id IS NULL OR r.case_id=?))
                      OR d.visibility='public'
                      OR (d.visibility='private' AND (r.case_id=? OR d.case_id=?)))""",
                (_clean(record_id, 120) or "", case_id, case_id, case_id),
            ).fetchone()
        else:
            row = self.db.execute(
                """SELECT r.* FROM case_records r LEFT JOIN documents d ON d.id=r.document_id
                   WHERE r.id=? AND d.deleted_at IS NULL AND
                     ((d.id IS NULL AND r.case_id IS NULL) OR d.visibility='public')""",
                (_clean(record_id, 120) or "",),
            ).fetchone()
        return dict(row) if row else None

    @_synchronised
    def search(self, query: str, *, case_id: str | None = None, limit: int = 10) -> dict[str, Any]:
        query = _clean(query, 1000) or ""
        terms = _terms(query)
        if not terms:
            return {"status": "no_hit", "query": query, "hits": []}
        params: list[Any] = [case_id] if case_id else []
        scope = "(d.visibility='public' OR (d.visibility='private' AND d.case_id=?))" if case_id else "d.visibility='public'"
        sql = f"""SELECT p.id AS passage_id,p.text,p.ordinal,p.page,p.heading,v.id AS version_id,v.version_no,
          d.id AS document_id,d.case_id,d.visibility,d.title,d.category,d.source,d.url,d.published_at,d.effective_date
          FROM passages p JOIN document_versions v ON v.id=p.version_id JOIN documents d ON d.id=v.document_id
          WHERE {scope} AND d.deleted_at IS NULL AND v.deleted_at IS NULL
          AND v.version_no=(SELECT MAX(version_no) FROM document_versions WHERE document_id=d.id AND deleted_at IS NULL)"""
        rows = self.db.execute(sql, params).fetchall()
        hits = []
        for row in rows:
            text = row["text"]
            normalized = text.lower()
            compact = _compact_cjk(text)
            matched = [term for term in terms if term in normalized or term in compact]
            if not matched:
                continue
            score = len(matched) + (4 if query.lower() in normalized or _compact_cjk(query) in compact else 0)
            item = dict(row)
            case_record = self.db.execute("SELECT id,case_number,court,judgment_date,body_status,source,url FROM case_records WHERE document_id=?", (row["document_id"],)).fetchone()
            if case_record:
                item["case_record_id"] = case_record["id"]
                item["case_number"] = case_record["case_number"]
                item["court"] = case_record["court"]
                item["judgment_date"] = case_record["judgment_date"]
                item["body_status"] = case_record["body_status"]
                item["verification"] = "仅摘要，待核实裁判全文" if case_record["body_status"] == "summary" else "已保存案例原文，引用前请回读"
            item["score"] = score
            item["location"] = f"第{row['page']}页，第{row['ordinal']}段" if row["page"] else f"第{row['ordinal']}段"
            item["matched_terms"] = matched[:12]
            hits.append(item)
        hits.sort(key=lambda item: (-item["score"], item["title"], item["ordinal"]))
        hits = hits[: max(1, min(int(limit), 50))]
        return {"status": "matched" if hits else "no_hit", "query": query, "terms": terms, "hits": hits}

    @_synchronised
    def create_task(self, question: str, *, case_id: str | None = None, external_allowed: bool = False,
                    external_confirmed: bool = False, steps: list[dict[str, Any]] | None = None,
                    external_materials: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        task_id = _id("task")
        created = now()
        if steps is None:
            steps = [{"id": f"S0{i}", "name": name, "status": "pending"} for i, name in enumerate(
                ["识别任务和案件边界", "本地资料检索", "事实与证据对照", "争点和反方审查", "引用与质量复核"], 0)]
        with self.db:
            self.db.execute("""INSERT INTO tasks(id,case_id,question,status,external_allowed,external_confirmed,answer,steps_json,citations_json,external_materials_json,answer_meta_json,error,created_at,updated_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (task_id, case_id, question, "running", int(external_allowed),
              int(external_confirmed), None, json.dumps(steps, ensure_ascii=False), "[]",
              json.dumps(external_materials or [], ensure_ascii=False), "{}", None, created, created))
        return self._get_task_unscoped(task_id) or {}

    def _format_task(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        for key in ("steps_json", "citations_json", "external_materials_json", "answer_meta_json"):
            raw = item.pop(key, "{}" if key == "answer_meta_json" else "[]")
            try:
                item[key[:-5]] = json.loads(raw)
            except (TypeError, ValueError, json.JSONDecodeError):
                item[key[:-5]] = {} if key == "answer_meta_json" else []
        item["external_allowed"] = bool(item["external_allowed"])
        item["external_confirmed"] = bool(item["external_confirmed"])
        return item

    def _get_task_unscoped(self, task_id: str) -> dict[str, Any] | None:
        return self._format_task(self.db.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)).fetchone())

    @_synchronised
    def finish_task(self, task_id: str, *, answer: str, citations: list[dict[str, Any]],
                    status: str = "completed", error: str | None = None,
                    steps: list[dict[str, Any]] | None = None,
                    external_materials: list[dict[str, Any]] | None = None,
                    answer_meta: dict[str, Any] | None = None) -> dict[str, Any]:
        stored_steps = self.db.execute("SELECT steps_json,external_materials_json,answer_meta_json FROM tasks WHERE id=?", (task_id,)).fetchone()
        parsed = steps if steps is not None else (json.loads(stored_steps[0]) if stored_steps else [])
        materials = external_materials if external_materials is not None else (json.loads(stored_steps[1]) if stored_steps else [])
        metadata = answer_meta if answer_meta is not None else (json.loads(stored_steps[2]) if stored_steps and stored_steps[2] else {})
        if steps is None:
            for step in parsed:
                step["status"] = "completed" if not error else "blocked"
        with self.db:
            self.db.execute("UPDATE tasks SET status=?,answer=?,citations_json=?,steps_json=?,external_materials_json=?,answer_meta_json=?,error=?,updated_at=? WHERE id=?",
                            (status, answer, json.dumps(citations, ensure_ascii=False), json.dumps(parsed, ensure_ascii=False),
                             json.dumps(materials, ensure_ascii=False), json.dumps(metadata, ensure_ascii=False), error, now(), task_id))
        return self._get_task_unscoped(task_id) or {}

    @_synchronised
    def get_task(self, task_id: str, case_id: str | None = None) -> dict[str, Any] | None:
        if case_id:
            row = self.db.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL AND (case_id=? OR case_id IS NULL)", (task_id, case_id)).fetchone()
        else:
            row = self.db.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL AND case_id IS NULL", (task_id,)).fetchone()
        return self._format_task(row)

    @_synchronised
    def list_tasks(self, query: str | None = None, case_id: str | None = None,
                   created_from: str | None = None, created_to: str | None = None) -> list[dict[str, Any]]:
        """List visible sessions with optional keyword and creation-date filters.

        Date values use ISO ``YYYY-MM-DD`` strings.  The upper bound is
        exclusive at the following UTC date so a selected end date includes
        sessions created at any time during that day.
        """
        scope = "deleted_at IS NULL AND (case_id=? OR case_id IS NULL)" if case_id else "deleted_at IS NULL AND case_id IS NULL"
        conditions = [scope]
        params: list[Any] = [case_id] if case_id else []
        if query:
            conditions.append("question LIKE ?")
            params.append(f"%{query}%")
        if created_from:
            try:
                start = date.fromisoformat(created_from)
            except ValueError as error:
                raise ValueError("created_from 必须是 YYYY-MM-DD") from error
            conditions.append("created_at >= ?")
            params.append(start.isoformat())
        if created_to:
            try:
                end = date.fromisoformat(created_to) + timedelta(days=1)
            except ValueError as error:
                raise ValueError("created_to 必须是 YYYY-MM-DD") from error
            conditions.append("created_at < ?")
            params.append(end.isoformat())
        if created_from and created_to and created_from > created_to:
            raise ValueError("开始日期不能晚于结束日期")
        where = " AND ".join(conditions)
        rows = self.db.execute(f"SELECT id FROM tasks WHERE {where} ORDER BY created_at DESC", params).fetchall()
        return [self.get_task(row[0], case_id) for row in rows if self.get_task(row[0], case_id)]

    @_synchronised
    def delete_task(self, task_id: str, case_id: str | None = None) -> dict[str, Any] | None:
        """Delete one research session while retaining its source materials.

        The returned task is a snapshot for the API audit response.  Case-scoped
        tasks can only be removed when the caller supplies the same case id.
        Public tasks have ``case_id`` set to null and can be removed without a
        case selection.
        """
        if case_id:
            row = self.db.execute(
                "SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL AND (case_id=? OR case_id IS NULL)",
                (task_id, case_id),
            ).fetchone()
        else:
            row = self.db.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL AND case_id IS NULL", (task_id,)).fetchone()
        task = self._format_task(row)
        if not task:
            return None
        with self.db:
            self.db.execute("UPDATE tasks SET deleted_at=?, updated_at=? WHERE id=?", (now(), now(), task_id))
        return {"task": task, "deleted": True}

    @_synchronised
    def delete_document_version(self, document_id: str, version_id: str,
                                case_id: str | None = None) -> dict[str, Any] | None:
        """Delete a selected material version and report the deletion impact.

        The material document is retained while another version remains.  If
        the selected version is the document's only version, the empty
        document and its case-record metadata are removed as well.  Research
        sessions keep their citation snapshots, so deleting source material
        does not silently rewrite prior work.
        """
        scope = "d.visibility='public'" if not case_id else "(d.visibility='public' OR (d.visibility='private' AND d.case_id=?))"
        params: tuple[Any, ...] = (case_id, document_id, version_id) if case_id else (document_id, version_id)
        row = self.db.execute(
            f"""SELECT d.id AS document_id,d.case_id,d.visibility,d.title,v.id AS version_id,
                       v.version_no,v.filename,
                       (SELECT COUNT(*) FROM document_versions WHERE document_id=d.id AND deleted_at IS NULL) AS version_count,
                       (SELECT COUNT(*) FROM passages WHERE version_id=v.id) AS passage_count
                FROM documents d JOIN document_versions v ON v.document_id=d.id
               WHERE {scope} AND d.deleted_at IS NULL AND v.deleted_at IS NULL AND d.id=? AND v.id=?""",
            params,
        ).fetchone()
        if not row:
            return None
        version_count = int(row["version_count"] or 0)
        task_snapshot_count = self.db.execute(
            "SELECT COUNT(*) FROM tasks WHERE citations_json LIKE ? OR external_materials_json LIKE ?",
            (f"%{version_id}%", f"%{version_id}%"),
        ).fetchone()[0]
        document_deleted = version_count <= 1
        with self.db:
            deleted_at = now()
            self.db.execute("UPDATE document_versions SET deleted_at=? WHERE id=?", (deleted_at, version_id))
            if document_deleted:
                self.db.execute("UPDATE documents SET deleted_at=?, updated_at=? WHERE id=?", (deleted_at, deleted_at, document_id))
            else:
                self.db.execute("UPDATE documents SET updated_at=? WHERE id=?", (now(), document_id))
        return {
            "deleted": True,
            "document_id": document_id,
            "version_id": version_id,
            "version_no": row["version_no"],
            "title": row["title"],
            "remaining_versions": max(version_count - 1, 0),
            "document_deleted": document_deleted,
            "passages_deleted": int(row["passage_count"] or 0),
            "task_snapshots_preserved": int(task_snapshot_count or 0),
        }

    @_synchronised
    def list_cards(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at FROM cards ORDER BY updated_at DESC").fetchall()
        return [self._format_card(row) for row in rows]

    def _format_card(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        for key in ("issues", "steps_json", "forbidden_json"):
            raw = item.pop(key, "[]")
            try:
                item[key[:-5] if key.endswith("_json") else key] = json.loads(raw or "[]")
            except (TypeError, ValueError, json.JSONDecodeError):
                item[key[:-5] if key.endswith("_json") else key] = []
        item["confirmed"] = bool(item.get("confirmed"))
        return item

    @_synchronised
    def create_card(self, name: str, content: str, source: str | None = None, *,
                    applicable_document: str | None = None, issues: list[str] | None = None,
                    steps: list[str] | None = None, forbidden: list[str] | None = None,
                    confirmed: bool = False) -> dict[str, Any]:
        name = _clean(name, 160) or "未命名写法卡"
        content = _clean(content, 20_000) or ""
        if not content:
            raise ValueError("写法卡内容不能为空")
        def normalise(values):
            if values is None:
                return []
            if not isinstance(values, list):
                raise ValueError("写法卡列表字段必须是数组")
            return [str(value).strip()[:500] for value in values if str(value).strip()][:30]
        issues = normalise(issues)
        steps = normalise(steps)
        forbidden = normalise(forbidden)
        existing_count = self.db.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        required = ["逐争点对照本案证据与原文段，缺证据明确标注", "主动寻找可能推翻初步判断的依据"]
        if existing_count == 0:
            steps = required + [step for step in steps if step not in required]
        card_id = _id("card")
        timestamp = now()
        with self.db:
            self.db.execute("""INSERT INTO cards(id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (card_id, name, content, _clean(source, 500),
              _clean(applicable_document, 200), json.dumps(issues, ensure_ascii=False), json.dumps(steps, ensure_ascii=False),
              json.dumps(forbidden, ensure_ascii=False), int(bool(confirmed)), timestamp, timestamp))
        return self._format_card(self.db.execute("SELECT id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at FROM cards WHERE id=?", (card_id,)).fetchone()) or {}

    @_synchronised
    def get_card(self, card_id: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at FROM cards WHERE id=?", (card_id,)).fetchone()
        return self._format_card(row)

    @_synchronised
    def update_card(self, card_id: str, **changes: Any) -> dict[str, Any] | None:
        current = self.get_card(card_id)
        if not current:
            return None
        allowed = {"name", "content", "source", "applicable_document", "issues", "steps", "forbidden", "confirmed"}
        changes = {key: value for key, value in changes.items() if key in allowed and value is not None}
        if "name" in changes:
            changes["name"] = _clean(changes["name"], 160) or current["name"]
        if "content" in changes:
            changes["content"] = _clean(changes["content"], 20_000) or current["content"]
        for key in ("issues", "steps", "forbidden"):
            if key in changes:
                if not isinstance(changes[key], list):
                    raise ValueError("写法卡列表字段必须是数组")
                changes[key + "_json"] = json.dumps([str(v).strip()[:500] for v in changes.pop(key) if str(v).strip()][:30], ensure_ascii=False)
        if "applicable_document" in changes:
            changes["applicable_document"] = _clean(changes["applicable_document"], 200)
        if "source" in changes:
            changes["source"] = _clean(changes["source"], 500)
        if "confirmed" in changes:
            changes["confirmed"] = int(bool(changes["confirmed"]))
        changes["updated_at"] = now()
        with self.db:
            self.db.execute("UPDATE cards SET " + ",".join(f"{key}=?" for key in changes) + " WHERE id=?", (*changes.values(), card_id))
        return self.get_card(card_id)

    @_synchronised
    def delete_card(self, card_id: str) -> bool:
        with self.db:
            cursor = self.db.execute("DELETE FROM cards WHERE id=?", (card_id,))
        return cursor.rowcount > 0

    @_synchronised
    def match_cards(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        terms = _terms(query)
        if not terms:
            return []
        hits = []
        for card in self.list_cards():
            haystack = " ".join([str(card.get("name") or ""), str(card.get("content") or ""), str(card.get("applicable_document") or ""), " ".join(str(item) for item in (card.get("issues") or []))]).lower()
            matched = [term for term in terms if term in haystack]
            if matched:
                card["match_score"] = len(matched) + (4 if query.lower() in haystack else 0)
                hits.append(card)
        hits.sort(key=lambda card: -card["match_score"])
        return hits[:max(1, min(int(limit), 10))]

    @_synchronised
    def export_backup(self, *, include_private: bool = False,
                      case_ids: list[str] | None = None) -> dict[str, Any]:
        """Export portable data with provider templates and without API keys."""
        selected = {str(value) for value in (case_ids or []) if str(value).strip()}

        def allowed(visibility: str | None, case_id: str | None) -> bool:
            if visibility == "public":
                return True
            return bool(include_private and case_id and (not selected or case_id in selected))

        cases = [dict(row) for row in self.db.execute(
            "SELECT id,name,created_at FROM cases ORDER BY created_at").fetchall()]
        documents: list[dict[str, Any]] = []
        for row in self.db.execute("SELECT * FROM documents ORDER BY created_at").fetchall():
            document = dict(row)
            if not allowed(document.get("visibility"), document.get("case_id")):
                continue
            document["versions"] = []
            for version_row in self.db.execute(
                "SELECT * FROM document_versions WHERE document_id=? ORDER BY version_no",
                (document["id"],)).fetchall():
                version = dict(version_row)
                version["passages"] = [dict(passage) for passage in self.db.execute(
                    "SELECT * FROM passages WHERE version_id=? ORDER BY ordinal",
                    (version["id"],)).fetchall()]
                document["versions"].append(version)
            documents.append(document)

        tasks = []
        for row in self.db.execute("SELECT * FROM tasks ORDER BY created_at").fetchall():
            task = dict(row)
            if allowed("private" if task.get("case_id") else "public", task.get("case_id")):
                tasks.append(task)
        export_records = []
        for row in self.db.execute("SELECT * FROM export_records ORDER BY created_at").fetchall():
            record = dict(row)
            if allowed("private" if record.get("case_id") else "public", record.get("case_id")):
                export_records.append(record)
        exported_cases = [case for case in cases if include_private and
                          (not selected or case["id"] in selected)]
        exported_case_ids = {case["id"] for case in exported_cases}
        case_members = [dict(row) for row in self.db.execute(
            "SELECT case_id,user_id,role,created_at,updated_at FROM case_members ORDER BY case_id,user_id"
        ).fetchall() if row["case_id"] in exported_case_ids]
        cards = [dict(row) for row in self.db.execute(
            "SELECT id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at FROM cards ORDER BY updated_at").fetchall()]
        case_records = []
        for row in self.db.execute("""SELECT r.*,d.visibility AS linked_visibility,d.case_id AS linked_case_id
                                      FROM case_records r LEFT JOIN documents d ON d.id=r.document_id
                                      ORDER BY r.updated_at""").fetchall():
            record_case_id = row["case_id"] or (row["linked_case_id"] if row["linked_visibility"] == "private" else None)
            record_visibility = "private" if record_case_id else "public"
            if not allowed(record_visibility, record_case_id):
                continue
            record = dict(row)
            record.pop("linked_visibility", None)
            record.pop("linked_case_id", None)
            record["case_id"] = record_case_id
            case_records.append(record)
        law_versions = [dict(row) for row in self.db.execute(
            "SELECT id,law_name,article,version_label,effective_from,effective_to,text,source_url,source_name,source_status,content_hash,created_at FROM law_versions ORDER BY law_name,article,effective_from").fetchall()]
        scholar_books: list[dict[str, Any]] = []
        scholar_passages: list[dict[str, Any]] = []
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scholar_books'").fetchone():
            scholar_books = [dict(row) for row in self.db.execute(
                "SELECT id,scholar,title,edition,version,source,filename,content_hash,imported_at FROM scholar_books ORDER BY scholar,title,edition,version").fetchall()]
            scholar_passages = [dict(row) for row in self.db.execute(
                "SELECT id,book_id,page,ordinal,text,content_kind,verification FROM scholar_passages ORDER BY book_id,ordinal").fetchall()]
        provider_configs = []
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='provider_configs'").fetchone():
            provider_configs = [{
                "id": row["id"], "name": row["name"], "protocol": row["protocol"],
                "base_url": row["base_url"], "model": row["model"],
                "key_ref": row["key_ref"], "active": bool(row["active"]),
                "api_key_required": True,
            } for row in self.db.execute(
                "SELECT id,name,protocol,base_url,model,key_ref,active FROM provider_configs "
                "ORDER BY active DESC, updated_at DESC"
            ).fetchall()]
        backup = {"type": "law-workbench-backup", "schema_version": 1, "created_at": now(),
                  "includes_private": bool(include_private), "case_ids": sorted(selected),
                  "cases": exported_cases, "case_members": case_members, "documents": documents, "case_records": case_records,
                  "cards": cards, "law_versions": law_versions, "scholar_books": scholar_books,
                  "scholar_passages": scholar_passages, "tasks": tasks, "export_records": export_records,
                  "provider_configs": provider_configs, "contains_secrets": False,
                  "originals": {"directory": self.originals_dir.name or "originals",
                                "directory_configured": self.originals_dir_configured,
                                "binary_included": False}}
        backup["integrity"] = {"algorithm": "sha256", "digest": _backup_digest(backup)}
        return backup

    def _collect_backup_artifacts(self, backup: dict[str, Any]) -> list[tuple[dict[str, Any], Path]]:
        artifacts: dict[tuple[str, str], tuple[dict[str, Any], Path]] = {}

        def register(kind: str, relative_path: Any, expected_size: Any = 0,
                     expected_sha256: Any = None, case_id: Any = None,
                     visibility: str = "public") -> None:
            if not relative_path:
                return
            relative = str(relative_path).replace("\\", "/")
            path = self.resolve_original_path(relative) if kind == "original" else self.resolve_export_path(relative)
            if not path.is_file():
                raise ValueError(f"备份缺少{kind}文件：{relative}")
            raw = path.read_bytes()
            size = len(raw)
            sha256 = hashlib.sha256(raw).hexdigest()
            if expected_size and int(expected_size) != size:
                raise ValueError(f"备份文件大小校验失败：{relative}")
            if expected_sha256 and str(expected_sha256) != sha256:
                raise ValueError(f"备份文件哈希校验失败：{relative}")
            key = (kind, relative)
            if key in artifacts:
                existing, existing_path = artifacts[key]
                if existing["sha256"] != sha256 or existing["size"] != size:
                    raise ValueError(f"备份文件引用不一致：{relative}")
                if visibility == "public" or existing.get("visibility") == "public":
                    existing["visibility"] = "public"
                    existing["case_id"] = None
                return
            archive_root = "originals" if kind == "original" else "exports"
            artifacts[key] = ({
                "kind": kind, "relative_path": relative,
                "archive_path": f"{archive_root}/{relative}",
                "size": size, "sha256": sha256,
                "case_id": case_id if visibility == "private" else None,
                "visibility": visibility,
            }, path)

        for document in backup.get("documents", []):
            if not isinstance(document, dict):
                continue
            visibility = str(document.get("visibility") or "public")
            for version in document.get("versions", []):
                if isinstance(version, dict):
                    register("original", version.get("original_path"), version.get("original_size"),
                             version.get("original_sha256"), document.get("case_id"), visibility)
        for record in backup.get("case_records", []):
            if isinstance(record, dict):
                visibility = "private" if record.get("case_id") else "public"
                register("original", record.get("original_path"), record.get("original_size"),
                         record.get("original_sha256"), record.get("case_id"), visibility)
        for record in backup.get("export_records", []):
            if not isinstance(record, dict) or record.get("status") != "completed":
                continue
            visibility = "private" if record.get("case_id") else "public"
            register("export", record.get("relative_path"), record.get("file_size"),
                     None, record.get("case_id"), visibility)
        return list(artifacts.values())

    @_synchronised
    def create_backup_package(self, *, include_private: bool = False,
                              case_ids: list[str] | None = None) -> bytes:
        """Create a cross-platform ZIP package containing the JSON manifest and selected files."""
        backup = self.export_backup(include_private=include_private, case_ids=case_ids)
        artifacts = self._collect_backup_artifacts(backup)
        backup["originals"] = {**backup.get("originals", {}), "binary_included": True}
        backup["package"] = {
            "format": "law-workbench-zip",
            "schema_version": 1,
            "artifacts": [item[0] for item in artifacts],
        }
        backup["integrity"] = {"algorithm": "sha256", "digest": _backup_digest(backup)}
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(backup, ensure_ascii=False, indent=2).encode("utf-8"))
            for artifact, path in artifacts:
                archive.writestr(artifact["archive_path"], path.read_bytes())
        return output.getvalue()

    @staticmethod
    def _validate_backup_envelope(payload: dict[str, Any]) -> None:
        if not isinstance(payload, dict) or payload.get("type") != "law-workbench-backup":
            raise ValueError("备份文件类型不正确")
        if int(payload.get("schema_version", 0)) != 1:
            raise ValueError("不支持的备份版本")
        integrity = payload.get("integrity")
        if not isinstance(integrity, dict):
            raise ValueError("备份缺少完整性校验摘要")
        if integrity.get("algorithm") != "sha256" or not isinstance(integrity.get("digest"), str):
            raise ValueError("备份完整性校验摘要格式不正确")
        if integrity["digest"] != _backup_digest(payload):
            raise ValueError("备份完整性校验失败，拒绝恢复")
        if payload.get("contains_secrets"):
            raise ValueError("备份文件包含不允许恢复的密钥字段")

    @_synchronised
    def restore_backup_package(self, package: bytes, *, include_private: bool = False,
                               case_ids: list[str] | None = None) -> dict[str, int]:
        """Restore a ZIP migration package into this database and its sibling directories."""
        if not isinstance(package, (bytes, bytearray)):
            raise ValueError("迁移包必须是二进制内容")
        selected = {str(value) for value in (case_ids or []) if str(value).strip()}

        def allowed(case_id: str | None) -> bool:
            return not case_id or (include_private and (not selected or case_id in selected))

        with zipfile.ZipFile(io.BytesIO(bytes(package)), "r") as archive:
            names = archive.namelist()
            if "manifest.json" not in names:
                raise ValueError("迁移包缺少 manifest.json")
            if len(names) != len(set(names)):
                raise ValueError("迁移包包含重复文件名")
            for name in names:
                if name == "manifest.json":
                    continue
                parts = name.split("/")
                if "\\" in name or name.startswith("/") or any(part in {"", ".", ".."} for part in parts):
                    raise ValueError("迁移包包含无效路径")
                if not (name.startswith("originals/") or name.startswith("exports/")):
                    raise ValueError("迁移包包含未声明文件")
            try:
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError("迁移包 manifest.json 无效") from error
            self._validate_backup_envelope(manifest)
            package_info = manifest.get("package")
            if not isinstance(package_info, dict) or package_info.get("format") != "law-workbench-zip":
                raise ValueError("迁移包格式不正确")
            raw_artifacts = package_info.get("artifacts")
            if not isinstance(raw_artifacts, list):
                raise ValueError("迁移包缺少文件清单")
            listed_archive_paths = {item.get("archive_path") for item in raw_artifacts if isinstance(item, dict)}
            if any(name != "manifest.json" and name not in listed_archive_paths for name in names):
                raise ValueError("迁移包包含未声明文件")
            expected: set[tuple[str, str, str | None]] = set()
            for document in manifest.get("documents", []):
                if not isinstance(document, dict):
                    continue
                for version in document.get("versions", []):
                    if isinstance(version, dict) and version.get("original_path"):
                        expected.add(("original", str(version["original_path"]).replace("\\", "/"), document.get("case_id")))
            for record in manifest.get("case_records", []):
                if isinstance(record, dict) and record.get("original_path"):
                    expected.add(("original", str(record["original_path"]).replace("\\", "/"), record.get("case_id")))
            for record in manifest.get("export_records", []):
                if isinstance(record, dict) and record.get("status") == "completed" and record.get("relative_path"):
                    expected.add(("export", str(record["relative_path"]).replace("\\", "/"), record.get("case_id")))
            staged_keys: set[tuple[str, str]] = set()
            created_paths: list[Path] = []
            try:
                for raw_artifact in raw_artifacts:
                    if not isinstance(raw_artifact, dict):
                        raise ValueError("迁移包文件清单无效")
                    kind = raw_artifact.get("kind")
                    relative = str(raw_artifact.get("relative_path") or "").replace("\\", "/")
                    case_id = raw_artifact.get("case_id")
                    if kind not in {"original", "export"} or not relative or not allowed(case_id):
                        continue
                    if (kind, relative, case_id) not in expected and not any(item[0] == kind and item[1] == relative for item in expected):
                        raise ValueError(f"迁移包包含孤立文件：{relative}")
                    root_name = "originals" if kind == "original" else "exports"
                    archive_path = f"{root_name}/{relative}"
                    if raw_artifact.get("archive_path") != archive_path or archive_path not in names:
                        raise ValueError(f"迁移包文件路径不匹配：{relative}")
                    path = self.resolve_original_path(relative) if kind == "original" else self.resolve_export_path(relative)
                    raw = archive.read(archive_path)
                    if len(raw) != int(raw_artifact.get("size", -1)):
                        raise ValueError(f"迁移包文件大小校验失败：{relative}")
                    if hashlib.sha256(raw).hexdigest() != raw_artifact.get("sha256"):
                        raise ValueError(f"迁移包文件哈希校验失败：{relative}")
                    key = (kind, relative)
                    if key in staged_keys:
                        continue
                    staged_keys.add(key)
                    if path.exists():
                        if not path.is_file() or path.read_bytes() != raw:
                            raise ValueError(f"目标文件已存在且校验不一致：{relative}")
                        continue
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.restore")
                    try:
                        temporary_path.write_bytes(raw)
                        os.replace(temporary_path, path)
                    finally:
                        temporary_path.unlink(missing_ok=True)
                    created_paths.append(path)
                counts = self.restore_backup(manifest, include_private=include_private, case_ids=case_ids)
                return counts
            except Exception:
                for path in reversed(created_paths):
                    path.unlink(missing_ok=True)
                raise

    @_synchronised
    def restore_backup(self, payload: dict[str, Any], *, include_private: bool = False,
                       case_ids: list[str] | None = None) -> dict[str, int]:
        self._validate_backup_envelope(payload)
        selected = {str(value) for value in (case_ids or []) if str(value).strip()}

        def allowed(visibility: str | None, case_id: str | None) -> bool:
            if visibility == "public":
                return True
            return bool(include_private and case_id and (not selected or case_id in selected))

        counts = {"cases_added": 0, "case_members_added": 0, "documents_added": 0, "versions_added": 0,
                  "passages_added": 0, "cards_added": 0, "tasks_added": 0,
                  "law_versions_added": 0, "case_records_added": 0, "scholar_books_added": 0,
                  "scholar_passages_added": 0, "export_records_added": 0, "private_skipped": 0}
        with self.db:
            for raw_case in payload.get("cases", []):
                if not isinstance(raw_case, dict):
                    continue
                case_id = _clean(raw_case.get("id"), 80)
                if not case_id or not include_private or (selected and case_id not in selected):
                    continue
                before = self.db.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone()
                self.db.execute("INSERT OR IGNORE INTO cases(id,name,created_at) VALUES(?,?,?)",
                                (case_id, _clean(raw_case.get("name"), 120) or case_id,
                                 _clean(raw_case.get("created_at"), 80) or now()))
                counts["cases_added"] += int(before is None)

            for raw_member in payload.get("case_members", []):
                if not isinstance(raw_member, dict):
                    continue
                case_id = _clean(raw_member.get("case_id"), 80)
                user_id = _clean(raw_member.get("user_id"), 200)
                role = _clean(raw_member.get("role"), 40) or "viewer"
                if not case_id or not user_id or role not in {"owner", "editor", "viewer"}:
                    continue
                if not allowed("private", case_id) or not self.db.execute(
                        "SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
                    continue
                before = self.db.execute(
                    "SELECT 1 FROM case_members WHERE case_id=? AND user_id=?", (case_id, user_id),
                ).fetchone()
                self.db.execute(
                    "INSERT OR IGNORE INTO case_members(case_id,user_id,role,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (case_id, user_id, role, _clean(raw_member.get("created_at"), 80) or now(),
                     _clean(raw_member.get("updated_at"), 80) or now()),
                )
                counts["case_members_added"] += int(before is None)

            for raw_document in payload.get("documents", []):
                if not isinstance(raw_document, dict):
                    continue
                visibility, case_id = raw_document.get("visibility"), raw_document.get("case_id")
                if not allowed(visibility, case_id):
                    if visibility == "private":
                        counts["private_skipped"] += 1
                    continue
                document_id = _clean(raw_document.get("id"), 100)
                if not document_id or visibility not in {"public", "private"}:
                    continue
                if visibility == "private" and case_id and not self.db.execute(
                        "SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
                    self.db.execute("INSERT OR IGNORE INTO cases(id,name,created_at) VALUES(?,?,?)",
                                    (case_id, case_id, now()))
                before = self.db.execute("SELECT 1 FROM documents WHERE id=?", (document_id,)).fetchone()
                self.db.execute("""INSERT OR IGNORE INTO documents
                    (id,case_id,visibility,title,category,source,url,published_at,effective_date,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (document_id, case_id, visibility,
                    _clean(raw_document.get("title"), 300) or "未命名资料", _clean(raw_document.get("category")),
                    _clean(raw_document.get("source")), _clean(raw_document.get("url"), 2000),
                    _clean(raw_document.get("published_at")), _clean(raw_document.get("effective_date")),
                    _clean(raw_document.get("created_at"), 80) or now(), _clean(raw_document.get("updated_at"), 80) or now()))
                counts["documents_added"] += int(before is None)
                for raw_version in raw_document.get("versions", []):
                    if not isinstance(raw_version, dict):
                        continue
                    version_id, content, content_hash = (_clean(raw_version.get("id"), 100),
                                                          raw_version.get("content"), raw_version.get("content_hash"))
                    if not version_id or not isinstance(content, str) or not isinstance(content_hash, str):
                        continue
                    if hashlib.sha256(content.encode("utf-8")).hexdigest() != content_hash:
                        raise ValueError(f"备份正文校验失败：{document_id}")
                    original_path = _clean(raw_version.get("original_path"), 500)
                    if original_path:
                        self.resolve_original_path(original_path)
                    before_version = self.db.execute("SELECT 1 FROM document_versions WHERE id=?", (version_id,)).fetchone()
                    self.db.execute("""INSERT OR IGNORE INTO document_versions
                        (id,document_id,version_no,content_hash,filename,file_format,content,original_path,original_size,original_sha256,imported_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (version_id, document_id, int(raw_version.get("version_no", 1)),
                        content_hash, _clean(raw_version.get("filename"), 240) or "restore.txt",
                        _clean(raw_version.get("file_format"), 20) or "txt", content, original_path,
                        max(0, int(raw_version.get("original_size", 0) or 0)), _clean(raw_version.get("original_sha256"), 64),
                        _clean(raw_version.get("imported_at"), 80) or now()))
                    counts["versions_added"] += int(before_version is None)
                    for raw_passage in raw_version.get("passages", []):
                        if not isinstance(raw_passage, dict):
                            continue
                        passage_id, text = _clean(raw_passage.get("id"), 100), raw_passage.get("text")
                        if not passage_id or not isinstance(text, str) or not text.strip():
                            continue
                        before_passage = self.db.execute("SELECT 1 FROM passages WHERE id=?", (passage_id,)).fetchone()
                        self.db.execute("""INSERT OR IGNORE INTO passages
                            (id,version_id,ordinal,page,heading,text) VALUES(?,?,?,?,?,?)""",
                            (passage_id, version_id, int(raw_passage.get("ordinal", 1)), raw_passage.get("page"),
                             _clean(raw_passage.get("heading")), text))
                        counts["passages_added"] += int(before_passage is None)

            for raw_record in payload.get("case_records", []):
                if not isinstance(raw_record, dict):
                    continue
                record_id, case_id = _clean(raw_record.get("id"), 100), raw_record.get("case_id")
                if not record_id or not allowed("private" if case_id else "public", case_id):
                    if case_id:
                        counts["private_skipped"] += 1
                    continue
                before = self.db.execute("SELECT 1 FROM case_records WHERE id=?", (record_id,)).fetchone()
                original_path = _clean(raw_record.get("original_path"), 500)
                if original_path:
                    self.resolve_original_path(original_path)
                self.db.execute("""INSERT OR IGNORE INTO case_records
                    (id,document_id,case_id,title,case_number,court,judgment_date,source,url,body_status,identity_hash,original_filename,original_path,original_size,original_sha256,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (record_id, _clean(raw_record.get("document_id"), 100), case_id,
                    _clean(raw_record.get("title"), 300) or "未命名案例", _clean(raw_record.get("case_number"), 160),
                    _clean(raw_record.get("court"), 200), _clean(raw_record.get("judgment_date"), 40),
                    _clean(raw_record.get("source"), 500), _clean(raw_record.get("url"), 2000),
                    _clean(raw_record.get("body_status"), 20) or "pending", _clean(raw_record.get("identity_hash"), 100) or record_id,
                    _clean(raw_record.get("original_filename"), 240), original_path,
                    max(0, int(raw_record.get("original_size", 0) or 0)), _clean(raw_record.get("original_sha256"), 64),
                    _clean(raw_record.get("created_at"), 80) or now(), _clean(raw_record.get("updated_at"), 80) or now()))
                counts["case_records_added"] = counts.get("case_records_added", 0) + int(before is None)

            for raw_card in payload.get("cards", []):
                if not isinstance(raw_card, dict):
                    continue
                card_id, content = _clean(raw_card.get("id"), 100), raw_card.get("content")
                if not card_id or not isinstance(content, str) or not content.strip():
                    continue
                before = self.db.execute("SELECT 1 FROM cards WHERE id=?", (card_id,)).fetchone()
                self.db.execute("""INSERT OR IGNORE INTO cards
                    (id,name,content,source,applicable_document,issues,steps_json,forbidden_json,confirmed,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (card_id, _clean(raw_card.get("name"), 160) or "未命名写法卡", content,
                    _clean(raw_card.get("source"), 500), _clean(raw_card.get("applicable_document"), 200),
                    raw_card.get("issues", "[]") if isinstance(raw_card.get("issues"), str) else json.dumps(raw_card.get("issues", []), ensure_ascii=False),
                    raw_card.get("steps_json", "[]"), raw_card.get("forbidden_json", "[]"), int(bool(raw_card.get("confirmed"))),
                    _clean(raw_card.get("created_at"), 80) or now(), _clean(raw_card.get("updated_at"), 80) or now()))
                counts["cards_added"] += int(before is None)

            for raw_law in payload.get("law_versions", []):
                if not isinstance(raw_law, dict):
                    continue
                law_id = _clean(raw_law.get("id"), 100)
                text = raw_law.get("text")
                content_hash = raw_law.get("content_hash")
                if not law_id or not isinstance(text, str) or not isinstance(content_hash, str):
                    continue
                if hashlib.sha256(text.encode("utf-8")).hexdigest() != content_hash:
                    raise ValueError(f"备份法源正文校验失败：{law_id}")
                before = self.db.execute("SELECT 1 FROM law_versions WHERE id=?", (law_id,)).fetchone()
                self.db.execute("""INSERT OR IGNORE INTO law_versions
                    (id,law_name,article,version_label,effective_from,effective_to,text,source_url,source_name,source_status,content_hash,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (law_id, _clean(raw_law.get("law_name"), 300) or "未命名法律",
                    _clean(raw_law.get("article"), 100), _clean(raw_law.get("version_label"), 120) or "未标明版本",
                    _clean(raw_law.get("effective_from"), 20), _clean(raw_law.get("effective_to"), 20), text,
                    _clean(raw_law.get("source_url"), 2000) or "", _clean(raw_law.get("source_name"), 200) or "",
                    _clean(raw_law.get("source_status"), 50) or "official_verified", content_hash,
                    _clean(raw_law.get("created_at"), 80) or now()))
                counts["law_versions_added"] += int(before is None)

            scholar_table = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scholar_books'").fetchone()
            if scholar_table:
                for raw_book in payload.get("scholar_books", []):
                    if not isinstance(raw_book, dict):
                        continue
                    book_id = _clean(raw_book.get("id"), 100)
                    scholar = _clean(raw_book.get("scholar"), 120)
                    title = _clean(raw_book.get("title"), 300)
                    if not book_id or not scholar or not title:
                        continue
                    before = self.db.execute("SELECT 1 FROM scholar_books WHERE id=?", (book_id,)).fetchone()
                    self.db.execute("""INSERT OR IGNORE INTO scholar_books
                        (id,scholar,title,edition,version,source,filename,content_hash,imported_at)
                        VALUES(?,?,?,?,?,?,?,?,?)""", (book_id, scholar, title,
                        _clean(raw_book.get("edition"), 120), _clean(raw_book.get("version"), 120),
                        _clean(raw_book.get("source"), 1000), _clean(raw_book.get("filename"), 240) or "restore.txt",
                        _clean(raw_book.get("content_hash"), 100), _clean(raw_book.get("imported_at"), 80) or now()))
                    counts["scholar_books_added"] += int(before is None)
                for raw_passage in payload.get("scholar_passages", []):
                    if not isinstance(raw_passage, dict):
                        continue
                    passage_id = _clean(raw_passage.get("id"), 100)
                    book_id = _clean(raw_passage.get("book_id"), 100)
                    text = raw_passage.get("text")
                    if not passage_id or not book_id or not isinstance(text, str) or not text.strip():
                        continue
                    if not self.db.execute("SELECT 1 FROM scholar_books WHERE id=?", (book_id,)).fetchone():
                        continue
                    before = self.db.execute("SELECT 1 FROM scholar_passages WHERE id=?", (passage_id,)).fetchone()
                    self.db.execute("""INSERT OR IGNORE INTO scholar_passages
                        (id,book_id,page,ordinal,text,content_kind,verification) VALUES(?,?,?,?,?,?,?)""",
                        (passage_id, book_id, raw_passage.get("page"), int(raw_passage.get("ordinal", 1)), text,
                         _clean(raw_passage.get("content_kind"), 20) or "原话",
                         _clean(raw_passage.get("verification"), 200) or "待核实：请回读同版原文"))
                    counts["scholar_passages_added"] += int(before is None)

            for raw_task in payload.get("tasks", []):
                if not isinstance(raw_task, dict):
                    continue
                case_id = raw_task.get("case_id")
                if not allowed("private" if case_id else "public", case_id):
                    continue
                task_id = _clean(raw_task.get("id"), 100)
                if not task_id or not isinstance(raw_task.get("question"), str):
                    continue
                before = self.db.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone()
                self.db.execute("""INSERT OR IGNORE INTO tasks
                    (id,case_id,question,status,external_allowed,external_confirmed,answer,steps_json,citations_json,external_materials_json,answer_meta_json,error,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (task_id, case_id, raw_task["question"], raw_task.get("status", "completed"),
                    int(bool(raw_task.get("external_allowed"))), int(bool(raw_task.get("external_confirmed"))), raw_task.get("answer"),
                    raw_task.get("steps_json", "[]"), raw_task.get("citations_json", "[]"), raw_task.get("external_materials_json", "[]"), raw_task.get("answer_meta_json", "{}"), raw_task.get("error"),
                    _clean(raw_task.get("created_at"), 80) or now(), _clean(raw_task.get("updated_at"), 80) or now()))
                counts["tasks_added"] += int(before is None)
            for raw_export in payload.get("export_records", []):
                if not isinstance(raw_export, dict):
                    continue
                case_id = raw_export.get("case_id")
                if not allowed("private" if case_id else "public", case_id):
                    if case_id:
                        counts["private_skipped"] += 1
                    continue
                export_id = _clean(raw_export.get("id"), 120)
                task_id = _clean(raw_export.get("task_id"), 120)
                relative_path = _clean(raw_export.get("relative_path"), 500)
                if not export_id or not task_id or not relative_path:
                    continue
                self.resolve_export_path(relative_path)
                warnings_json = raw_export.get("warnings_json", "[]")
                if not isinstance(warnings_json, str):
                    warnings_json = json.dumps(warnings_json if isinstance(warnings_json, list) else [], ensure_ascii=False)
                before = self.db.execute("SELECT 1 FROM export_records WHERE id=?", (export_id,)).fetchone()
                self.db.execute("""INSERT OR IGNORE INTO export_records
                    (id,task_id,case_id,file_format,filename,relative_path,status,file_size,citations_count,warnings_json,error,created_at,completed_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (export_id, task_id, case_id,
                    _clean(raw_export.get("file_format"), 20) or "docx", _clean(raw_export.get("filename"), 240) or "export.docx",
                    relative_path, _clean(raw_export.get("status"), 40) or "failed", max(0, int(raw_export.get("file_size", 0) or 0)),
                    max(0, int(raw_export.get("citations_count", 0) or 0)), warnings_json, _clean(raw_export.get("error"), 500),
                    _clean(raw_export.get("created_at"), 80) or now(), _clean(raw_export.get("completed_at"), 80)))
                counts["export_records_added"] = counts.get("export_records_added", 0) + int(before is None)
        return counts




    def _parse_case_metadata(self, filename: str, raw: bytes, item: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
        text = ""
        parsed: dict[str, Any] = {}
        file_format = Path(filename).suffix.lower().lstrip(".") or "txt"
        if raw:
            try:
                parsed, text, file_format = extract_bytes(filename, raw)
            except ValueError:
                if Path(filename).suffix.lower() == ".pdf":
                    raise
                text = raw.decode("utf-8-sig", errors="replace")
        source_metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        parsed.update({key: value for key, value in source_metadata.items() if value is not None})
        # Accept the labels used by common public case exports in addition to
        # the canonical storage names.  Keep the canonical key when both are
        # present so an explicit caller value wins.
        aliases = {
            "case_no": "case_number", "caseNo": "case_number", "number": "case_number",
            "date": "judgment_date", "decision_date": "judgment_date", "judgmentDate": "judgment_date",
            "source_name": "source", "source_url": "url", "link": "url",
        }
        for alias, canonical in aliases.items():
            if parsed.get(canonical) is None and parsed.get(alias) is not None:
                parsed[canonical] = parsed[alias]
        summary_value = source_metadata.get("summary", item.get("summary"))
        if not text.strip() and isinstance(summary_value, str) and summary_value.strip() and summary_value.strip().lower() not in {"true", "false"}:
            text = summary_value.strip()
            parsed.setdefault("body_status", "summary")
        for key in ("title", "case_number", "court", "judgment_date", "source", "url", "body_status"):
            if item.get(key) is not None:
                parsed[key] = item[key]
        for alias, canonical in aliases.items():
            if parsed.get(canonical) is None and item.get(alias) is not None:
                parsed[canonical] = item[alias]
        labels = {
            "标题": "title", "案号": "case_number", "案?号": "case_number", "法院": "court",
            "审理法院": "court", "裁判日期": "judgment_date", "判决日期": "judgment_date",
            "日期": "judgment_date", "来源": "source", "原链接": "url", "正文状态": "body_status",
        }
        label_text = text
        if Path(filename).suffix.lower() in {".txt", ".md", ".markdown", ""} and raw:
            label_text = raw.decode("utf-8-sig", errors="replace")
        for line in label_text.replace("\r", "\n").split("\n")[:50]:
            match = re.match(r"^\s*(标题|案号|案?号|法院|审理法院|裁判日期|判决日期|日期|来源|原链接|正文状态)\s*[：:]\s*(.*)$", line)
            if match:
                parsed.setdefault(labels[match.group(1)], match.group(2).strip())
        body = text.strip()
        title = _clean(parsed.get("title"), 300) or next((line.strip() for line in text.splitlines() if line.strip()), Path(filename).stem or "未命名案例")
        case_number = _clean(parsed.get("case_number"), 160)
        if not case_number:
            match = re.search(r"[（(]?\d{4}[）)]?[\u4e00-\u9fffA-Za-z0-9-]{2,40}(?:号|字)?", text)
            case_number = match.group(0).strip() if match else None
        court = _clean(parsed.get("court"), 200)
        if not court:
            match = re.search(r"[\u4e00-\u9fffA-Za-z]{2,40}人民法院", text)
            court = match.group(0) if match else None
        judgment_date = _clean(parsed.get("judgment_date"), 40)
        if judgment_date:
            match = re.search(r"(?:19|20)\d{2}\s*[年/-]\s*\d{1,2}\s*[月/-]\s*\d{1,2}", judgment_date)
            judgment_date = re.sub(r"\s+", "", match.group(0)) if match else judgment_date
        if not judgment_date:
            match = re.search(r"(?:19|20)\d{2}\s*[年/-]\s*\d{1,2}\s*[月/-]\s*\d{1,2}", text)
            judgment_date = re.sub(r"\s+", "", match.group(0)) if match else None
        body_status = str(parsed.get("body_status") or "").strip().lower()
        summary_flag = any(source.get(key) is True for source in (item, source_metadata) for key in ("is_summary", "is_abstract", "summary"))
        if body_status in {"摘要", "summary", "仅摘要", "摘要版", "abstract"} or summary_flag:
            body_status = "summary"
        elif body_status in {"待补", "pending", "待补正文", "link_only"} or not body:
            body_status = "pending"
        else:
            body_status = "full"
        return {"title": title, "case_number": case_number, "court": court, "judgment_date": judgment_date,
                "source": _clean(parsed.get("source"), 500), "url": _clean(parsed.get("url"), 2000),
                "body_status": body_status}, body, file_format

    @_synchronised
    def import_case_payload(self, item: dict[str, Any], *, case_id: str | None = None,
                            visibility: str = "public") -> dict[str, Any]:
        if not isinstance(item, dict):
            raise ValueError("案例文件项无效")
        if visibility not in {"public", "private"}:
            raise ValueError("visibility 必须是 public 或 private")
        if visibility == "private" and not case_id:
            raise ValueError("私人案例必须指定 case_id")
        if case_id and not self.db.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
            # Match ordinary document import behavior even for metadata-only
            # records, which have no document import call to create the case.
            self.create_case(case_id, case_id)
        filename = _clean(item.get("filename") or item.get("name"), 240) or "case.txt"
        if item.get("content_base64") is not None:
            try:
                raw = base64.b64decode(item["content_base64"], validate=True)
            except Exception as exc:
                raise ValueError("content_base64 无效") from exc
        elif isinstance(item.get("content"), str):
            raw = item["content"].encode("utf-8")
        else:
            raw = b""
        metadata, body, file_format = self._parse_case_metadata(filename, raw, item)
        if not metadata.get("source"):
            metadata["source"] = filename
        body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest() if body else "pending"
        identity = json.dumps([case_id, visibility, metadata.get("title"), metadata.get("case_number"), metadata.get("court"), metadata.get("judgment_date"), metadata.get("url"), body_hash, metadata.get("body_status")], ensure_ascii=False, sort_keys=True)
        identity_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        existing = self.db.execute("SELECT id,document_id,original_filename,original_path,original_size,original_sha256 FROM case_records WHERE identity_hash=?", (identity_hash,)).fetchone()
        if existing:
            original_info = {
                "original_filename": existing[2], "original_path": existing[3],
                "original_size": existing[4], "original_sha256": existing[5],
            }
            if raw and not existing[3]:
                original_info = self._store_original(existing[0], filename, raw) or original_info
                try:
                    with self.db:
                        self.db.execute(
                            "UPDATE case_records SET original_filename=?,original_path=?,original_size=?,original_sha256=?,updated_at=? WHERE id=?",
                            (original_info.get("original_filename"), original_info.get("original_path"),
                             original_info.get("original_size", 0), original_info.get("original_sha256"), now(), existing[0]),
                        )
                except Exception:
                    if original_info.get("original_path"):
                        self.resolve_original_path(original_info["original_path"]).unlink(missing_ok=True)
                    raise
            return {"status": "duplicate", "case_record_id": existing[0], "document_id": existing[1], "title": metadata["title"], "filename": filename, "body_status": metadata["body_status"], **original_info}
        natural = self.db.execute("""SELECT id,document_id FROM case_records
            WHERE COALESCE(case_id,'')=COALESCE(?, '') AND COALESCE(case_number,'')=COALESCE(?, '')
              AND COALESCE(court,'')=COALESCE(?, '') AND title=? ORDER BY updated_at DESC LIMIT 1""",
            (case_id, metadata.get("case_number"), metadata.get("court"), metadata["title"])).fetchone()
        document_id = None
        import_result: dict[str, Any] | None = None
        preserved_document_id = None
        record_id = natural[0] if natural else _id("case_record")
        original_info: dict[str, Any] | None = None
        input_original_info: dict[str, Any] | None = None
        stored_original_paths: set[str] = set()
        if natural:
            current_record = self.db.execute("SELECT document_id,body_status,original_filename,original_path,original_size,original_sha256 FROM case_records WHERE id=?", (natural[0],)).fetchone()
            if current_record and current_record[2]:
                original_info = {
                    "original_filename": current_record[2], "original_path": current_record[3],
                    "original_size": current_record[4], "original_sha256": current_record[5],
                }
            if current_record and current_record[0] and current_record[1] == "full" and metadata["body_status"] in {"pending", "summary"}:
                # A later link or summary cannot replace an already imported
                # full text. Keep the record searchable from the full source.
                preserved_document_id = current_record[0]
                document_id = preserved_document_id
                metadata["body_status"] = "full"
        if not preserved_document_id and metadata["body_status"] != "pending" and body:
            import_filename, import_raw = filename, raw
            # API callers may provide a structured metadata summary without a
            # physical file.  Store that text as a TXT version while retaining
            # the original filename as the case source metadata.
            if Path(import_filename).suffix.lower() not in {".pdf", ".docx", ".txt", ".md", ".markdown", ""}:
                import_filename, import_raw = f"{Path(import_filename).stem or 'case'}.txt", body.encode("utf-8")
            if raw and Path(filename).suffix.lower() not in {".pdf", ".docx", ".txt", ".md", ".markdown", ""}:
                original_owner_id = record_id if original_info is None else f"{record_id}_{uuid.uuid4().hex}"
                input_original_info = self._store_original(original_owner_id, filename, raw)
                if input_original_info:
                    stored_original_paths.add(input_original_info["original_path"])
            import_result = self.import_file(import_filename, import_raw, case_id=case_id, visibility=visibility, metadata={
                "title": metadata["title"], "category": "裁判", "source": metadata.get("source"),
                "url": metadata.get("url"), "published_at": metadata.get("judgment_date")})
            document_id = import_result.get("document_id")
            original_info = input_original_info or {key: import_result.get(key) for key in ("original_filename", "original_path", "original_size", "original_sha256")}
        if raw and original_info is None:
            original_info = self._store_original(record_id, filename, raw)
            if original_info:
                stored_original_paths.add(original_info["original_path"])
        timestamp = now()
        try:
            with self.db:
                if natural:
                    # A metadata-only link or a summary update must not discard a
                    # previously imported full-text document.  Retain the most
                    # complete body available for this natural case identity.
                    current = self.db.execute("SELECT document_id,body_status FROM case_records WHERE id=?", (record_id,)).fetchone()
                    if current and current[0] and metadata["body_status"] == "pending":
                        document_id = current[0]
                        metadata["body_status"] = current[1] or "full"
                    elif current and current[1] == "full" and metadata["body_status"] == "summary":
                        document_id = current[0]
                        metadata["body_status"] = "full"
                    self.db.execute("""UPDATE case_records SET document_id=?,title=?,case_number=?,court=?,judgment_date=?,source=?,url=?,body_status=?,identity_hash=?,original_filename=?,original_path=?,original_size=?,original_sha256=?,updated_at=? WHERE id=?""",
                                    (document_id, metadata["title"], metadata.get("case_number"), metadata.get("court"), metadata.get("judgment_date"), metadata.get("source"), metadata.get("url"), metadata["body_status"], identity_hash,
                                     (original_info or {}).get("original_filename"), (original_info or {}).get("original_path"), (original_info or {}).get("original_size", 0), (original_info or {}).get("original_sha256"), timestamp, record_id))
                else:
                    self.db.execute("""INSERT INTO case_records(id,document_id,case_id,title,case_number,court,judgment_date,source,url,body_status,identity_hash,original_filename,original_path,original_size,original_sha256,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (record_id, document_id, case_id, metadata["title"], metadata.get("case_number"), metadata.get("court"), metadata.get("judgment_date"), metadata.get("source"), metadata.get("url"), metadata["body_status"], identity_hash,
                        (original_info or {}).get("original_filename"), (original_info or {}).get("original_path"), (original_info or {}).get("original_size", 0), (original_info or {}).get("original_sha256"), timestamp, timestamp))
        except Exception:
            for relative_path in stored_original_paths:
                self.resolve_original_path(relative_path).unlink(missing_ok=True)
            raise
        status = "pending" if metadata["body_status"] == "pending" else (import_result or {}).get("status", "imported")
        return {"status": status, "case_record_id": record_id, "document_id": document_id, "title": metadata["title"],
                "case_number": metadata.get("case_number"), "court": metadata.get("court"), "judgment_date": metadata.get("judgment_date"),
                "source": metadata.get("source"), "url": metadata.get("url"), "body_status": metadata["body_status"], "filename": filename,
                **(original_info or {"original_filename": None, "original_path": None, "original_size": 0, "original_sha256": None})}

    @_synchronised
    def list_case_records(self, case_id: str | None = None) -> list[dict[str, Any]]:
        if case_id:
            rows = self.db.execute("""SELECT r.* FROM case_records r LEFT JOIN documents d ON d.id=r.document_id
                WHERE d.deleted_at IS NULL AND
                  ((d.id IS NULL AND (r.case_id IS NULL OR r.case_id=?))
                   OR d.visibility='public'
                   OR (d.visibility='private' AND (r.case_id=? OR d.case_id=?)))
                ORDER BY r.updated_at DESC""", (case_id, case_id, case_id)).fetchall()
        else:
            rows = self.db.execute("""SELECT r.* FROM case_records r LEFT JOIN documents d ON d.id=r.document_id
                WHERE d.deleted_at IS NULL AND ((d.id IS NULL AND r.case_id IS NULL) OR d.visibility='public')
                ORDER BY r.updated_at DESC""").fetchall()
        return [dict(row) for row in rows]

