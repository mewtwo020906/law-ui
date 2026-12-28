"""title: Law Workbench Case-Aware Pipe
author: Cross-Platform Workbench
version: 0.1.0
description: Open WebUI Pipe for case selection, scoped research and citations.
requirements: httpx,pydantic
"""

from __future__ import annotations

import html
import json
import os
from typing import Any, AsyncGenerator

import httpx
from pydantic import BaseModel, Field


def _bridge_root() -> str:
    return os.environ.get("WORKBENCH_BRIDGE_ROOT", "http://host.docker.internal:8765").rstrip("/")


def _metadata_prompt(body: dict, metadata: dict | None) -> str:
    if metadata and isinstance(metadata.get("base_user_prompt"), str) and metadata["base_user_prompt"].strip():
        return metadata["base_user_prompt"].strip()
    for message in reversed(body.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                return "\n".join(
                    item.get("text", "") for item in content
                    if isinstance(item, dict) and isinstance(item.get("text"), str)
                ).strip()
    raise ValueError("未找到用户问题")


def _user_valve(user: dict, name: str, default: Any = None) -> Any:
    valves = user.get("valves") if isinstance(user, dict) else None
    if valves is None:
        return default
    if hasattr(valves, name):
        return getattr(valves, name)
    if isinstance(valves, dict):
        return valves.get(name, default)
    return default


def _user_identity(user: dict | None, name: str) -> str:
    if isinstance(user, dict):
        value = user.get(name)
    else:
        value = getattr(user, name, None)
    return str(value).strip() if value is not None else ""


def _source_markup(extension: dict) -> str:
    citations = extension.get("citations") if isinstance(extension, dict) else []
    if not isinstance(citations, list) or not citations:
        return ""
    rows: list[str] = []
    for index, citation in enumerate(citations, 1):
        if not isinstance(citation, dict):
            continue
        passage_id = str(citation.get("passage_id") or "")
        resource_id = str(citation.get("document_id") or passage_id)
        title = html.escape(str(citation.get("title") or "工作台资料"), quote=True)
        excerpt = html.escape(str(citation.get("text") or ""))
        location = html.escape(str(citation.get("location") or "位置待补"), quote=True)
        if not passage_id:
            continue
        rows.append(
            f'<source id="{index}" name="{title} · {location}" '
            f'resource-id="{html.escape(resource_id, quote=True)}" '
            f'resource-type="collection">{excerpt}</source>'
        )
    return "\n\n".join(rows)


def _source_markdown(extension: dict) -> str:
    citations = extension.get("citations") if isinstance(extension, dict) else []
    if not isinstance(citations, list) or not citations:
        return ""
    rows: list[str] = []
    for index, citation in enumerate(citations, 1):
        if not isinstance(citation, dict):
            continue
        # This block is Markdown text injected into the assistant response.
        # HTML escaping here makes the visible citation show entities such as
        # ``&lt;``. Keep the text readable and prefix every excerpt line so a
        # multiline passage stays inside the block quote.
        title = str(citation.get("title") or "工作台资料").replace("\n", " ")
        location = str(citation.get("location") or "位置待补").replace("\n", " ")
        excerpt = str(citation.get("text") or "").replace("\r\n", "\n").replace("\r", "\n")
        excerpt = "\n".join(f"  > {line}" for line in excerpt.split("\n"))
        rows.append(f"- [{index}] {title}（{location}）\n{excerpt}")
    return "来源\n\n" + "\n".join(rows) if rows else ""


class Pipe:
    class Valves(BaseModel):
        WORKBENCH_BASE_URL: str = Field(
            default="http://host.docker.internal:8765/openwebui",
            description="工作台 Open WebUI 适配层地址",
        )
        WORKBENCH_TOKEN: str = Field(
            default="",
            description="可选的 WORKBENCH_OPENWEBUI_TOKEN",
            json_schema_extra={"input": {"type": "password"}},
        )

    class UserValves(BaseModel):
        CASE_ID: str = Field(
            default="",
            description="当前案件。请先选择案件，再开始新的会话",
            json_schema_extra={"input": {"type": "select", "options": "list_cases"}},
        )
        EXTERNAL_ALLOWED: bool = Field(default=False, description="允许把已确认的材料发送给外部模型")
        EXTERNAL_CONFIRMED: bool = Field(default=False, description="已确认接收方、用途和材料范围")
        EXTERNAL_MATERIAL_IDS: str = Field(
            default="",
            description="外发预览返回的 passage_id，使用英文逗号分隔",
        )

        @classmethod
        def list_cases(cls, __user__=None) -> list[dict[str, str]]:
            """Populate the Open WebUI chat control from the local case list."""
            try:
                params = {}
                user_id = _user_identity(__user__, "id")
                if user_id:
                    params["user_id"] = user_id
                headers = {}
                token = os.environ.get("WORKBENCH_OPENWEBUI_TOKEN", "").strip()
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                identity_headers = {
                    "X-OpenWebUI-User-ID": user_id,
                    "X-OpenWebUI-User-Email": _user_identity(__user__, "email"),
                    "X-OpenWebUI-User-Role": _user_identity(__user__, "role"),
                }
                headers.update({key: value for key, value in identity_headers.items() if value})
                response = httpx.get(f"{_bridge_root()}/openwebui/v1/cases", headers=headers, timeout=3)
                response.raise_for_status()
                cases = response.json().get("cases", [])
            except (httpx.HTTPError, ValueError, TypeError):
                return [{"value": "", "label": "公开资料"}]
            options = [{"value": "", "label": "公开资料"}]
            for case in cases:
                if isinstance(case, dict) and case.get("id"):
                    options.append({"value": str(case["id"]), "label": str(case.get("name") or case["id"])})
            return options

    def __init__(self) -> None:
        self.valves = self.Valves()

    async def pipes(self) -> list[dict[str, str]]:
        return [{"id": "law-workbench", "name": "法律研究工作台"}]

    def _headers(self, user: dict | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.valves.WORKBENCH_TOKEN.strip():
            headers["Authorization"] = f"Bearer {self.valves.WORKBENCH_TOKEN.strip()}"
        identity_headers = {
            "X-OpenWebUI-User-ID": _user_identity(user, "id"),
            "X-OpenWebUI-User-Email": _user_identity(user, "email"),
            "X-OpenWebUI-User-Role": _user_identity(user, "role"),
        }
        headers.update({key: value for key, value in identity_headers.items() if value})
        return headers

    def _payload(self, body: dict, user: dict, metadata: dict | None) -> dict:
        case_id = str(_user_valve(user, "CASE_ID", "") or "").strip() or None
        external_allowed = bool(_user_valve(user, "EXTERNAL_ALLOWED", False))
        external_confirmed = bool(_user_valve(user, "EXTERNAL_CONFIRMED", False))
        raw_ids = str(_user_valve(user, "EXTERNAL_MATERIAL_IDS", "") or "")
        material_ids = [value.strip() for value in raw_ids.split(",") if value.strip()]
        conversation_id = None
        if isinstance(metadata, dict):
            conversation_id = metadata.get("chat_id") or metadata.get("session_id")
        user_id = _user_identity(user, "id")
        user_email = _user_identity(user, "email")
        user_role = _user_identity(user, "role")
        payload = {
            "model": "law-workbench",
            "messages": [{"role": "user", "content": _metadata_prompt(body, metadata)}],
            "stream": bool(body.get("stream", True)),
            "metadata": {
                "case_id": case_id,
                "conversation_id": conversation_id,
                "external_allowed": external_allowed,
                "external_confirmed": external_confirmed,
                "user_id": user_id or None,
                "user_email": user_email or None,
                "user_role": user_role or None,
            },
        }
        if material_ids:
            payload["metadata"]["external_material_ids"] = material_ids
        return payload

    async def _stream(self, response: httpx.Response) -> AsyncGenerator[str, None]:
        extension: dict[str, Any] = {}
        async for line in response.aiter_lines():
            if not line:
                continue
            if line.startswith("data: "):
                value = line[6:]
                if value == "[DONE]":
                    markup = _source_markdown(extension)
                    if markup:
                        yield "data: " + json.dumps({
                            "choices": [{"index": 0, "delta": {"content": "\n\n" + markup}, "finish_reason": None}],
                        }, ensure_ascii=False) + "\n\n"
                    yield "data: [DONE]\n\n"
                    return
                try:
                    event = json.loads(value)
                    if isinstance(event, dict) and isinstance(event.get("x_workbench"), dict):
                        extension = event["x_workbench"]
                except json.JSONDecodeError:
                    pass
            yield line + "\n\n"

    async def _stream_request(self, payload: dict, user: dict | None = None) -> AsyncGenerator[str, None]:
        async with httpx.AsyncClient(timeout=1800) as client:
            async with client.stream(
                "POST", f"{self.valves.WORKBENCH_BASE_URL.rstrip('/')}/v1/chat/completions",
                headers=self._headers(user), json=payload,
            ) as response:
                if response.status_code >= 400:
                    detail = await response.aread()
                    raise RuntimeError(f"工作台请求失败（HTTP {response.status_code}）：{detail.decode('utf-8', errors='replace')}")
                async for chunk in self._stream(response):
                    yield chunk

    async def pipe(self, body: dict, __user__: dict, __metadata__: dict = None, __request__=None):
        payload = self._payload(body, __user__ or {}, __metadata__ or {})
        if payload["stream"]:
            return self._stream_request(payload, __user__ or {})
        async with httpx.AsyncClient(timeout=1800) as client:
            response = await client.post(
                f"{self.valves.WORKBENCH_BASE_URL.rstrip('/')}/v1/chat/completions",
                headers=self._headers(__user__ or {}), json=payload,
            )
            if response.status_code >= 400:
                detail = response.text
                raise RuntimeError(f"工作台请求失败（HTTP {response.status_code}）：{detail}")
            result = response.json()
            if not isinstance(result, dict):
                raise RuntimeError("工作台响应格式无效")
            choices = result.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                message = choices[0].get("message")
                if isinstance(message, dict):
                    markup = _source_markdown(result.get("x_workbench", {}))
                    if markup:
                        message["content"] = str(message.get("content") or "") + "\n\n" + markup
            return result
