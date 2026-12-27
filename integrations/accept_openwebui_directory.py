"""Preflight and live acceptance checks for an Open WebUI directory deployment.

The script is safe to run before real credentials are available. Configuration
mode validates LDAP/SCIM settings without printing secrets. Live mode checks the
SCIM group endpoint when a token is supplied and verifies the Workbench case
lists for two directory users through the trusted proxy contract.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from urllib import error, parse, request

try:
    from validate_directory_config import validate_directory_config as _validate_directory_config
except ImportError:  # pragma: no cover - direct execution from another cwd
    from integrations.validate_directory_config import validate_directory_config as _validate_directory_config


TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off", ""}
PLACEHOLDER_MARKERS = ("replace-with", "example.com", "change-me")


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def merged_environment(env_file: Path | None) -> dict[str, str]:
    values = load_env_file(env_file) if env_file else {}
    values.update(os.environ)
    return values


def parse_bool(value: str | None) -> bool:
    normalized = (value or "").strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    raise ValueError(f"invalid boolean value: {value!r}")


def is_placeholder(value: str | None) -> bool:
    normalized = (value or "").strip().lower()
    return not normalized or any(marker in normalized for marker in PLACEHOLDER_MARKERS)


def validate_directory_config(
    values: dict[str, str], *, check_files: bool = False, require_provider: bool = False
) -> list[str]:
    errors = _validate_directory_config(values, allow_none=not require_provider)
    if check_files and parse_bool(values.get("ENABLE_LDAP")):
        ca_file = values.get("LDAP_CA_CERT_FILE", "")
        if ca_file and not is_placeholder(ca_file) and not Path(ca_file).is_file():
            errors.append(f"LDAP CA file does not exist: {ca_file}")
    return errors


def http_json(url: str, headers: dict[str, str], *, timeout: float = 10) -> tuple[int, dict]:
    req = request.Request(url, headers=headers, method="GET")
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": raw[:500]}
        return exc.code, payload


def check_scim_group(values: dict[str, str], group_name: str) -> dict[str, object]:
    base_url = values.get("OPENWEBUI_BASE_URL", "").rstrip("/")
    token = values.get("SCIM_TOKEN", "")
    if is_placeholder(base_url) or is_placeholder(token):
        return {"ok": False, "error": "OPENWEBUI_BASE_URL and SCIM_TOKEN are required for SCIM check"}
    query = parse.urlencode({"filter": f'displayName eq "{group_name}"'})
    status, payload = http_json(
        f"{base_url}/api/v1/scim/v2/Groups?{query}",
        {"Authorization": f"Bearer {token}", "Accept": "application/scim+json"},
    )
    resources = payload.get("Resources", []) if isinstance(payload, dict) else []
    return {
        "ok": status == 200 and bool(resources),
        "status": status,
        "group_count": len(resources),
    }


def check_workbench_cases(
    values: dict[str, str], *, user_id: str, user_email: str, case_id: str, forbidden_case_id: str
) -> dict[str, object]:
    base_url = values.get("WORKBENCH_BASE_URL", "").rstrip("/")
    token = values.get("WORKBENCH_OPENWEBUI_TOKEN", "")
    if is_placeholder(base_url) or is_placeholder(token):
        return {"ok": False, "error": "WORKBENCH_BASE_URL and WORKBENCH_OPENWEBUI_TOKEN are required"}
    status, payload = http_json(
        f"{base_url}/openwebui/v1/cases",
        {
            "Authorization": f"Bearer {token}",
            "X-OpenWebUI-User-ID": user_id,
            "X-OpenWebUI-User-Email": user_email,
            "X-OpenWebUI-User-Role": "user",
        },
    )
    case_ids = {item.get("id") for item in payload.get("cases", []) if isinstance(item, dict)}
    return {
        "ok": status == 200 and case_id in case_ids and forbidden_case_id not in case_ids,
        "status": status,
        "case_visible": case_id in case_ids,
        "forbidden_case_visible": forbidden_case_id in case_ids,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--platform", choices=("windows", "macos"), required=True)
    parser.add_argument("--check-files", action="store_true")
    parser.add_argument(
        "--require-provider",
        action="store_true",
        help="require exactly one LDAP or SCIM provider instead of allowing the disabled template",
    )
    parser.add_argument("--check-scim", action="store_true")
    parser.add_argument("--user-id")
    parser.add_argument("--user-email")
    parser.add_argument("--case-id")
    parser.add_argument("--forbidden-case-id")
    parser.add_argument("--record", type=Path)
    args = parser.parse_args(argv)

    values = merged_environment(args.env_file)
    group_name = values.get("OPENWEBUI_DIRECTORY_GROUP_NAME", "")
    checks: dict[str, object] = {
        "config_errors": validate_directory_config(
            values,
            check_files=args.check_files,
            require_provider=args.require_provider,
        )
    }
    if args.check_scim:
        checks["scim_group"] = check_scim_group(values, group_name)
    if all((args.user_id, args.user_email, args.case_id, args.forbidden_case_id)):
        checks["workbench_cases"] = check_workbench_cases(
            values,
            user_id=args.user_id,
            user_email=args.user_email,
            case_id=args.case_id,
            forbidden_case_id=args.forbidden_case_id,
        )
    checks["ok"] = not checks["config_errors"] and all(
        value.get("ok", False) for key, value in checks.items() if key != "config_errors" and isinstance(value, dict)
    )
    result = {
        "platform": args.platform,
        "group_name": group_name,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        **checks,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.record:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
