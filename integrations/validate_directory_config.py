"""Validate an Open WebUI LDAP or SCIM deployment environment.

The validator reads only configuration names and never prints secret values.
Use ``--allow-none`` for a checked-in template that intentionally keeps both
providers disabled. A target deployment must select exactly one provider.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Mapping


PLACEHOLDER_MARKERS = ("replace-with-", "example.com", "changeme", "placeholder")


def _enabled(values: Mapping[str, str], key: str) -> bool:
    return values.get(key, "").strip().lower() in {"1", "true", "yes", "on"}


def _placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return not lowered or any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def validate_directory_config(values: Mapping[str, str], *, allow_none: bool = False) -> list[str]:
    errors: list[str] = []
    ldap_enabled = _enabled(values, "ENABLE_LDAP")
    scim_enabled = _enabled(values, "ENABLE_SCIM")

    if ldap_enabled and scim_enabled:
        errors.append("ENABLE_LDAP and ENABLE_SCIM cannot both be enabled")
    elif not ldap_enabled and not scim_enabled and not allow_none:
        errors.append("enable exactly one directory provider")

    group_name = values.get("OPENWEBUI_DIRECTORY_GROUP_NAME", "").strip()
    if not group_name or group_name == "*":
        errors.append("OPENWEBUI_DIRECTORY_GROUP_NAME must be a specific group name")

    if ldap_enabled:
        required = (
            "LDAP_SERVER_HOST",
            "LDAP_SERVER_PORT",
            "LDAP_SEARCH_BASE",
            "LDAP_APP_DN",
            "LDAP_APP_PASSWORD",
            "LDAP_ATTRIBUTE_FOR_GROUPS",
        )
        for key in required:
            if _placeholder(values.get(key, "")):
                errors.append(f"{key} must be supplied by the deployment secret/config manager")
        try:
            port = int(values.get("LDAP_SERVER_PORT", ""))
            if not 1 <= port <= 65535:
                errors.append("LDAP_SERVER_PORT must be between 1 and 65535")
        except ValueError:
            errors.append("LDAP_SERVER_PORT must be an integer")
        if not _enabled(values, "LDAP_USE_TLS"):
            errors.append("LDAP_USE_TLS must be true")
        if not _enabled(values, "LDAP_VALIDATE_CERT"):
            errors.append("LDAP_VALIDATE_CERT must be true")
        if not _enabled(values, "ENABLE_LDAP_GROUP_MANAGEMENT"):
            errors.append("ENABLE_LDAP_GROUP_MANAGEMENT must be true")
        if _placeholder(values.get("LDAP_CA_CERT_FILE", "")):
            errors.append("LDAP_CA_CERT_FILE must point to a mounted CA file")
        if _enabled(values, "ENABLE_LDAP_GROUP_CREATION"):
            errors.append("ENABLE_LDAP_GROUP_CREATION must remain false")
        if values.get("LDAP_CIPHERS", "").strip().upper() == "ALL":
            errors.append("LDAP_CIPHERS=ALL is not allowed")

    if scim_enabled:
        for key in ("SCIM_AUTH_PROVIDER", "SCIM_TOKEN"):
            if _placeholder(values.get(key, "")):
                errors.append(f"{key} must be injected by the deployment secret/config manager")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="environment file to validate")
    parser.add_argument("--allow-none", action="store_true", help="allow both providers to remain disabled")
    args = parser.parse_args(argv)
    values = _parse_env_file(args.env_file) if args.env_file else dict(os.environ)
    errors = validate_directory_config(values, allow_none=args.allow_none)
    result = {"ok": not errors, "errors": errors}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
