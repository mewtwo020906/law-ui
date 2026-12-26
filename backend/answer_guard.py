"""Grounding and citation helpers for the research answer envelope."""
from __future__ import annotations

import re
from typing import Any

_CITATION_RE = re.compile(r"\[(?:passage_id:)?([A-Za-z0-9_-]+|\d+)\]")
_DATE_RE = re.compile(
    r"(?:19|20)\d{2}\s*(?:\u5e74\s*)?(?:\u6708|[-/.])?\s*\d{1,2}\s*(?:\u6708|[-/.])\s*\d{1,2}\s*(?:\u65e5)?"
)
_AMOUNT_RE = re.compile(
    r"\b\d{2,}(?:\.\d+)?\s*(?:\u4eba\u6c11\u5e01|\u4e07\u5143|\u4ebf\u5143|\u5143|\u4e07|\u4ebf|yuan|RMB|%)"
)
_CASE_NO_RE = re.compile(r"\(\d{4}\)[A-Za-z\u4e00-\u9fff]{0,8}\d+\s*(?:\u53f7)?")
_VERSION_RE = re.compile(
    r"(?:19|20)\d{2}\s*(?:\u5e74\s*)?(?:\u7248|\u4fee\u8ba2|\u4fee\u8ba2\u7248|edition|revision)"
)
_ENTITY_RE = re.compile(
    r"(?:[\u4e00-\u9fffA-Za-z0-9]{2,30}(?:\u516c\u53f8|\u6cd5\u9662|\u5927\u5b66|\u94f6\u884c|\u4e8b\u52a1\u6240|\u96c6\u56e2|\u59d4\u5458\u4f1a)|\b[A-Z][A-Za-z0-9&.-]{1,40}\s+(?:Corporation|Company|Ltd|Inc|Court|University|Bank)\b)"
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalise(value: str) -> str:
    return re.sub(r"\s+", "", _text(value)).lower()


def _citation_id(item: dict[str, Any], index: int) -> str:
    return _text(item.get("passage_id") or item.get("citation_id") or item.get("id")) or str(index)


def _citation_lookup(citations: list[dict[str, Any]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for index, citation in enumerate(citations, 1):
        identity = _citation_id(citation, index)
        lookup[identity] = identity
        lookup[str(index)] = identity
    return lookup


def _claims(answer: str, lookup: dict[str, str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for line in re.split(r"\n+|(?<=[.!?\u3002\uff01\uff1f])", answer):
        text = _text(line)
        if not text:
            continue
        marker_ids = [lookup[marker] for marker in _CITATION_RE.findall(text) if marker in lookup]
        result.append({
            "text": text,
            "citation_ids": list(dict.fromkeys(marker_ids)),
            "status": "bound" if marker_ids else "pending",
        })
    return result


def _fact_tokens(answer: str) -> list[str]:
    tokens: list[str] = []
    for pattern in (_DATE_RE, _AMOUNT_RE, _CASE_NO_RE, _VERSION_RE, _ENTITY_RE):
        tokens.extend(match.group(0).strip() for match in pattern.finditer(answer))
    return list(dict.fromkeys(token for token in tokens if token))


def validate_external_facts(answer: str, source_text: str, question: str = "") -> dict[str, Any]:
    """Reject concrete facts absent from the question and sent sources."""
    haystack = _normalise(f"{source_text}\n{question}")
    missing = [token for token in _fact_tokens(_text(answer)) if _normalise(token) not in haystack]
    return {
        "ok": not missing,
        "missing": list(dict.fromkeys(missing)),
        "checked": ["amount", "date", "case_number", "law_version", "entity"],
    }


def _counterarguments(citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build conservative, traceable counterargument review items.

    The local workflow has supporting passages but no independent opposing-
    evidence index. Emit review questions tied to those passages and mark
    them pending instead of inventing an opposing fact or legal position.
    """
    if not citations:
        return [{
            "id": "counterargument-1",
            "text": "反方核查点：当前没有可绑定的本地材料，无法形成有依据的反方意见。",
            "status": "pending_review",
            "citation_ids": [],
            "basis_type": "missing",
            "reason": "缺少可核验材料",
        }]
    result: list[dict[str, Any]] = []
    for index, citation in enumerate(citations[:5], 1):
        citation_id = _citation_id(citation, index)
        title = _text(citation.get("title")) or "当前材料"
        result.append({
            "id": f"counterargument-{index}",
            "text": f"反方核查点：当前材料“{title[:120]}”属于支持性依据，仍需核查是否存在相反事实、例外条件或不利法源。",
            "status": "pending_review",
            "citation_ids": [citation_id],
            "basis_type": "supporting_only",
            "reason": "当前命中材料没有直接反方依据",
        })
    return result


def build_answer_metadata(*, question: str, answer: str, citations: list[dict[str, Any]],
                          external_materials: list[dict[str, Any]] | None = None,
                          local_answer: str = "", model_call_status: str = "not_requested") -> dict[str, Any]:
    citations = [item for item in citations if isinstance(item, dict)]
    external_materials = [item for item in (external_materials or []) if isinstance(item, dict)]
    lookup = _citation_lookup(citations)
    claims = _claims(_text(answer), lookup)
    citation_status = "not_required"
    missing: list[str] = []
    if external_materials:
        citation_status = "bound" if claims and all(item["citation_ids"] for item in claims) else "pending"
        if citation_status == "pending":
            missing.append("\u5916\u90e8\u6a21\u578b\u7b54\u6848\u7f3a\u5c11\u53ef\u56de\u67e5\u7684\u5f15\u7528")
    elif citations and claims:
        citation_status = "bound" if all(item["citation_ids"] for item in claims) else "pending"
    if not citations:
        missing.append("\u672c\u5730\u8d44\u6599\u4e2d\u6ca1\u6709\u53ef\u7ed1\u5b9a\u7684\u5f15\u7528")
    source_text = "\n".join(_text(item.get("text") or item.get("excerpt")) for item in citations + external_materials)
    should_guard = bool(external_materials) or model_call_status == "success"
    guard = validate_external_facts(answer, source_text, question) if should_guard else {"ok": True, "missing": [], "checked": []}
    if not guard["ok"]:
        missing.append("\u5916\u90e8\u6a21\u578b\u5305\u542b\u6765\u6e90\u4e2d\u4e0d\u5b58\u5728\u7684\u5173\u952e\u4e8b\u5b9e\uff1a" + ", ".join(guard["missing"]))
    local_facts = [{
        "citation_id": _citation_id(item, index), "text": _text(item.get("text")),
        "title": _text(item.get("title")), "location": _text(item.get("location")),
        "source_type": "local_fact",
    } for index, item in enumerate(citations, 1)]
    sources = [{
        "citation_id": _citation_id(item, index), "title": _text(item.get("title")),
        "source": _text(item.get("source") or item.get("url")),
        "location": _text(item.get("location")), "verification": _text(item.get("verification")) or "pending",
    } for index, item in enumerate(citations, 1)]
    external = [{
        "passage_id": _text(item.get("passage_id")), "title": _text(item.get("title")),
        "location": _text(item.get("location")), "excerpt": _text(item.get("excerpt")),
    } for item in external_materials]
    counterarguments = _counterarguments(citations)
    return {
        "schema_version": 1, "local_facts": local_facts, "sources": sources,
        "external_materials": external, "missing_data": list(dict.fromkeys(missing)),
        "claims": claims, "counterarguments": counterarguments, "citation_status": citation_status,
        "guard_status": "passed" if guard["ok"] else "blocked", "guard": guard,
        "local_answer": _text(local_answer), "model_call_status": _text(model_call_status) or "not_requested",
        "sections": {
            "material_facts": local_facts, "legal_sources": sources,
            "external_materials": external, "analysis": claims,
            "counterarguments": counterarguments, "pending_review": list(dict.fromkeys(missing)),
        },
    }


__all__ = ["build_answer_metadata", "validate_external_facts"]
