"""Tests for the safe LDAP/SCIM and cross-platform acceptance script."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
INTEGRATIONS = ROOT / "integrations"
if str(INTEGRATIONS) not in sys.path:
    sys.path.insert(0, str(INTEGRATIONS))

import accept_openwebui_directory as acceptance  # noqa: E402


class DirectoryAcceptanceScriptTests(unittest.TestCase):
    def test_default_template_keeps_both_providers_disabled(self) -> None:
        values = acceptance.load_env_file(INTEGRATIONS / "openwebui.directory.env.example")
        self.assertEqual(acceptance.validate_directory_config(values), [])
        self.assertTrue(acceptance.validate_directory_config(values, require_provider=True))
        self.assertFalse(acceptance.parse_bool(values["ENABLE_LDAP"]))
        self.assertFalse(acceptance.parse_bool(values["ENABLE_SCIM"]))

    def test_provider_modes_are_mutually_exclusive(self) -> None:
        values = {
            "ENABLE_LDAP": "true",
            "ENABLE_SCIM": "true",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
        }
        errors = acceptance.validate_directory_config(values)
        self.assertTrue(any("cannot both be enabled" in item for item in errors))

    def test_ldap_requires_tls_and_ca_file(self) -> None:
        values = {
            "ENABLE_LDAP": "true",
            "ENABLE_SCIM": "false",
            "LDAP_SERVER_HOST": "ldap.internal",
            "LDAP_SERVER_PORT": "636",
            "LDAP_SEARCH_BASE": "ou=people,dc=example,dc=com",
            "LDAP_APP_DN": "cn=svc,dc=example,dc=com",
            "LDAP_APP_PASSWORD": "secret-from-manager",
            "LDAP_ATTRIBUTE_FOR_GROUPS": "memberOf",
            "LDAP_USE_TLS": "false",
            "LDAP_VALIDATE_CERT": "false",
            "LDAP_CA_CERT_FILE": "/missing/ca.pem",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
        }
        errors = acceptance.validate_directory_config(values)
        self.assertTrue(any("LDAP_USE_TLS" in item for item in errors))
        self.assertTrue(any("LDAP_VALIDATE_CERT" in item for item in errors))

    def test_scim_requires_token_and_provider(self) -> None:
        values = {
            "ENABLE_LDAP": "false",
            "ENABLE_SCIM": "true",
            "SCIM_AUTH_PROVIDER": "replace-with-oauth-provider-name",
            "SCIM_TOKEN": "replace-with-secret-manager-reference",
            "OPENWEBUI_DIRECTORY_GROUP_NAME": "legal-research-workbench",
        }
        errors = acceptance.validate_directory_config(values)
        self.assertTrue(any("SCIM_AUTH_PROVIDER" in item for item in errors))
        self.assertTrue(any("SCIM_TOKEN" in item for item in errors))

    def test_live_case_check_uses_explicit_identity_headers(self) -> None:
        values = {
            "WORKBENCH_BASE_URL": "http://127.0.0.1:8765",
            "WORKBENCH_OPENWEBUI_TOKEN": "shared-token",
        }
        with patch.object(acceptance, "http_json", return_value=(200, {"cases": [{"id": "case-a"}]})) as call:
            result = acceptance.check_workbench_cases(
                values,
                user_id="directory-user-a",
                user_email="a@example.test",
                case_id="case-a",
                forbidden_case_id="case-b",
            )
        self.assertTrue(result["ok"])
        headers = call.call_args.args[1]
        self.assertEqual(headers["X-OpenWebUI-User-ID"], "directory-user-a")
        self.assertNotIn("X-Forwarded-User", headers)


if __name__ == "__main__":
    unittest.main()
