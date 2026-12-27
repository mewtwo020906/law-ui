"""OpenAI-compatible request and response helpers for Open WebUI."""

from __future__ import annotations

from dataclasses import dataclass
import hmac
import os
import time
import uuid
from typing import Any, Mapping


MODEL_ID = "law-workbench"


@dataclass(frozen=True)
class OpenWebUIIdentity:
    """Identity asserted by the trusted Pipe-to-workbench boundary."""

    user_id: str | None = None
    email: str | None = None
    role: str | None = None


class OpenWebUIError(ValueError):
    """A client-facing adapter error with an OpenAI-style error code."""

    def __init__(self, message: str, code: str = "invalid_request", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class OpenWebUIChatRequest:
    model: str
    question: str
    case_id: str | None
    external_allowed: bool
    external_confirmed: bool
    external_material_ids: list[str] | None
    steps: list[Any] | None
    conversation_id: str | None
    user_id: str | None
    user_email: str | None
    user_role: str | None
    stream: bool
    request_id: str

    def research_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "question": self.question,
            "case_id": self.case_id,
            "external_allowed": self.external_allowed,
            "external_confirmed": self.external_confirmed,
        }
        if self.external_material_ids is not None:
            payload["external_material_ids"] = list(self.external_material_ids)
        if self.steps is not None:
            payload["steps"] = self.steps
        if self.user_id:
            payload["user_id"] = self.user_id
        if self.user_email:
            payload["user_email"] = self.user_email
        if self.user_role:
            payload["user_role"] = self.user_role
        return payload


def _field(payload: Mapping[str, Any], metadata: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in metadata:
            return metadata[name]
    for name in names:
        if name in payload:
            return payload[name]
    return None


def _optional_text(value: Any, field_name: str, *, max_length: int = 200) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise OpenWebUIError(f"{field_name} must be a string", f"{field_name}_invalid")
    value = value.strip()
    if not value:
        return None
    if len(value) > max_length:
        raise OpenWebUIError(f"{field_name} is too long", f"{field_name}_too_long")
    return value


def _boolean(value: Any, field_name: str, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise OpenWebUIError(f"{field_name} must be boolean", f"{field_name}_invalid")
    return value


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict) or item.get("type") not in {None, "text"} or not isinstance(item.get("text"), str):
                raise OpenWebUIError("only text message content is supported", "message_content_invalid")
            parts.append(item["text"])
        return "\n".join(parts).strip()
    raise OpenWebUIError("message content must be text", "message_content_invalid")


def parse_chat_request(payload: Mapping[str, Any], *, request_id: str | None = None,
                       identity: OpenWebUIIdentity | None = None) -> OpenWebUIChatRequest:
    if not isinstance(payload, Mapping):
        raise OpenWebUIError("request body must be an object", "request_invalid")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > 50:
        raise OpenWebUIError("messages must be a non-empty array", "messages_invalid")
    question = ""
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant"}:
            raise OpenWebUIError("message role is invalid", "message_invalid")
        if message.get("role") == "user":
            question = _message_text(message.get("content"))
    if not question:
        raise OpenWebUIError("a user message is required", "question_required")

    metadata = payload.get("metadata", {})
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, Mapping):
        raise OpenWebUIError("metadata must be an object", "metadata_invalid")
    model = _optional_text(payload.get("model"), "model") or MODEL_ID
    case_id = _optional_text(_field(payload, metadata, "case_id"), "case_id")
    external_allowed = _boolean(_field(payload, metadata, "external_allowed"), "external_allowed")
    external_confirmed = _boolean(_field(payload, metadata, "external_confirmed"), "external_confirmed")
    if external_allowed and not external_confirmed:
        raise OpenWebUIError("external transmission requires explicit confirmation", "external_confirmation_required")

    raw_material_ids = _field(payload, metadata, "external_material_ids", "material_ids")
    material_ids: list[str] | None
    if raw_material_ids is None:
        material_ids = None
    elif not isinstance(raw_material_ids, list):
        raise OpenWebUIError("external_material_ids must be an array", "external_materials_invalid")
    else:
        material_ids = []
        for value in raw_material_ids:
            if not isinstance(value, (str, int)) or not str(value).strip():
                raise OpenWebUIError("external_material_ids must contain identifiers", "external_materials_invalid")
            material_ids.append(str(value).strip())
        if external_allowed and not material_ids:
            raise OpenWebUIError("external transmission requires a reviewed material list", "external_materials_required")
    if external_allowed and material_ids is None:
        raise OpenWebUIError("external transmission requires a reviewed material list", "external_materials_required")

    raw_steps = _field(payload, metadata, "steps")
    if raw_steps is not None and not isinstance(raw_steps, list):
        raise OpenWebUIError("steps must be an array", "steps_invalid")
    conversation_id = _optional_text(_field(payload, metadata, "conversation_id", "session_id"), "conversation_id")
    user_id = identity.user_id if identity else None
    user_email = identity.email if identity else None
    user_role = identity.role if identity else None
    stream = _boolean(payload.get("stream"), "stream")
    return OpenWebUIChatRequest(
        model=model,
        question=question,
        case_id=case_id,
        external_allowed=external_allowed,
        external_confirmed=external_confirmed,
        external_material_ids=material_ids,
        steps=raw_steps,
        conversation_id=conversation_id,
        user_id=user_id,
        user_email=user_email,
        user_role=user_role,
        stream=stream,
        request_id=request_id or f"req-{uuid.uuid4().hex}",
    )


