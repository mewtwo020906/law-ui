"""Safety checks for the Open WebUI LDAP and SCIM configuration template."""

from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class OpenWebUIDirectoryConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.template = (ROOT / "integrations" / "openwebui.directory.env.example").read_text(encoding="utf-8")

    def test_template_keeps_both_directory_providers_disabled_by_default(self) -> None:
        self.assertIn("ENABLE_LDAP=false", self.template)
        self.assertIn("ENABLE_SCIM=false", self.template)
        self.assertIn("LDAP_VALIDATE_CERT=true", self.template)
        self.assertIn("ENABLE_LDAP_GROUP_CREATION=false", self.template)

    def test_template_requires_secret_manager_placeholders(self) -> None:
        self.assertIn("LDAP_APP_PASSWORD=replace-with-secret-manager-reference", self.template)
        self.assertIn("SCIM_TOKEN=replace-with-secret-manager-reference", self.template)
        self.assertIn("LDAP_CA_CERT_FILE=/run/secrets/enterprise-ldap-ca.pem", self.template)
        self.assertNotIn("password123", self.template.lower())
        self.assertNotIn("token123", self.template.lower())


if __name__ == "__main__":
    unittest.main()
