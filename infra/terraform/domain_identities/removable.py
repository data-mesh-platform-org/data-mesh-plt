"""Finds which deleted domains' principals can go, and what keeps the others.

A principal that owns nothing is removed. One that still owns a schema or a job
stays: removing it would leave its data without an owner, and its jobs would fail.
Only domains the platform lists as deleted are looked at.

    python removable.py domains.json state.json

domains.json is the platform's GET /internal/domains; state.json is this stack's
`terraform show -json`. Prints, per deleted domain, the report the platform takes
once the plan is applied: {"<id>": {"cleared": true, "holds": []}}. Needs
DATABRICKS_HOST and DATABRICKS_TOKEN, of an identity that sees every schema and job.
Any API error fails the run: not knowing is not owning nothing. Standard library only.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

# (path, parameters) to the parsed answer.
Get = Callable[[str, dict[str, Any]], dict[str, Any]]

_UC = "/api/2.1/unity-catalog"
_JOBS = "/api/2.2/jobs"
# Databricks' own catalogs, where no principal creates anything.
_NOT_OURS = ("SYSTEM_CATALOG", "INTERNAL_CATALOG", "DELTASHARING_CATALOG")


def principals(state: dict) -> dict[str, str]:
    """Domain id to the client id of its principal, as this stack created them."""
    resources = state.get("values", {}).get("root_module", {}).get("resources", [])
    return {
        r["index"]: r["values"]["application_id"]
        for r in resources
        if r["type"] == "databricks_service_principal" and r["name"] == "domain"
    }


def _items(get: Get, path: str, key: str, **params: Any) -> Iterator[dict]:
    while True:
        page = get(path, params)
        yield from page.get(key) or []
        token = page.get("next_page_token")
        if not token:
            return
        params = {**params, "page_token": token}


def holdings(clients: set[str], get: Get) -> dict[str, list[str]]:
    """What each principal owns: its schemas, and the jobs it created or runs."""
    held: dict[str, list[str]] = {client: [] for client in clients}
    for catalog in _items(get, f"{_UC}/catalogs", "catalogs"):
        if catalog.get("catalog_type") in _NOT_OURS:
            continue
        for schema in _items(
            get, f"{_UC}/schemas", "schemas", catalog_name=catalog["name"]
        ):
            if schema.get("owner") in held:
                held[schema["owner"]].append(f"schema {schema['full_name']}")
    for listed in _items(get, f"{_JOBS}/list", "jobs"):
        # The list leaves out who a job runs as.
        job = get(f"{_JOBS}/get", {"job_id": listed["job_id"]})
        line = f"job {job['job_id']} {job.get('settings', {}).get('name', '')}".strip()
        for client in {job.get("creator_user_name"), job.get("run_as_user_name")}:
            if client in held:
                held[client].append(line)
    return held


def removals(domains: list[dict], state: dict, get: Get) -> dict[str, dict]:
    """Deleted domain id to its report. One whose principal is not in the state
    never had it, or lost it in a run whose report was lost: it is cleared."""
    created = principals(state)
    # A platform older than this script marks nothing, so nothing is removed.
    removed = {d["id"]: created.get(d["id"]) for d in domains if d.get("removed")}
    clients = {client for client in removed.values() if client}
    held = holdings(clients, get) if clients else {}
    return {
        domain_id: {
            "cleared": not held.get(client or ""),
            "holds": held.get(client or "", []),
        }
        for domain_id, client in removed.items()
    }


def _databricks(host: str, token: str) -> Get:
    def get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{host.rstrip('/')}{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(  # noqa: S310 - the workspace's https URL
            url, headers={"Authorization": f"Bearer {token}"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosec B310
            return json.load(response)

    return get


def main(domains_path: str, state_path: str) -> int:
    domains, state = (
        json.loads(Path(p).read_text(encoding="utf-8"))
        for p in (domains_path, state_path)
    )
    get = _databricks(os.environ["DATABRICKS_HOST"], os.environ["DATABRICKS_TOKEN"])
    print(json.dumps(removals(domains, state, get)))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
