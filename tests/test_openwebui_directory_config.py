"""Safety checks for the Open WebUI LDAP and SCIM configuration template."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
INTEGRATIONS = ROOT / "integrations"
if str(INTEGRATIONS) not in sys.path:
    sys.path.insert(0, str(INTEGRATIONS))

from validate_directory_config import validate_directory_config  # noqa: E402


class OpenWebUIDirectoryConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.template = (ROOT / "integrations" / "openwebui.directory.env.example").read_text(encoding="utf-8")

    def test_template_keeps_both_directory_providers_disabled_by_default(self) -> None:
        self.assertIn("ENABLE_LDAP=false", self.template)
        self.assertIn("ENABLE_SCIM=false", self.template)
        self.assertIn("LDAP_VALIDATE_CERT=true", self.template)
        self.assertIn("ENABLE_LDAP_GROUP_CREATION=false", self.template)
        self.assertIn("LDAP_CIPHERS=DEFAULT@SECLEVEL=2", self.template)
        self.assertNotIn("LDAP_CIPHERS=ALL", self.template)

    def test_template_requires_secret_manager_placeholders(self) -> None:
        self.assertIn("LDAP_APP_PASSWORD=replace-with-secret-manager-reference", self.template)
        self.assertIn("SCIM_TOKEN=replace-with-secret-manager-reference", self.template)
        self.assertIn("LDAP_CA_CERT_FILE=/run/secrets/enterprise-ldap-ca.pem", self.template)
        self.assertNotIn("password123", self.template.lower())
        self.assertNotIn("token123", self.template.lower())

    def test_validator_rejects_both_providers_and_insecure_ldap(self) -> None:
        values = {
            "ENABLE_LDAP": "true",
            "ENABLE_SCIM": "true",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
        }
        errors = validate_directory_config(values)
        self.assertIn("ENABLE_LDAP and ENABLE_SCIM cannot both be enabled", errors)

        values.update({
            "ENABLE_SCIM": "false",
            "LDAP_SERVER_HOST": "ldap.corp.test",
            "LDAP_SERVER_PORT": "636",
            "LDAP_SEARCH_BASE": "ou=people,dc=corp,dc=test",
            "LDAP_APP_DN": "cn=workbench,ou=svc,dc=corp,dc=test",
            "LDAP_APP_PASSWORD": "replace-with-secret-manager-reference",
            "LDAP_ATTRIBUTE_FOR_GROUPS": "memberOf",
            "LDAP_USE_TLS": "false",
            "LDAP_VALIDATE_CERT": "false",
            "LDAP_CA_CERT_FILE": "/run/secrets/ldap-ca.pem",
            "LDAP_CIPHERS": "ALL",
        })
        errors = validate_directory_config(values)
        self.assertIn("LDAP_USE_TLS must be true", errors)
        self.assertIn("LDAP_VALIDATE_CERT must be true", errors)
        self.assertIn("LDAP_CIPHERS=ALL is not allowed", errors)
        self.assertTrue(any("LDAP_APP_PASSWORD" in item for item in errors))

        values["LDAP_USE_TLS"] = "true"
        values["LDAP_VALIDATE_CERT"] = "true"
        values["ENABLE_LDAP_GROUP_MANAGEMENT"] = "false"
        values["LDAP_CIPHERS"] = "DEFAULT@SECLEVEL=2"
        errors = validate_directory_config(values)
        self.assertIn("ENABLE_LDAP_GROUP_MANAGEMENT must be true", errors)

    def test_validator_accepts_complete_ldap_or_scim_configuration(self) -> None:
        ldap = {
            "ENABLE_LDAP": "true",
            "ENABLE_SCIM": "false",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
            "LDAP_SERVER_HOST": "ldap.corp.test",
            "LDAP_SERVER_PORT": "636",
            "LDAP_SEARCH_BASE": "ou=people,dc=corp,dc=test",
            "LDAP_APP_DN": "cn=workbench,ou=svc,dc=corp,dc=test",
            "LDAP_APP_PASSWORD": "runtime-secret",
            "LDAP_ATTRIBUTE_FOR_GROUPS": "memberOf",
            "LDAP_USE_TLS": "true",
            "LDAP_VALIDATE_CERT": "true",
            "LDAP_CA_CERT_FILE": "/run/secrets/ldap-ca.pem",
            "LDAP_CIPHERS": "DEFAULT@SECLEVEL=2",
            "ENABLE_LDAP_GROUP_MANAGEMENT": "true",
            "ENABLE_LDAP_GROUP_CREATION": "false",
        }
        self.assertEqual(validate_directory_config(ldap), [])

        scim = {
            "ENABLE_LDAP": "false",
            "ENABLE_SCIM": "true",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
            "SCIM_AUTH_PROVIDER": "enterprise-oidc",
            "SCIM_TOKEN": "runtime-scim-token",
        }
        self.assertEqual(validate_directory_config(scim), [])
        self.assertEqual(validate_directory_config({"OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench"}, allow_none=True), [])


if __name__ == "__main__":
    unittest.main()
