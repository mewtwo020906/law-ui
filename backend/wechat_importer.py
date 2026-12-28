"""Safe source-project importer for WeChat mini programs.

The importer deliberately handles source text and configuration only.  It never
executes JavaScript, evaluates WXML, or treats a compiled ``.wxapkg`` file as
source code.  The returned plan is consumed by the HTTP API, which stores each
selected source file as a searchable workbench document.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import PurePosixPath
import re
import zipfile
from typing import Any, Iterable


MAX_FILES = 300
MAX_TOTAL_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_TOTAL_TEXT_BYTES = 12 * 1024 * 1024
MAX_TEXT_FILE_BYTES = 1 * 1024 * 1024

TEXT_SUFFIXES = {
    ".wxml", ".wxss", ".wxs", ".js", ".ts", ".json", ".css", ".less",
    ".scss", ".md", ".markdown", ".txt",
}
IGNORED_PARTS = {"node_modules", "miniprogram_npm", ".git", ".idea", "dist", "build"}
SPECIAL_COMPILED_SUFFIXES = {".wxapkg"}


def _safe_path(value: Any) -> str:
    """Normalize a relative upload path and reject traversal or absolute paths."""

    raw = str(value or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:/", raw):
        raise ValueError("小程序文件路径必须是相对路径")
    parts: list[str] = []
    for part in raw.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            raise ValueError("小程序文件路径不能包含 ..")
        parts.append(part)
    if not parts:
        raise ValueError("小程序文件名不能为空")
    normalized = "/".join(parts)
    if any(part.lower() in IGNORED_PARTS for part in parts):
        raise ValueError("依赖目录或构建目录不参与导入")
    return normalized


def _decode_upload(item: dict[str, Any]) -> tuple[str, bytes]:
    filename = _safe_path(item.get("filename") or item.get("name"))
    if item.get("content_base64") is not None:
        try:
            raw = base64.b64decode(item["content_base64"], validate=True)
        except Exception as exc:  # pragma: no cover - message is user-facing
            raise ValueError(f"{filename} 的 content_base64 无效") from exc
    else:
        content = item.get("content", "")
        if not isinstance(content, str):
            raise ValueError(f"{filename} 必须提供文本或 content_base64")
        raw = content.encode("utf-8")
    if len(raw) > MAX_TOTAL_UPLOAD_BYTES:
        raise ValueError("单个小程序文件超过 25 MB 限制")
    return filename, raw


def _is_text_path(filename: str) -> bool:
    return PurePosixPath(filename).suffix.lower() in TEXT_SUFFIXES


def _read_zip(raw: bytes) -> tuple[list[tuple[str, bytes]], list[dict[str, str]]]:
    if len(raw) > MAX_TOTAL_UPLOAD_BYTES:
        raise ValueError("小程序 ZIP 超过 25 MB 限制")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("无法读取小程序 ZIP，请提供未损坏的源码压缩包") from exc
    entries: list[tuple[str, bytes]] = []
    skipped: list[dict[str, str]] = []
    try:
        for info in archive.infolist():
            if len(entries) >= MAX_FILES:
                skipped.append({"filename": info.filename, "reason": "超过 300 个文件限制"})
                continue
            if info.is_dir():
                continue
            # A symlink can point outside an extraction directory.  We do not
            # extract anything, but rejecting it keeps the source manifest clear.
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                skipped.append({"filename": info.filename, "reason": "符号链接不参与导入"})
                continue
            try:
                filename = _safe_path(info.filename)
            except ValueError as exc:
                skipped.append({"filename": info.filename, "reason": str(exc)})
                continue
            suffix = PurePosixPath(filename).suffix.lower()
            if suffix in SPECIAL_COMPILED_SUFFIXES:
                skipped.append({"filename": filename, "reason": "编译包暂不解析，请提供开发者工具导出的源码项目"})
                continue
            if not _is_text_path(filename):
                skipped.append({"filename": filename, "reason": "图片、字体和其他二进制资源不参与文本导入"})
                continue
            if info.file_size > MAX_TEXT_FILE_BYTES:
                skipped.append({"filename": filename, "reason": "单个文本文件超过 1 MB 限制"})
                continue
            entries.append((filename, archive.read(info)))
    finally:
        archive.close()
    return entries, skipped


def _decode_json(raw: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _project_metadata(entries: Iterable[tuple[str, bytes]]) -> dict[str, Any]:
    configs = {name.lower(): raw for name, raw in entries if PurePosixPath(name).name.lower() in {"project.config.json", "app.json"}}
    project_config = next((raw for name, raw in configs.items() if name.endswith("project.config.json")), None)
    app_config = next((raw for name, raw in configs.items() if name.endswith("app.json")), None)
    project = _decode_json(project_config or b"") or {}
    app = _decode_json(app_config or b"") or {}
    project_name = str(project.get("projectname") or project.get("projectName") or project.get("name") or "微信小程序项目").strip()
    appid = str(project.get("appid") or project.get("appId") or "").strip()
    pages = [str(page).strip() for page in app.get("pages", []) if isinstance(page, str) and page.strip()]
    subpackages: list[str] = []
    for package in app.get("subpackages", app.get("subPackages", [])) or []:
        if not isinstance(package, dict):
            continue
        root = str(package.get("root") or "").strip().strip("/")
        for page in package.get("pages", []) or []:
            if isinstance(page, str) and page.strip():
                subpackages.append(f"{root}/{page}" if root else page)
    return {
        "name": project_name[:200],
        "appid": appid[:120],
        "pages": pages[:200],
        "subpackages": subpackages[:200],
        "has_project_config": bool(project_config),
        "has_app_config": bool(app_config),
    }


def _overview(project: dict[str, Any], entries: list[tuple[str, bytes]], skipped: list[dict[str, str]]) -> str:
    lines = [
        f"项目名称：{project['name']}",
        f"AppID：{project['appid'] or '未提供'}",
        f"可检索源码文件：{len(entries)} 个",
        f"跳过文件：{len(skipped)} 个",
        "导入边界：仅保存源码文本和 JSON 配置，不执行小程序代码，不解析编译后的 wxapkg。",
    ]
    if project["pages"]:
        lines.append("页面：" + "、".join(project["pages"]))
    if project["subpackages"]:
        lines.append("分包页面：" + "、".join(project["subpackages"]))
    if skipped:
        lines.append("跳过原因：")
        lines.extend(f"- {item['filename']}：{item['reason']}" for item in skipped[:40])
    lines.append("文件清单：")
    lines.extend(f"- {name}" for name, _ in entries)
    return "\n".join(lines)


def build_import_plan(uploads: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a storage-ready plan from ZIP or individual source uploads."""

    if not isinstance(uploads, list) or not uploads:
        raise ValueError("files_required")
    if len(uploads) > MAX_FILES:
        raise ValueError("小程序文件数量超过 300 个限制")
    entries: list[tuple[str, bytes]] = []
    skipped: list[dict[str, str]] = []
    total_upload = 0
    for item in uploads:
        if not isinstance(item, dict):
            skipped.append({"filename": "", "reason": "文件项格式无效"})
            continue
        filename, raw = _decode_upload(item)
        total_upload += len(raw)
        if total_upload > MAX_TOTAL_UPLOAD_BYTES:
            raise ValueError("小程序上传总大小超过 25 MB 限制")
        suffix = PurePosixPath(filename).suffix.lower()
        if suffix == ".zip":
            zip_entries, zip_skipped = _read_zip(raw)
            entries.extend(zip_entries)
            skipped.extend(zip_skipped)
            continue
        if suffix == ".wxapkg":
            skipped.append({"filename": filename, "reason": "编译包暂不解析，请提供开发者工具导出的源码项目"})
            continue
        if not _is_text_path(filename):
            skipped.append({"filename": filename, "reason": "图片、字体和其他二进制资源不参与文本导入"})
            continue
        if len(raw) > MAX_TEXT_FILE_BYTES:
            skipped.append({"filename": filename, "reason": "单个文本文件超过 1 MB 限制"})
            continue
        entries.append((filename, raw))
    if len(entries) > MAX_FILES:
        skipped.extend({"filename": name, "reason": "超过 300 个文本文件限制"} for name, _ in entries[MAX_FILES:])
        entries = entries[:MAX_FILES]
    total_text = sum(len(raw) for _, raw in entries)
    if total_text > MAX_TOTAL_TEXT_BYTES:
        raise ValueError("小程序源码文本总量超过 12 MB 限制")
    project = _project_metadata(entries)
    documents: list[dict[str, Any]] = [{
        "filename": f"wechat-miniprogram-{project['name']}.md",
        "content": _overview(project, entries, skipped),
        "metadata": {"title": f"微信小程序项目概览 · {project['name']}", "category": "微信小程序源码", "source": "微信小程序导入"},
    }]
    for filename, raw in entries:
        text = raw.decode("utf-8-sig", errors="replace").strip()
        if not text:
            skipped.append({"filename": filename, "reason": "空文本文件不参与导入"})
            continue
        documents.append({
            "filename": filename,
            "content": f"文件路径：{filename}\n\n{text}",
            "metadata": {"title": f"微信小程序 · {filename}", "category": "微信小程序源码", "source": "微信小程序导入"},
        })
    return {
        "project": project,
        "documents": documents,
        "skipped": skipped,
        "summary": {
            "source_files": len(entries),
            "documents": len(documents),
            "pages": len(project["pages"]) + len(project["subpackages"]),
            "skipped_files": len(skipped),
            "text_bytes": total_text,
        },
    }

