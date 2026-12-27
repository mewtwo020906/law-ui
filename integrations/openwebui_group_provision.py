"""Bind the Workbench Pipe model to a synchronized Open WebUI directory group.

Run this inside the Open WebUI backend environment after LDAP or SCIM has
created the group and synchronized its members. The script deliberately reads
the group by name and never accepts a list of user IDs, so production access
does not depend on local test-account UUIDs.
"""

from __future__ import annotations

import asyncio
import json
import os

from open_webui.models.access_grants import AccessGrants
from open_webui.models.groups import Groups
from open_webui.models.models import Models


MODEL_ID = os.environ.get("OPENWEBUI_WORKBENCH_MODEL_ID", "law_workbench_case_aware.law-workbench")
GROUP_NAME = os.environ.get("OPENWEBUI_DIRECTORY_GROUP_NAME", "legal-research-workbench")


async def provision() -> dict[str, object]:
    model = await Models.get_model_by_id(MODEL_ID)
    if model is None:
        raise RuntimeError(f"Open WebUI model not found: {MODEL_ID}")

    group = await Groups.get_group_by_name(GROUP_NAME)
    if group is None:
        raise RuntimeError(
            f"Directory group not found: {GROUP_NAME}. Sync LDAP or SCIM groups before provisioning."
        )

    member_ids = await Groups.get_group_user_ids_by_id(group.id, include_inherited=True)
    if not member_ids:
        raise RuntimeError(f"Directory group has no synchronized members: {GROUP_NAME}")

    await AccessGrants.set_access_grants(
        "model",
        MODEL_ID,
        [{"principal_type": "group", "principal_id": group.id, "permission": "read"}],
    )
    return {
        "model_id": MODEL_ID,
        "group_id": group.id,
        "group_name": group.name,
        "member_count": len(member_ids),
        "grant": "group:read",
    }


def main() -> int:
    print(json.dumps(asyncio.run(provision()), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
