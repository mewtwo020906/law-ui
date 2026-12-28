"""Local JSON API for the legal research workbench."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
import platform as host_platform
from pathlib import Path
import sys
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit

try:
    from .exporter import ExportError, export_docx
    from .model_provider import ModelProvider, ProviderNotConfigured
    from .storage import Storage
    from .research_flow import execute as execute_research_flow, new_steps as research_steps
    from .scholar_mode import ScholarMode
    from .official_sources import OfficialSourceAdapter
    from .answer_guard import build_answer_metadata
    from .law_code_manifest import build_law_code_manifest
    from .legal_skills import LegalSkillCatalog
    from .web_search import WebSearchError, search_web, stable_result_id
    from .wechat_importer import build_import_plan
except ImportError:
    from exporter import ExportError, export_docx
    from model_provider import ModelProvider, ProviderNotConfigured
    from storage import Storage
    from research_flow import execute as execute_research_flow, new_steps as research_steps
    from scholar_mode import ScholarMode
    from official_sources import OfficialSourceAdapter
    from answer_guard import build_answer_metadata
    from law_code_manifest import build_law_code_manifest
    from legal_skills import LegalSkillCatalog
    from web_search import WebSearchError, search_web, stable_result_id
    from wechat_importer import build_import_plan

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.4.0"


class LocalServer(ThreadingHTTPServer):
    # Keep a second launcher from silently binding the same endpoint on Windows.
    # The launcher performs an explicit preflight check before starting us.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True, *, db_path=None):
        super().__init__(server_address, RequestHandlerClass, bind_and_activate)
        self.storage = Storage(db_path)
        self.providers: dict[str, ModelProvider] = {}
        self.active_provider_id: str | None = None
        self.provider = ModelProvider()
        for config in self.storage.list_provider_configs():
            provider = ModelProvider(base_url=config["base_url"], model=config["model"], name=config["name"], protocol=config["protocol"])
            self.providers[config["id"]] = provider
            if config.get("active"):
                self.active_provider_id = config["id"]
                self.provider = provider
        self.scholars = ScholarMode(self.storage)
        self.official_sources = OfficialSourceAdapter(self.storage)
        self.legal_skills = LegalSkillCatalog()

    def server_close(self) -> None:
        try:
            self.storage.close()
        finally:
            super().server_close()


def _research_answer(question: str, result: dict) -> str:
    if result.get("status") != "matched":
        return "未找到可靠本地命中。请补充资料、调整问题或确认外部法源权限后再查。"
    lines = ["研究草稿（本机资料检索）", "", f"问题：{question}", "", "初步材料对照："]
    for index, hit in enumerate(result.get("hits", [])[:8], 1):
        lines.append(f"{index}. {hit['title']}（{hit['location']}）")
        lines.append(f"   {hit['text']}")
    lines.extend(["", "以上内容仅基于工作台已保存的原文段落。法律结论、版本和事实应由使用者逐段复核。"])
    return "\n".join(lines)


def _external_material_manifest(citations: list[dict], *, case_id: str | None = None,
                                limit: int = 12) -> list[dict]:
    """Return the exact local passages that may be sent to an external model.

    The manifest deliberately contains source identity and a short excerpt so
    the user can review the scope before confirming external transmission.
    It is built from the already case-scoped search result and never performs a
    second unscoped query.
    """
    manifest = []
    for index, citation in enumerate(citations[:limit], 1):
        manifest.append({
            "index": index,
            "title": citation.get("title", "未命名资料"),
            "location": citation.get("location", "位置待补"),
            "source": citation.get("source") or citation.get("url") or "本地资料",
            "url": citation.get("url") or "",
            "excerpt": citation.get("text", ""),
            "document_id": citation.get("document_id", ""),
            "passage_id": citation.get("passage_id", ""),
            "visibility": citation.get("visibility", "public"),
            "case_id": citation.get("case_id"),
            "verification": citation.get("verification") or "待核实：请回读保存的原文版本",
            "source_type": "web_search" if citation.get("web_search") else "local_material",
        })
    return manifest


def _web_citations(results: list[dict]) -> list[dict]:
    citations = []
    for index, result in enumerate(results[:8], 1):
        passage_id = stable_result_id(result)
        citations.append({
            "title": result["title"], "text": result["snippet"],
            "location": f"网页结果 {index}", "source": "DuckDuckGo",
            "url": result["url"], "document_id": "", "version_id": "",
            "passage_id": passage_id, "visibility": "external",
            "verification": "网页摘要待核实：请打开来源页面回读原文",
            "web_search": True,
        })
    return citations


def _apply_material_scope(result: dict, data: dict) -> dict:
    """Filter a case-scoped search result to the user-selected passages."""
    if "material_ids" not in data and "selected_material_ids" not in data:
        return result
    selected = data.get("material_ids", data.get("selected_material_ids"))
    if not isinstance(selected, list):
        raise ValueError("material_ids 必须是数组")
    selected_ids = [str(value).strip() for value in selected if str(value).strip()]
    available = {str(hit.get("passage_id")): hit for hit in result.get("hits", [])}
    unknown = [value for value in selected_ids if value not in available]
    if unknown:
        raise ValueError("所选材料已变化，请重新生成资料范围")
    scoped = dict(result)
    scoped["hits"] = [available[value] for value in selected_ids]
    scoped["status"] = "matched" if scoped["hits"] else "no_hit"
    return scoped


def _run_research(app: LocalServer, data: dict) -> tuple[dict, dict]:
    """Run the shared research path used by the built-in frontend and API."""
    question = data.get("question")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question_required")
    external_allowed = bool(data.get("external_allowed", False))
    external_confirmed = bool(data.get("external_confirmed", False))
    if external_allowed and not external_confirmed:
        raise ValueError("开启外发前必须确认接收方、用途和材料范围")
    web_search_requested = bool(data.get("web_search", False))
    if web_search_requested and not external_allowed:
        raise ValueError("网页检索必须先开启外部模型")
    case_id = data.get("case_id")
    requested_steps = data.get("steps") if "steps" in data else None
    selected_steps = research_steps(question.strip(), requested_steps)
    selected_skills = app.legal_skills.selected(data.get("skill_ids"))
    selected_skill_meta = [{"id": item["id"], "name": item["name"]} for item in selected_skills]
    result = _apply_material_scope(app.storage.search(question, case_id=case_id, limit=10), data)
    citations = [{
        "title": h["title"], "text": h["text"], "location": h["location"],
        "source": h.get("source"), "url": h.get("url"), "document_id": h["document_id"],
        "version_id": h["version_id"], "passage_id": h["passage_id"],
        "case_record_id": h.get("case_record_id"), "case_number": h.get("case_number"),
        "court": h.get("court"), "judgment_date": h.get("judgment_date"),
        "body_status": h.get("body_status"), "visibility": h.get("visibility"),
        "case_id": h.get("case_id"),
        "verification": h.get("verification") or "待核实：请回读保存的原文版本",
    } for h in result.get("hits", [])]
    if external_allowed and (result.get("status") != "matched" or not citations) and not web_search_requested:
        raise ValueError("没有可靠的本地命中材料，已阻止外发。请补充资料或关闭外部模型")
    external_materials = _external_material_manifest(citations, case_id=case_id) if external_allowed else []
    web_search_meta = {
        "requested": web_search_requested, "provider": "DuckDuckGo",
        "status": "not_requested", "result_count": 0,
    }
    web_citations: list[dict] = []
    if external_allowed and web_search_requested:
        started = time.perf_counter()
        try:
            web_results = search_web(data.get("web_search_query") or question)
            web_citations = _web_citations(web_results)
            external_materials = _external_material_manifest(citations + web_citations, case_id=case_id)
            web_search_meta.update({"status": "success" if web_results else "empty", "result_count": len(web_results)})
            app.storage.record_audit_event(
                event_type="external_web_search", provider="DuckDuckGo", model="html-search",
                status="success" if web_results else "empty", duration_ms=int((time.perf_counter() - started) * 1000),
                material_count=len(web_results),
            )
        except WebSearchError as error:
            web_search_meta.update({"status": "failed", "error": str(error)})
            app.storage.record_audit_event(
                event_type="external_web_search", provider="DuckDuckGo", model="html-search",
                status="failed", duration_ms=int((time.perf_counter() - started) * 1000),
                material_count=0, error=str(error),
            )
            raise
    if external_allowed and not external_materials:
        raise ValueError("没有可靠的本地或网页命中材料，已阻止外发")
    preview_ids = data.get("external_material_ids")
    if external_allowed and isinstance(preview_ids, list):
        actual_ids = [item.get("passage_id") for item in external_materials]
        if [str(value) for value in preview_ids] != [str(value) for value in actual_ids]:
            raise ValueError("预览后的外发材料已变化，请重新生成清单")
    task = app.storage.create_task(
        question.strip(), case_id=case_id, external_allowed=external_allowed,
        external_confirmed=external_confirmed, steps=selected_steps,
        external_materials=external_materials,
    )
    cards = app.storage.match_cards(question) if hasattr(app.storage, "match_cards") else []
    law_source = None
    if data.get("law_name") and data.get("law_date"):
        law_source = app.official_sources.query(data["law_name"], data["law_date"], data.get("law_article"))
    steps, answer, flow_status = execute_research_flow(
        question.strip(), result, case_id=case_id, cards=cards, law_source=law_source,
        selected_steps=requested_steps,
    )
    local_answer = answer
    answer_meta = build_answer_metadata(
        question=question.strip(), answer=local_answer, citations=citations,
        external_materials=external_materials, local_answer=local_answer,
    )
    answer_meta["legal_skills"] = selected_skill_meta
    answer_meta["web_search"] = web_search_meta
    if external_allowed and external_confirmed:
        context = "\n\n".join(
            f"[{index}] {item.get('title', '未命名材料')}（{item.get('location', '位置待补')}）\n{item.get('excerpt', '')}"
            for index, item in enumerate(external_materials, 1)
        )
        call_started = time.perf_counter()
        provider_status = app.provider.status()
        try:
            system_content = (
                "Use only supplied materials. Cite key facts with [1] or [passage_id:xxx]. "
                "Mark unsupported amounts, dates, case numbers, law versions, and entities as "
                "pending instead of inventing them. The selected legal skills are methodology "
                "only. They are not legal authority or factual evidence. Follow their boundaries, "
                "keep [待检索]/[待查] markers when a source is missing, and state that the result "
                "requires professional legal review.\n"
            )
            if selected_skills:
                system_content += "\nSelected read-only legal skills:\n" + app.legal_skills.prompt_context(selected_skills)
            answer = app.provider.chat(
                [{"role": "system", "content": system_content},
                 {"role": "user", "content": f"Question: {question}\nMaterials:\n{context}"}],
                max_tokens=1600,
            )
            answer_meta = build_answer_metadata(
                question=question.strip(), answer=answer, citations=citations,
                external_materials=external_materials, local_answer=local_answer,
                model_call_status="success",
            )
            answer_meta["legal_skills"] = selected_skill_meta
            answer_meta["web_search"] = web_search_meta
            if answer_meta.get("guard_status") == "blocked":
                missing = answer_meta.get("missing_data") or ["external facts require verification"]
                answer = "Unable to verify key facts. Please supplement or verify: " + "; ".join(str(item) for item in missing)
                flow_status = "blocked"
                for step in steps:
                    if step["id"] == "S07":
                        step["status"] = "blocked"
                        step["reason"] = "External answer contains unsupported key facts"
        except ProviderNotConfigured as error:
            app.storage.record_audit_event(
                event_type="external_model_call", task_id=task["id"], case_id=case_id,
                provider=provider_status.get("provider"), model=provider_status.get("model"),
                status="failed", duration_ms=int((time.perf_counter() - call_started) * 1000),
                material_count=len(external_materials), error=str(error),
            )
            for step in steps:
                if step["id"] == "S07":
                    step["status"] = "blocked"
                    step["reason"] = "外部模型服务不可用"
            failure_meta = build_answer_metadata(
                question=question.strip(), answer=local_answer, citations=citations,
                external_materials=external_materials, local_answer=local_answer,
                model_call_status="failed",
            )
            failure_meta["legal_skills"] = selected_skill_meta
            failure_meta["web_search"] = web_search_meta
            app.storage.finish_task(
                task["id"], answer="", citations=citations, status="blocked", error=str(error),
                steps=steps, external_materials=external_materials, answer_meta=failure_meta,
            )
            raise
        app.storage.record_audit_event(
            event_type="external_model_call", task_id=task["id"], case_id=case_id,
            provider=provider_status.get("provider"), model=provider_status.get("model"),
            status="success", duration_ms=int((time.perf_counter() - call_started) * 1000),
            material_count=len(external_materials),
        )
    finished = app.storage.finish_task(
        task["id"], answer=answer, citations=citations, status=flow_status,
        steps=steps, external_materials=external_materials, answer_meta=answer_meta,
    )
    return finished, result


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "CrossPlatformWorkbench/0.4"

    def log_message(self, *_args) -> None:
        return

    @property
    def app(self) -> LocalServer:
        return self.server  # type: ignore[return-value]

    def _headers(self, length: int, content_type: str = "application/json") -> None:
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

    def _json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._headers(len(raw))
        self.end_headers()
        self.wfile.write(raw)

    def _sse(self, events: list[dict]) -> None:
        raw = b"".join(
            ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode("utf-8")
            for event in events
        ) + b"data: [DONE]\n\n"
        self.send_response(200)
        self._headers(len(raw), "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def _json_download(self, payload: dict, filename: str) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(200)
        self._headers(len(raw))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(raw)

    def _binary(self, status: int, raw: bytes, content_type: str, filename: str,
                extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self._headers(len(raw), content_type)
        ascii_filename = filename.encode("ascii", errors="ignore").decode("ascii").replace('"', "_").replace("\r", "_").replace("\n", "_").strip()
        if not ascii_filename or ascii_filename.startswith(".") or ascii_filename in {".", ".."}:
            ascii_filename = f"download{Path(filename).suffix}"
        self.send_header("Content-Disposition", f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{quote(filename, safe='')}")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def _export_task(self, task: dict) -> tuple[dict, Path]:
        record = self.app.storage.create_export_record(task["id"], task.get("case_id"))
        path = self.app.storage.resolve_export_path(record["relative_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = export_docx(task, path)
            completed = self.app.storage.finish_export_record(
                record["id"], status="completed", file_size=path.stat().st_size if path.is_file() else 0,
                citations_count=int(result.get("citations_count", 0)),
                warnings=result.get("warnings", []),
            )
            return completed or record, path
        except (OSError, ValueError, TypeError, ExportError) as error:
            self.app.storage.finish_export_record(record["id"], status="failed", error=str(error))
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _send_original(self, record: dict | None) -> None:
        if not record:
            self._json(404, {"ok": False, "error": "original_not_found"})
            return
        if not record.get("original_path"):
            self._json(404, {"ok": False, "error": "original_not_available"})
            return
        path = self.app.storage.resolve_original_path(record["original_path"])
        if not path.is_file():
            self._json(404, {"ok": False, "error": "original_file_not_found"})
            return
        raw = path.read_bytes()
        expected_size = int(record.get("original_size") or 0)
        expected_sha256 = record.get("original_sha256")
        if (expected_size and len(raw) != expected_size) or (
                expected_sha256 and hashlib.sha256(raw).hexdigest() != expected_sha256):
            self._json(409, {"ok": False, "error": "original_integrity_failed"})
            return
        filename = record.get("filename") or record.get("original_filename") or path.name
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self._binary(200, raw, content_type, filename)

    # Browser file uploads use base64 inside JSON.  The frontend batches normal
    # imports, while this ceiling still permits a single larger PDF or DOCX on
    # a local machine without making the server accept unbounded bodies.
    def _body(self, limit: int = 120_000_000) -> dict:
        size = int(self.headers.get("Content-Length", "0"))
        if size < 0 or size > limit:
            raise ValueError("request_too_large")
        raw = self.rfile.read(size)
        data = json.loads(raw.decode("utf-8")) if raw else {}
        if not isinstance(data, dict):
            raise ValueError("json_object_required")
        return data

    def _error(self, error: Exception, status: int = 400) -> None:
        self._json(status, {"ok": False, "error": str(error)})

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._headers(0)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        route = parsed.path
        params = parse_qs(parsed.query)
        try:
            if route == "/api/health":
                self._json(200, {"ok": True, "service": "backend", "version": VERSION,
                                 "python": host_platform.python_version(), "platform": sys.platform,
                                 "provider": {**self.app.provider.status(), "provider_id": self.app.active_provider_id},
                                 "database": str(self.app.storage.path)})
                return
            if route == "/api/providers":
                providers = []
                for config in self.app.storage.list_provider_configs():
                    provider = self.app.providers.get(config["id"])
                    status = provider.status() if provider else {"configured": False, "error": None}
                    providers.append({**config, "active": config["id"] == self.app.active_provider_id,
                                      "configured": status.get("configured", False),
                                      "connected": status.get("connected")})
                self._json(200, {"ok": True, "providers": providers,
                                 "active_provider_id": self.app.active_provider_id})
                return
            if route == "/api/legal-skills":
                self._json(200, {"ok": True, "source": self.app.legal_skills.source_url,
                                 "root": str(self.app.legal_skills.root),
                                 "skills": self.app.legal_skills.list_skills()})
                return
            if route.startswith("/api/legal-skills/"):
                skill_id = unquote(route.removeprefix("/api/legal-skills/")).strip("/")
                self._json(200, {"ok": True, "source": self.app.legal_skills.source_url,
                                 "skill": self.app.legal_skills.get_skill(skill_id)})
                return
            if route == "/api/audit":
                self._json(200, {"ok": True, "events": self.app.storage.list_audit_events(
                    params.get("case_id", [None])[0], int(params.get("limit", [100])[0]))})
                return
            if route == "/api/info":
                self._json(200, {"ok": True, "service": "backend", "project": "cross-platform-workbench",
                                 "law_read_only": True, "project_root": str(PROJECT_ROOT),
                                 "law_code": build_law_code_manifest(),
                                 "provider": {**self.app.provider.status(), "provider_id": self.app.active_provider_id},
                                 "api_version": VERSION,
                                 "features": ["import", "wechat_miniprogram_import", "search", "case_isolation", "research_tasks", "research_flow_s00_s09", "writing_cards", "backup_restore", "official_historical_sources", "case_import", "scholar_mode", "docx_export", "export_records", "original_file_storage", "external_material_manifest", "soft_delete", "backup_integrity", "law_code_manifest", "legal_skills", "web_search"]})
                return
            if route == "/api/law-code/manifest":
                self._json(200, {"ok": True, "manifest": build_law_code_manifest()})
                return
            if route == "/api/cases":
                self._json(200, {"ok": True, "cases": self.app.storage.list_cases()})
                return
            if route == "/api/scholars":
                self._json(200, {"ok": True, "scholars": self.app.scholars.list_scholars()})
                return
            if route == "/api/scholars/books":
                self._json(200, {"ok": True, "books": self.app.scholars.list_books(params.get("scholar", [None])[0])})
                return
            if route == "/api/documents":
                self._json(200, {"ok": True, "documents": self.app.storage.list_documents(params.get("case_id", [None])[0])})
                return
            if route == "/api/law-sources/status":
                self._json(200, {"ok": True, "official_source": self.app.official_sources.status()})
                return
            if route == "/api/law-sources":
                law_name = params.get("law_name", params.get("law", [""]))[0]
                on_date = params.get("on_date", params.get("date", [""]))[0]
                article = params.get("article", [None])[0]
                self._json(200, {"ok": True, "source": self.app.official_sources.query(law_name, on_date, article)})
                return
            if route == "/api/case-records":
                self._json(200, {"ok": True, "records": self.app.storage.list_case_records(params.get("case_id", [None])[0])})
                return
            if route.startswith("/api/case-records/") and route.endswith("/original"):
                record_id = route.removeprefix("/api/case-records/")[:-len("/original")].rstrip("/")
                self._send_original(self.app.storage.get_case_record_original(record_id, params.get("case_id", [None])[0]))
                return
            if route.startswith("/api/documents/") and route.endswith("/original"):
                parts = route.split("/")
                if len(parts) != 7 or parts[4] != "versions":
                    self._json(404, {"ok": False, "error": "original_not_found"})
                    return
                self._send_original(self.app.storage.get_document_original(
                    parts[3], parts[5], params.get("case_id", [None])[0]))
                return
            if route == "/api/search":
                query = params.get("q", params.get("query", [""]))[0]
                result = self.app.storage.search(query, case_id=params.get("case_id", [None])[0], limit=int(params.get("limit", [10])[0]))
                self._json(200, {"ok": True, **result})
                return
            if route == "/api/tasks":
                self._json(200, {"ok": True, "tasks": self.app.storage.list_tasks(
                    params.get("q", [None])[0], params.get("case_id", [None])[0],
                    params.get("created_from", [None])[0], params.get("created_to", [None])[0],
                )})
                return
            if route == "/api/cards":
                self._json(200, {"ok": True, "cards": self.app.storage.list_cards()})
                return
            if route.startswith("/api/cards/"):
                card = self.app.storage.get_card(route.removeprefix("/api/cards/"))
                self._json(200 if card else 404, {"ok": bool(card), "card": card} if card else {"ok": False, "error": "card_not_found"})
                return
            if route == "/api/backup":
                include_private = params.get("include_private", ["0"])[0].lower() in {"1", "true", "yes"}
                case_ids = [value for value in params.get("case_id", []) if value]
                if params.get("format", ["json"])[0].lower() in {"zip", "package"}:
                    self._binary(200, self.app.storage.create_backup_package(include_private=include_private, case_ids=case_ids),
                                 "application/zip", "law-workbench-backup.zip")
                    return
                self._json_download(self.app.storage.export_backup(include_private=include_private, case_ids=case_ids), "law-workbench-backup.json")
                return
            if route == "/api/exports":
                self._json(200, {"ok": True, "exports": self.app.storage.list_export_records(
                    params.get("case_id", [None])[0], params.get("task_id", [None])[0],
                    int(params.get("limit", [100])[0]),
                )})
                return
            if route.startswith("/api/exports/"):
                export_id = route.removeprefix("/api/exports/")
                download = export_id.endswith("/download")
                if download:
                    export_id = export_id[:-len("/download")].rstrip("/")
                record = self.app.storage.get_export_record(export_id, params.get("case_id", [None])[0])
                if not record:
                    self._json(404, {"ok": False, "error": "export_record_not_found"})
                    return
                if not download:
                    self._json(200, {"ok": True, "export": record})
                    return
                if record["status"] != "completed":
                    self._json(409, {"ok": False, "error": "export_not_completed"})
                    return
                path = self.app.storage.resolve_export_path(record["relative_path"])
                if not path.is_file():
                    self._json(404, {"ok": False, "error": "export_file_not_found"})
                    return
                self._binary(
                    200, path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    record["filename"], {"X-Export-Record-Id": record["id"]},
                )
                return
            if route.startswith("/api/tasks/"):
                task_id = route.removeprefix("/api/tasks/")
                selected_case = params.get("case_id", [None])[0]
                if task_id.endswith("/export"):
                    task_id = task_id[:-7].rstrip("/")
                    task = self.app.storage.get_task(task_id, selected_case)
                    if not task:
                        self._json(404, {"ok": False, "error": "task_not_found"})
                        return
                    try:
                        record, path = self._export_task(task)
                    except (OSError, ValueError, TypeError, ExportError) as error:
                        self._json(500, {"ok": False, "error": str(error)})
                        return
                    self._binary(
                        200, path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        record["filename"], {"X-Export-Record-Id": record["id"]},
                    )
                    return
                task = self.app.storage.get_task(task_id, selected_case)
                self._json(200 if task else 404, {"ok": True, "task": task} if task else {"ok": False, "error": "task_not_found"})
                return
            self._json(404, {"ok": False, "error": "not_found"})
        except (ValueError, TypeError) as error:
            self._error(error)

    def do_POST(self) -> None:
        route = urlsplit(self.path).path
        try:
            data = self._body()
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
            self._error(error)
            return
        try:
            if route == "/api/echo":
                self._json(200, {"ok": True, "data": data})
                return
            if route == "/api/chat":
                messages = data.get("messages")
                if not isinstance(messages, list) or not messages or len(messages) > 50:
                    raise ValueError("messages_invalid")
                normalized = []
                for message in messages:
                    if not isinstance(message, dict):
                        raise ValueError("message_invalid")
                    role, content = message.get("role"), message.get("content")
                    if role not in {"system", "user", "assistant"} or not isinstance(content, str) or not content.strip():
                        raise ValueError("message_invalid")
                    normalized.append({"role": role, "content": content[:100_000]})
                answer = self.app.provider.chat(normalized, max_tokens=data.get("max_tokens", 1200))
                self._json(200, {"ok": True, "answer": answer, "provider": self.app.provider.status()})
                return
            if route == "/api/cases":
                self._json(201, {"ok": True, "case": self.app.storage.create_case(
                    data.get("name", ""), data.get("id"),
                )})
                return
            if route == "/api/scholars/import":
                result = self.app.scholars.import_book(**data)
                self._json(200, {"ok": True, "book": result})
                return
            if route == "/api/scholars/search":
                result = self.app.scholars.search(scholar=data.get("scholar", ""), query=data.get("query", ""), book_ids=data.get("book_ids"), content_kind=data.get("content_kind"), limit=data.get("limit", 10))
                self._json(200, {"ok": True, **result})
                return
            if route == "/api/import":
                files = data.get("files")
                if not isinstance(files, list) or not files:
                    raise ValueError("files_required")
                case_id, visibility = data.get("case_id"), data.get("visibility", "public")
                items = []
                for item in files:
                    if not isinstance(item, dict):
                        items.append({"status": "failed", "reason": "file_item_invalid"})
                        continue
                    try:
                        items.append(self.app.storage.import_payload(item, case_id=case_id, visibility=visibility))
                    except (ValueError, OSError) as error:
                        items.append({"status": "failed", "filename": item.get("filename") or item.get("name"), "reason": str(error)})
                counts = {key: sum(1 for item in items if item.get("status") == key) for key in ("imported", "versioned", "duplicate", "failed")}
                self._json(200, {"ok": True, "counts": counts, "items": items})
                return
            if route == "/api/wechat-miniprogram/import":
                files = data.get("files")
                case_id, visibility = data.get("case_id"), data.get("visibility", "public")
                plan = build_import_plan(files)
                items = []
                for item in plan["documents"]:
                    try:
                        items.append(self.app.storage.import_payload(item, case_id=case_id, visibility=visibility))
                    except (ValueError, OSError) as error:
                        items.append({"status": "failed", "filename": item.get("filename"), "reason": str(error)})
                counts = {key: sum(1 for item in items if item.get("status") == key)
                          for key in ("imported", "versioned", "duplicate", "failed")}
                self._json(200, {"ok": True, "project": plan["project"], "summary": plan["summary"],
                                 "counts": counts, "items": items, "skipped": plan["skipped"]})
                return
            if route == "/api/case-records/import":
                files = data.get("files")
                if not isinstance(files, list) or not files:
                    raise ValueError("files_required")
                case_id, visibility = data.get("case_id"), data.get("visibility", "public")
                items = []
                for item in files:
                    try:
                        items.append(self.app.storage.import_case_payload(item, case_id=case_id, visibility=visibility))
                    except (ValueError, OSError) as error:
                        items.append({"status": "failed", "filename": item.get("filename") if isinstance(item, dict) else None, "reason": str(error)})
                counts = {key: sum(1 for item in items if item.get("status") == key) for key in ("imported", "versioned", "duplicate", "pending", "failed")}
                self._json(200, {"ok": True, "counts": counts, "items": items})
                return
            if route == "/api/search":
                query = data.get("q", data.get("query", ""))
                if not isinstance(query, str) or not query.strip():
                    raise ValueError("query_required")
                self._json(200, {"ok": True, **self.app.storage.search(query, case_id=data.get("case_id"), limit=data.get("limit", 10))})
                return
            if route == "/api/research/preview":
                question = data.get("question")
                if not isinstance(question, str) or not question.strip():
                    raise ValueError("question_required")
                web_search_requested = bool(data.get("web_search", False))
                if web_search_requested and not data.get("external_allowed"):
                    raise ValueError("网页检索必须先开启外部模型")
                if web_search_requested and not data.get("external_confirmed"):
                    raise ValueError("预览网页检索前必须确认允许向 DuckDuckGo 发送问题")
                case_id = data.get("case_id")
                preview_steps = research_steps(question.strip(), data.get("steps") if "steps" in data else None)
                result = _apply_material_scope(
                    self.app.storage.search(question.strip(), case_id=case_id, limit=10), data,
                )
                citations = [{"title": h["title"], "text": h["text"], "location": h["location"],
                              "source": h.get("source"), "url": h.get("url"),
                              "document_id": h["document_id"], "passage_id": h["passage_id"],
                              "visibility": h.get("visibility"), "case_id": h.get("case_id"),
                              "verification": h.get("verification") or "待核实：请回读保存的原文版本"}
                             for h in result.get("hits", [])]
                web_citations = []
                web_search_meta = {"requested": web_search_requested, "provider": "DuckDuckGo", "status": "not_requested", "result_count": 0}
                if web_search_requested:
                    started = time.perf_counter()
                    try:
                        web_results = search_web(data.get("web_search_query") or question)
                        web_citations = _web_citations(web_results)
                        web_search_meta.update({"status": "success" if web_results else "empty", "result_count": len(web_results)})
                        self.app.storage.record_audit_event(
                            event_type="external_web_search_preview", provider="DuckDuckGo", model="html-search",
                            status="success" if web_results else "empty", duration_ms=int((time.perf_counter() - started) * 1000),
                            material_count=len(web_results),
                        )
                    except WebSearchError as error:
                        self.app.storage.record_audit_event(
                            event_type="external_web_search_preview", provider="DuckDuckGo", model="html-search",
                            status="failed", duration_ms=int((time.perf_counter() - started) * 1000),
                            material_count=0, error=str(error),
                        )
                        raise
                all_citations = citations + web_citations
                self._json(200, {"ok": True, "materials": _external_material_manifest(all_citations, case_id=case_id),
                                 "web_materials": _external_material_manifest(web_citations, case_id=case_id),
                                 "web_search": web_search_meta,
                                 "steps": preview_steps,
                                 "step_ids": [step["id"] for step in preview_steps if step["status"] != "skipped"],
                                 "case_id": case_id, "query": question.strip()})
                return
            if route == "/api/law-sources/query":
                self._json(200, {"ok": True, "source": self.app.official_sources.query(
                    data.get("law_name", data.get("law")), data.get("on_date", data.get("date")), data.get("article"))})
                return
            if route == "/api/law-sources/register":
                self._json(201, {"ok": True, "source": self.app.official_sources.register_version(data)})
                return
            if route == "/api/research":
                finished, result = _run_research(self.app, data)
                self._json(200, {"ok": True, "task": finished, "search": result})
                return
            if route == "/api/cards":
                name, content = data.get("name"), data.get("content")
                if not isinstance(name, str) or not isinstance(content, str):
                    raise ValueError("name 和 content 必填")
                self._json(201, {"ok": True, "card": self.app.storage.create_card(name, content, data.get("source"),
                    applicable_document=data.get("applicable_document"), issues=data.get("issues"),
                    steps=data.get("steps"), forbidden=data.get("forbidden"), confirmed=bool(data.get("confirmed", False)))})
                return
            if route == "/api/restore":
                package_value = data.get("backup_package_base64") or data.get("package_base64")
                if package_value is not None:
                    try:
                        package = base64.b64decode(package_value, validate=True)
                    except Exception as error:
                        raise ValueError("迁移包 base64 无效") from error
                    include_private = bool(data.get("include_private", False))
                    case_ids = data.get("case_ids", [])
                    if not isinstance(case_ids, list):
                        raise ValueError("case_ids 必须是数组")
                    self._json(200, {"ok": True, "counts": self.app.storage.restore_backup_package(
                        package, include_private=include_private, case_ids=case_ids)})
                    return
                backup = data.get("backup") if isinstance(data.get("backup"), dict) else data
                include_private = bool(data.get("include_private", False))
                case_ids = data.get("case_ids", [])
                if not isinstance(case_ids, list):
                    raise ValueError("case_ids 必须是数组")
                self._json(200, {"ok": True, "counts": self.app.storage.restore_backup(backup, include_private=include_private, case_ids=case_ids)})
                return
            if route.startswith("/api/cards/"):
                card_id = route.removeprefix("/api/cards/")
                updated = self.app.storage.update_card(card_id, **data)
                self._json(200 if updated else 404, {"ok": bool(updated), "card": updated} if updated else {"ok": False, "error": "card_not_found"})
                return
            if route == "/api/provider":
                base_url, model = data.get("base_url"), data.get("model")
                if not isinstance(base_url, str) or not isinstance(model, str):
                    raise ValueError("base_url 和 model 必填")
                provider_id = data.get("provider_id")
                existing = self.app.providers.get(str(provider_id)) if provider_id else None
                api_key = data.get("api_key")
                if not isinstance(api_key, str) or not api_key.strip():
                    api_key = getattr(existing, "api_key", "")
                api_key = api_key.strip() if isinstance(api_key, str) else ""
                config = self.app.storage.upsert_provider_config(
                    provider_id=str(provider_id) if provider_id else None,
                    name=data.get("name"), protocol=data.get("protocol"),
                    base_url=base_url, model=model,
                    # The client cannot choose a persisted credential reference.
                    # An empty reference records that the key is unavailable.
                    key_ref=None if api_key else "", active=True,
                )
                self.app.provider = ModelProvider(base_url=base_url, model=model,
                                                  api_key=api_key, name=config["name"], protocol=config["protocol"])
                self.app.providers[config["id"]] = self.app.provider
                self.app.active_provider_id = config["id"]
                self._json(200, {"ok": True, "provider_id": config["id"],
                                 "provider": {**self.app.provider.status(), "provider_id": config["id"]}})
                return
            if route == "/api/provider/clear-key":
                provider_id = data.get("provider_id") or self.app.active_provider_id
                if not isinstance(provider_id, str) or not provider_id.strip():
                    raise ValueError("provider_id 必填")
                config = self.app.storage.clear_provider_key_ref(provider_id)
                if not config:
                    self._json(404, {"ok": False, "error": "供应商配置不存在"})
                    return
                provider = self.app.providers.get(provider_id)
                if provider is None and provider_id == self.app.active_provider_id:
                    provider = self.app.provider
                if provider is not None:
                    provider.clear_api_key()
                status = provider.status() if provider is not None else {
                    "configured": False, "provider": config["name"], "protocol": config["protocol"],
                    "model": config["model"], "base_url": config["base_url"], "error": None,
                }
                self._json(200, {"ok": True, "provider_id": provider_id, "key_cleared": True,
                                 "provider": {**status, "provider_id": provider_id}})
                return
            if route == "/api/providers/switch":
                provider_id = data.get("provider_id")
                if not isinstance(provider_id, str) or not provider_id.strip():
                    raise ValueError("provider_id 必填")
                config = self.app.storage.set_active_provider(provider_id)
                provider = self.app.providers.get(provider_id)
                if provider is None:
                    provider = ModelProvider(base_url=config["base_url"], model=config["model"], name=config["name"], protocol=config["protocol"])
                    self.app.providers[provider_id] = provider
                self.app.provider = provider
                self.app.active_provider_id = provider_id
                self._json(200, {"ok": True, "provider_id": provider_id,
                                 "provider": {**provider.status(), "provider_id": provider_id}})
                return
            if route == "/api/provider/test":
                self._json(200, {"ok": True, "answer": self.app.provider.chat([{"role": "user", "content": "仅回复连接测试成功"}], max_tokens=32), "provider": self.app.provider.status()})
                return
            self._json(404, {"ok": False, "error": "not_found"})
        except ProviderNotConfigured as error:
            self._error(error, 503)
        except WebSearchError as error:
            self._error(error, 502)
        except (ValueError, TypeError, OSError) as error:
            self._error(error)

    def do_DELETE(self) -> None:
        parsed = urlsplit(self.path)
        route = parsed.path
        params = parse_qs(parsed.query)
        if route.startswith("/api/cards/"):
            deleted = self.app.storage.delete_card(route.removeprefix("/api/cards/"))
            self._json(200 if deleted else 404, {"ok": deleted, "deleted": deleted} if deleted else {"ok": False, "error": "card_not_found"})
            return
        if route.startswith("/api/tasks/"):
            task_id = route.removeprefix("/api/tasks/").strip("/")
            if not task_id or "/" in task_id:
                self._json(404, {"ok": False, "error": "task_not_found"})
                return
            deleted = self.app.storage.delete_task(task_id, params.get("case_id", [None])[0])
            self._json(200 if deleted else 404, {"ok": True, **(deleted or {})} if deleted else {"ok": False, "error": "task_not_found"})
            return
        segments = route.strip("/").split("/")
        if len(segments) == 5 and segments[0:2] == ["api", "documents"] and segments[3] == "versions":
            document_id, version_id = segments[2], segments[4]
            deleted = self.app.storage.delete_document_version(
                document_id, version_id, params.get("case_id", [None])[0],
            )
            self._json(200 if deleted else 404, {"ok": True, **(deleted or {})} if deleted else {"ok": False, "error": "document_version_not_found"})
            return
        self._json(404, {"ok": False, "error": "not_found"})


def serve(host: str, port: int, provider_base_url: str | None = None, provider_model: str | None = None) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("backend 只允许监听本机回环地址")
    server = LocalServer((host, port), ApiHandler)
    if provider_base_url or provider_model:
        server.provider = ModelProvider(base_url=provider_base_url, model=provider_model)
    print(f"BACKEND_READY http://{host}:{server.server_port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--provider-base-url")
    parser.add_argument("--provider-model")
    args = parser.parse_args(argv)
    serve(args.host, args.port, args.provider_base_url, args.provider_model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