def _shared_token_matches(headers: Mapping[str, str]) -> bool:
    expected = os.environ.get("WORKBENCH_OPENWEBUI_TOKEN", "").strip()
    supplied = headers.get("Authorization", "")
    return bool(expected and hmac.compare_digest(supplied, f"Bearer {expected}"))


def authorize(headers: Mapping[str, str]) -> OpenWebUIIdentity:
    expected = os.environ.get("WORKBENCH_OPENWEBUI_TOKEN", "").strip()
    if not expected:
        return OpenWebUIIdentity()
    if not _shared_token_matches(headers):
        raise OpenWebUIError("Open WebUI authorization failed", "unauthorized", 401)
    return OpenWebUIIdentity(
        user_id=_optional_text(headers.get("X-OpenWebUI-User-ID"), "user_id", max_length=200),
        email=_optional_text(headers.get("X-OpenWebUI-User-Email"), "user_email", max_length=320),
        role=_optional_text(headers.get("X-OpenWebUI-User-Role"), "user_role", max_length=40),
    )


def identity_is_trusted(headers: Mapping[str, str]) -> bool:
    """Return whether a user identity came through the configured shared token boundary."""
    return _shared_token_matches(headers)


def bind_conversation(bindings: dict[str, str], conversation_id: str | None, case_id: str | None) -> None:
    if not conversation_id:
        return
    scope = case_id or "__public__"
    existing = bindings.get(conversation_id)
    if existing is not None and existing != scope:
        raise OpenWebUIError("conversation is already bound to another case", "conversation_case_mismatch")
    bindings.setdefault(conversation_id, scope)


def models_response() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [{"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "local-workbench"}],
    }


def _scoped_rows(items: Any, case_id: str | None, field_name: str) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        item_case = item.get("case_id")
        if item_case not in {None, case_id}:
            raise OpenWebUIError(f"{field_name} crossed the selected case boundary", "case_isolation_failed", 500)
        rows.append(dict(item))
    return rows


def _openwebui_sources(citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map workbench citations to Open WebUI's native sources envelope."""
    sources: list[dict[str, Any]] = []
    for citation in citations:
        document_id = str(citation.get("document_id") or citation.get("passage_id") or "")
        title = str(citation.get("title") or "工作台资料")
        text = str(citation.get("text") or "")
        if not document_id:
            continue
        metadata = {
            "source": title,
            "name": title,
            "file_id": document_id,
            "passage_id": citation.get("passage_id"),
            "location": citation.get("location"),
            "case_id": citation.get("case_id"),
        }
        sources.append({
            "source": {"id": document_id, "name": title, "type": "file"},
            "document": [text],
            "metadata": [metadata],
        })
    return sources


def completion_response(task: Mapping[str, Any], request: OpenWebUIChatRequest) -> dict[str, Any]:
    citations = _scoped_rows(task.get("citations"), request.case_id, "citation")
    external_materials = _scoped_rows(task.get("external_materials"), request.case_id, "external material")
    answer_meta = task.get("answer_meta") if isinstance(task.get("answer_meta"), dict) else {}
    response = {
        "id": f"chatcmpl-{task.get('id') or request.request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": request.model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": str(task.get("answer") or "")},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "x_workbench": {
            "task_id": task.get("id"),
            "case_id": request.case_id,
            "user_id": request.user_id,
            "citation_status": answer_meta.get("citation_status", "not_required"),
            "guard_status": answer_meta.get("guard_status", "passed"),
            "model_call_status": answer_meta.get("model_call_status", "not_requested"),
            "citations": citations,
            "external_materials": external_materials,
            "external_allowed": bool(task.get("external_allowed")),
            "external_confirmed": bool(task.get("external_confirmed")),
        },
    }
    sources = _openwebui_sources(citations)
    if sources:
        response["sources"] = sources
    return response


def stream_events(completion: Mapping[str, Any]) -> list[dict[str, Any]]:
    choice = completion["choices"][0]
    content = choice["message"]["content"]
    events: list[dict[str, Any]] = []
    if completion.get("sources"):
        events.append({"sources": completion["sources"]})
    events.append({
            "id": completion["id"], "object": "chat.completion.chunk", "created": completion["created"],
            "model": completion["model"],
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
        })
    events.append({
            "id": completion["id"], "object": "chat.completion.chunk", "created": completion["created"],
            "model": completion["model"],
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "x_workbench": completion.get("x_workbench", {}),
        })
    return events


__all__ = [
    "OpenWebUIChatRequest", "OpenWebUIError", "OpenWebUIIdentity", "authorize", "bind_conversation",
    "completion_response", "identity_is_trusted", "models_response", "parse_chat_request", "stream_events",
]
