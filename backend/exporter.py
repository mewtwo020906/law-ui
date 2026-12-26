"""Editable Word export for saved legal research results.

The module accepts plain dictionaries so API handlers can export a persisted
task without coupling storage to the document writer.  Citations stay next to
the body text and every source includes its saved location.  Missing evidence
is labelled ``待核实`` instead of being silently promoted to a conclusion.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import zipfile
from xml.sax.saxutils import escape as xml_escape

try:
    from docx import Document
    from docx.shared import Pt
except Exception:  # pragma: no cover - minimal installs use OOXML fallback
    Document = None
    Pt = None


class ExportError(RuntimeError):
    pass


REPORT_SECTION_ORDER = ("法源或资料", "正反分析", "研究分析")


@dataclass(frozen=True)
class Citation:
    citation_id: str
    title: str
    source: str = ""
    original_url: str = ""
    location: str = ""
    excerpt: str = ""
    status: str = "已核实"
    document_id: str = ""
    chunk_id: str = ""

    @classmethod
    def from_value(cls, value: object, index: int = 1) -> "Citation":
        if isinstance(value, cls):
            return value
        if not isinstance(value, dict):
            return cls(str(index), str(value or "未命名来源"), status="待核实")
        state = str(value.get("status") or value.get("verification_status") or value.get("verification") or "已核实")
        if state.lower() in {"pending", "unverified", "missing", "待补", "待核实"} or state.startswith("待核实"):
            state = "待核实"
        return cls(
            str(value.get("citation_id") or value.get("id") or value.get("ref") or index),
            str(value.get("title") or value.get("name") or "未命名来源"),
            str(value.get("source") or value.get("publisher") or ""),
            str(value.get("original_url") or value.get("url") or ""),
            str(value.get("location") or value.get("position") or value.get("page") or ""),
            str(value.get("excerpt") or value.get("text") or value.get("paragraph") or ""),
            state,
            str(value.get("document_id") or ""),
            str(value.get("chunk_id") or ""),
        )


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "\n".join(_text(item) for item in value)
    return str(value)


def _lines(value: object) -> list[str]:
    return [line.strip() for line in _text(value).replace("\r", "\n").split("\n") if line.strip()]


def _citations(value: object) -> list[Citation]:
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, (list, tuple)):
        value = []
    return [Citation.from_value(item, i) for i, item in enumerate(value, 1)]


def _citation_summary(citations: list[Citation], *, empty: str) -> str:
    """Build a traceable summary for a required report chapter.

    Research tasks currently persist a single answer and a citation index.  A
    Word draft still needs stable chapters, so the exporter derives these
    summaries from the saved index and labels missing structure explicitly.
    """
    if not citations:
        return empty
    lines: list[str] = []
    for citation in citations:
        marker = f"[{citation.citation_id}]"
        location = citation.location or "保存原文位置缺失"
        excerpt = re.sub(r"\s+", " ", citation.excerpt).strip()
        if not excerpt:
            excerpt = "待核实：未保存原文摘录。"
        lines.append(f"{marker} {citation.title}（{location}）\n{excerpt}")
    return "\n".join(lines)


def _review_lines(value: object) -> list[str]:
    """Render structured review items without promoting them to facts."""
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, dict):
            text = _text(item.get("text") or item.get("reason"))
            if not text:
                continue
            status = _text(item.get("status")).lower()
            prefix = "反方意见（待核实）：" if status in {"pending", "pending_review", "unverified"} else "反方意见："
            refs = item.get("citation_ids")
            markers = ""
            if isinstance(refs, (list, tuple)):
                markers = " " + " ".join(f"[{_text(ref)}]" for ref in refs if _text(ref))
            result.append(prefix + text + markers)
        elif item:
            result.append("反方意见（待核实）：" + _text(item))
    return result


def _has_heading(sections: list[dict], *names: str) -> bool:
    return any(section.get("heading") in names for section in sections)


def _ordered_sections(sections: list[dict]) -> list[dict]:
    order = {heading: index for index, heading in enumerate(REPORT_SECTION_ORDER)}
    return [
        section for _index, section in sorted(
            enumerate(sections), key=lambda item: (order.get(item[1].get("heading"), len(order)), item[0])
        )
    ]


def normalise_report(report: dict | None = None, **kwargs) -> dict:
    """Normalise aliases used by task results into one export shape."""
    raw = dict(report or {})
    raw.update({k: v for k, v in kwargs.items() if v is not None})
    sections = raw.get("sections")
    if not isinstance(sections, list):
        sections = []
    output_sections = []
    section_citations: list[Citation] = []
    for section in sections:
        if isinstance(section, dict):
            citations = _citations(section.get("citations"))
            section_citations.extend(citations)
            output_sections.append({
                "heading": _text(section.get("heading") or section.get("title")),
                "body": _text(section.get("body") or section.get("text")),
                "citations": citations,
            })
        elif section:
            output_sections.append({"heading": "", "body": _text(section), "citations": []})
    all_citations = _citations(raw.get("citations") or raw.get("sources"))
    # A task result may attach a citation to the section that uses it instead
    # of repeating it at the top level.  Keep one report-wide source index so
    # the exported locator table remains complete.
    known = {citation.citation_id for citation in all_citations}
    for citation in section_citations:
        if citation.citation_id not in known:
            all_citations.append(citation)
            known.add(citation.citation_id)
    analysis = raw.get("analysis") or raw.get("body") or raw.get("answer") or ""
    if not output_sections and analysis:
        output_sections = [{"heading": "研究分析", "body": _text(analysis), "citations": all_citations}]
    facts = _text(raw.get("facts") or raw.get("key_facts"))
    if not facts:
        facts = _citation_summary(
            all_citations,
            empty="待核实：当前任务没有单独的关键事实字段，请回读引用原文。",
        )
    answer_meta = raw.get("answer_meta") if isinstance(raw.get("answer_meta"), dict) else {}
    meta_sections = answer_meta.get("sections") if isinstance(answer_meta.get("sections"), dict) else {}
    counterargument_lines = _review_lines(
        meta_sections.get("counterarguments", answer_meta.get("counterarguments")),
    )
    if not _has_heading(output_sections, "法源或资料"):
        output_sections.append({
            "heading": "法源或资料",
            "body": _citation_summary(
                all_citations,
                empty="待核实：当前任务没有可列示的法源或资料。",
            ),
            "citations": all_citations,
        })
    if not _has_heading(output_sections, "正反分析"):
        output_sections.append({
            "heading": "正反分析",
            "body": ("\n".join(counterargument_lines) if counterargument_lines else (
                "支持依据：已保存的引用材料见上文，并在文末来源表中回查。\n"
                "反方意见与限制：待核实：当前任务没有独立的结构化反方意见，需人工补充和复核。"
            )),
            "citations": all_citations,
        })
    elif counterargument_lines:
        for section in output_sections:
            if section.get("heading") == "正反分析":
                section["body"] = "\n".join(
                    part for part in (section.get("body", ""), *counterargument_lines) if part
                )
                break
    question = _text(raw.get("question") or raw.get("problem"))
    if not question:
        question = "待核实：未提供研究问题。"
    conclusion = _text(raw.get("conclusion") or raw.get("preliminary_judgment"))
    if not conclusion:
        conclusion = "待核实：当前任务没有结构化初步判断，请依据引用逐段复核。"
    pending = _text(raw.get("pending") or raw.get("pending_points") or raw.get("to_verify"))
    if not pending:
        pending = "待核实：请复核事实、证据、法源版本和反方意见。"
    return {
        "title": _text(raw.get("title") or "法律研究报告").strip() or "法律研究报告",
        "question": question,
        "case_name": _text(raw.get("case_name") or raw.get("case")),
        "facts": facts,
        "sections": output_sections,
        "conclusion": conclusion,
        "pending": pending,
        "citations": all_citations,
        "card_name": _text(raw.get("card_name") or raw.get("writing_card")),
        "generated_at": _text(raw.get("generated_at") or datetime.now(timezone.utc).replace(microsecond=0).isoformat()),
        "task_id": _text(raw.get("task_id")),
        "delivery_note": _text(raw.get("delivery_note") or "引用标识可在文末来源表中回查保存的原文段落。含“待核实”的内容需要人工复核。"),
    }


def _safe_filename(value: str) -> str:
    value = re.sub(r'[\\/:*?"<>|\r\n]+', "_", value).strip(" .")
    return (value or "研究报告")[:120]


def _source_lines(citations: list[Citation]) -> list[str]:
    result = []
    for i, c in enumerate(citations, 1):
        marker = f"[{c.citation_id or i}]"
        detail = " · ".join(part for part in (c.source, c.location) if part) or "保存原文位置缺失"
        line = f"{marker} {c.title}（{detail}）"
        if c.status not in {"已核实", "verified", "complete", "ok"}:
            line += f"〔{c.status}〕"
        if c.original_url:
            line += f"\n原链接：{c.original_url}"
        if c.excerpt:
            excerpt = re.sub(r"\s+", " ", c.excerpt).strip()
            line += "\n原文摘录：" + (excerpt[:257] + "…" if len(excerpt) > 260 else excerpt)
        result.append(line)
    return result


def _body_lines(text: str, citations: list[Citation]) -> list[str]:
    valid = {c.citation_id for c in citations}
    lines = []
    for line in _lines(text):
        # Explicit markers are preserved.  Unknown markers are left untouched
        # so an export cannot make a false citation look valid.
        if valid and not any(f"[{item}]" in line for item in valid):
            # The pipeline may return an answer and its source list separately.
            # Keep the source linkage visible in that case rather than creating
            # an untraceable paragraph in the Word draft.
            line = line.rstrip() + " " + " ".join(f"[{item}]" for item in valid)
        lines.append(line)
    return lines


def _write_python_docx(report: dict, path: Path) -> dict:
    doc = Document()
    if Pt is not None:
        doc.styles["Normal"].font.name = "等线"
        doc.styles["Normal"].font.size = Pt(10.5)
    title = doc.add_heading(report["title"], level=0)
    title.alignment = 1
    meta = []
    if report["case_name"]:
        meta.append("案件：" + report["case_name"])
    if report["generated_at"]:
        meta.append("生成时间：" + report["generated_at"])
    if report["task_id"]:
        meta.append("任务：" + report["task_id"])
    if meta:
        doc.add_paragraph(" · ".join(meta))
    if report["question"]:
        doc.add_heading("研究问题", level=1)
        doc.add_paragraph(report["question"])
    if report["facts"]:
        doc.add_heading("关键事实与证据", level=1)
        for line in _lines(report["facts"]):
            doc.add_paragraph(line)
    if report["card_name"]:
        doc.add_paragraph("采用写法卡：" + report["card_name"])
    for section in _ordered_sections(report["sections"]):
        if section["heading"]:
            doc.add_heading(section["heading"], level=1)
        refs = section["citations"] or report["citations"]
        for line in _body_lines(section["body"], refs):
            p = doc.add_paragraph()
            # Bold known [id] markers to keep them visible in Word.
            cursor = 0
            for match in re.finditer(r"\[([^\]]+)\]", line):
                if match.group(1) not in {c.citation_id for c in refs}:
                    continue
                if match.start() > cursor:
                    p.add_run(line[cursor:match.start()])
                run = p.add_run(match.group(0)); run.bold = True
                cursor = match.end()
            if cursor < len(line):
                p.add_run(line[cursor:])
    for heading, key in (("初步判断", "conclusion"), ("待核实与证据缺口", "pending")):
        if report[key]:
            doc.add_heading(heading, level=1)
            for line in _lines(report[key]):
                doc.add_paragraph(("待核实：" if key == "pending" else "") + line)
    doc.add_heading("来源与原文定位", level=1)
    for line in _source_lines(report["citations"]):
        doc.add_paragraph(line)
    if not report["citations"]:
        doc.add_paragraph("本报告没有可核实的来源记录。相关内容应视为待核实。")
    doc.add_heading("交付说明", level=1)
    doc.add_paragraph(report["delivery_note"])
    doc.save(path)
    warnings = ["报告中的“待核实”内容需要人工复核。"] if report["pending"] else []
    return {"path": str(path), "format": "docx", "citations_count": len(report["citations"]), "warnings": warnings}


_TYPES = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
_RELS = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'


def _xml_p(text: str, bold: bool = False) -> str:
    props = '<w:rPr><w:b/></w:rPr>' if bold else ''
    runs = []
    for i, line in enumerate(str(text).split("\n")):
        if i:
            runs.append('<w:br/>')
        runs.append(f'<w:r>{props}<w:t xml:space="preserve">{xml_escape(line)}</w:t></w:r>')
    return '<w:p>' + ''.join(runs) + '</w:p>'


def _write_minimal_docx(report: dict, path: Path) -> dict:
    ps = [_xml_p(report["title"], True)]
    if report["case_name"]: ps.append(_xml_p("案件：" + report["case_name"]))
    if report["question"]: ps.extend([_xml_p("研究问题", True), _xml_p(report["question"])])
    if report["facts"]: ps.extend([_xml_p("关键事实与证据", True), *[_xml_p(x) for x in _lines(report["facts"])]] )
    if report["card_name"]: ps.append(_xml_p("采用写法卡：" + report["card_name"]))
    for section in _ordered_sections(report["sections"]):
        if section["heading"]: ps.append(_xml_p(section["heading"], True))
        ps.extend(_xml_p(x) for x in _body_lines(section["body"], section["citations"] or report["citations"]))
    for heading, key in (("初步判断", "conclusion"), ("待核实与证据缺口", "pending")):
        if report[key]:
            ps.append(_xml_p(heading, True)); ps.extend(_xml_p(("待核实：" if key == "pending" else "") + x) for x in _lines(report[key]))
    ps.append(_xml_p("来源与原文定位", True)); ps.extend(_xml_p(x) for x in _source_lines(report["citations"]))
    ps.extend([_xml_p("交付说明", True), _xml_p(report["delivery_note"])])
    xml = '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + ''.join(ps) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr></w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _TYPES); archive.writestr("_rels/.rels", _RELS); archive.writestr("word/document.xml", xml)
    return {"path": str(path), "format": "docx", "citations_count": len(report["citations"]), "warnings": ["使用了标准库 OOXML 降级导出，复杂样式可能需要在 Word 中微调。"]}


def export_docx(report: dict | None = None, output_path: str | Path | None = None, **kwargs) -> dict:
    report = normalise_report(report, **kwargs)
    path = Path(output_path) if output_path else Path.cwd() / (_safe_filename(report["title"]) + ".docx")
    if path.suffix.lower() != ".docx": path = path.with_suffix(".docx")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return _write_python_docx(report, path) if Document is not None else _write_minimal_docx(report, path)
    except (OSError, ValueError, TypeError) as exc:
        raise ExportError(f"Word 导出失败：{exc}") from exc


def export_research_docx(output_path: str | Path, report: dict | None = None, **fields) -> dict:
    """Convenience wrapper accepting either a report dict or report fields."""
    return export_docx(report, output_path, **fields)


__all__ = ["Citation", "ExportError", "normalise_report", "export_docx", "export_research_docx"]
