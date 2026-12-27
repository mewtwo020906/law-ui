"""Contract tests for the directory-group Open WebUI acceptance fixture."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class OpenWebUIDirectoryGroupTests(unittest.TestCase):
    def test_fixture_uses_group_read_grant_and_has_an_outsider(self) -> None:
        fixture = json.loads((ROOT / "tests" / "fixtures" / "openwebui_directory_group.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["expected_grant"], {"principal_type": "group", "permission": "read"})
        self.assertGreaterEqual(len(fixture["members"]), 2)
        self.assertNotIn(fixture["unauthorized_member"], fixture["members"])

    def test_provisioning_script_does_not_embed_local_user_ids(self) -> None:
        source = (ROOT / "integrations" / "openwebui_group_provision.py").read_text(encoding="utf-8")
        self.assertNotIn("d9402abd-65bc-41ed-b029-b5dba5c2a706", source)
        self.assertNotIn("3d91c42a-93f1-4117-a1bb-710261e66453", source)
        self.assertIn('"principal_type": "group"', source)
        self.assertIn("--check-only", source)
        self.assertIn("if not check_only", source)


if __name__ == "__main__":
    unittest.main()
