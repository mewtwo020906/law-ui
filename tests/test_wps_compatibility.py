"""Portable OOXML checks for Word and WPS hand-off.

These checks validate the document package on every platform.  They do not
replace opening the result in the target WPS installation, so the companion
manual checklist records the remaining macOS acceptance step.
"""

from __future__ import annotations

from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import exporter  # noqa: E402


WPS_REPORT = {
    "title": "跨平台 WPS 兼容性验收",
    "question": "Windows 和 macOS 是否使用同一份研究结果？",
    "sections": [{
        "heading": "研究分析",
        "body": "同一份引用应在两种系统中保持可回查。[source-1]",
        "citations": [{
            "id": "source-1",
            "title": "跨平台材料",
            "source": "本机验收",
            "location": "第 1 段",
            "excerpt": "Windows 与 macOS 使用同一套工作流。",
        }],
    }],
    "conclusion": "保留原文定位和待核实提示。",
    "pending": "请在目标 WPS 中抽查引用。",
}


class WpsCompatibilityTests(unittest.TestCase):
    def save_evidence(self, path: Path) -> None:
        target = os.environ.get("WORKBENCH_WPS_EVIDENCE_DIR", "").strip()
        if not target:
            return
        evidence_dir = Path(target).expanduser().resolve()
        evidence_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, evidence_dir / path.name)

    def assert_portable_docx(self, path: Path) -> None:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("_rels/.rels", names)
            self.assertIn("word/document.xml", names)
            self.assertTrue(all("\\" not in name and not Path(name).is_absolute() for name in names))
            document_xml = archive.read("word/document.xml")
            ET.fromstring(document_xml)
            text = document_xml.decode("utf-8")
            self.assertIn("跨平台 WPS 兼容性验收", text)
            self.assertIn("同一套工作流", text)
            self.assertIn("source-1", text)

    def test_python_docx_export_is_portable_ooxml(self) -> None:
        with tempfile.TemporaryDirectory(prefix="workbench-wps-") as directory:
            path = Path(directory) / "wps-python-docx.docx"
            result = exporter.export_docx(WPS_REPORT, path)
            self.assertEqual(result["format"], "docx")
            self.assert_portable_docx(path)
            self.save_evidence(path)

    def test_standard_library_fallback_is_portable_ooxml(self) -> None:
        """The fallback used on a minimal Mac install remains openable OOXML."""
        with tempfile.TemporaryDirectory(prefix="workbench-wps-fallback-") as directory:
            path = Path(directory) / "wps-fallback.docx"
            with patch.object(exporter, "Document", None), patch.object(exporter, "Pt", None):
                result = exporter.export_docx(WPS_REPORT, path)
            self.assertEqual(result["format"], "docx")
            self.assertTrue(any("OOXML" in warning for warning in result["warnings"]))
            self.assert_portable_docx(path)
            self.save_evidence(path)


if __name__ == "__main__":
    unittest.main()
