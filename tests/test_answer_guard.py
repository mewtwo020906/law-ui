"""Unit tests for grounded answer metadata and unsupported-fact blocking."""

from __future__ import annotations

import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from answer_guard import build_answer_metadata, validate_external_facts  # noqa: E402


class AnswerGuardTests(unittest.TestCase):
    def test_external_amount_absent_from_source_is_blocked(self) -> None:
        result = validate_external_facts(
            "The amount is 999999 \u5143.",
            "The source records 100000 \u5143.",
            "What amount is recorded?",
        )
        self.assertFalse(result["ok"])
        self.assertIn("999999", result["missing"][0])

    def test_external_fact_present_in_source_passes(self) -> None:
        result = validate_external_facts(
            "The amount is 100000 \u5143.",
            "The source records 100000 \u5143.",
            "What amount is recorded?",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing"], [])

    def test_external_dates_case_numbers_versions_and_entities_are_grounded(self) -> None:
        source = "Acme Corporation filed (2024)ABC123 on 2024-06-28 under the 2024 edition."
        result = validate_external_facts(source, source, "What does the source say?")
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing"], [])

    def test_claims_bind_numeric_and_passage_citations(self) -> None:
        citations = [
            {"passage_id": "p-1", "title": "Source", "text": "A supported fact", "location": "p1"},
        ]
        metadata = build_answer_metadata(
            question="What is the supported fact?",
            answer="The supported fact is recorded [1].",
            citations=citations,
            local_answer="The supported fact is recorded [1].",
        )
        self.assertEqual(metadata["citation_status"], "bound")
        self.assertEqual(metadata["claims"][0]["status"], "bound")
        self.assertEqual(metadata["claims"][0]["citation_ids"], ["p-1"])
        self.assertEqual(metadata["guard_status"], "passed")

    def test_external_answer_without_sources_still_blocks_new_amount(self) -> None:
        metadata = build_answer_metadata(
            question="What should be checked?",
            answer="The amount is 999999 yuan.",
            citations=[], external_materials=[], model_call_status="success",
        )
        self.assertEqual(metadata["guard_status"], "blocked")
        self.assertIn("999999", metadata["guard"]["missing"][0])

    def test_external_answer_without_citations_is_pending(self) -> None:
        metadata = build_answer_metadata(
            question="Summarize the source.",
            answer="A plain summary without a citation.",
            citations=[{"passage_id": "p-1", "title": "Source", "text": "A plain summary", "location": "p1"}],
            external_materials=[{"passage_id": "p-1", "title": "Source", "excerpt": "A plain summary", "location": "p1"}],
            local_answer="A plain summary [1]",
        )
        self.assertEqual(metadata["citation_status"], "pending")
        self.assertIn("外部模型答案缺少可回查的引用", metadata["missing_data"])
        self.assertEqual(metadata["guard_status"], "passed")

    def test_counterarguments_are_structured_and_pending_without_direct_basis(self) -> None:
        metadata = build_answer_metadata(
            question="What should be checked?",
            answer="The source supports the initial position [1].",
            citations=[{"passage_id": "p-1", "title": "Source", "text": "Supporting fact", "location": "p1"}],
            local_answer="The source supports the initial position [1].",
        )
        counterarguments = metadata["sections"]["counterarguments"]
        self.assertTrue(counterarguments)
        self.assertEqual(counterarguments[0]["status"], "pending_review")
        self.assertEqual(counterarguments[0]["basis_type"], "supporting_only")
        self.assertEqual(counterarguments[0]["citation_ids"], ["p-1"])
        self.assertIn("counterarguments", metadata)


if __name__ == "__main__":
    unittest.main()
