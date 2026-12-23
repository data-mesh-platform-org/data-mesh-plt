"""Finds which deleted domains can leave the stack, and what keeps the others.

A domain whose bronze, silver and gold schemas are empty, and whose principal owns
nothing else, is removed. One with data in them, or whose principal still owns another
schema or a job, stays: removing it would leave its data without an owner, and its jobs
would fail. Only domains the platform lists as deleted are looked at.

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
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

# (path, parameters) to the parsed answer.
Get = Callable[[str, dict[str, Any]], dict[str, Any]]

_UC = "/api/2.1/unity-catalog"
_JOBS = "/api/2.2/jobs"
# Databricks' own catalogs, where no principal creates anything.
_NOT_OURS = ("SYSTEM_CATALOG", "INTERNAL_CATALOG", "DELTASHARING_CATALOG")
# What a schema can hold: the list's path, and its key in the answer.
_CONTENTS = {
    "table": ("tables", "tables"),
    "volume": ("volumes", "volumes"),
    "function": ("functions", "functions"),
    "model": ("models", "registered_models"),
}


def _created(state: dict, resource_type: str) -> list[dict]:
    resources = state.get("values", {}).get("root_module", {}).get("resources", [])
    return [
        r for r in resources if r["type"] == resource_type and r["name"] == "domain"
    ]


def principals(state: dict) -> dict[str, str]:
    """Domain id to the client id of its principal, as this stack created them."""
    return {
        r["index"]: r["values"]["application_id"]
        for r in _created(state, "databricks_service_principal")
    }


def layer_schemas(state: dict) -> dict[str, str]:
    """Full name of each bronze, silver and gold schema this stack created to its
    domain's id."""
    return {
        f"{r['values']['catalog_name']}.{r['values']['name']}": r["index"].split("/")[0]
        for r in _created(state, "databricks_schema")
    }


def _items(get: Get, path: str, key: str, **params: Any) -> Iterator[dict]:
    while True:
        page = get(path, params)
        yield from page.get(key) or []
        token = page.get("next_page_token")
        if not token:
            return
        params = {**params, "page_token": token}


def _contents(schema: str, get: Get) -> str:
    """What is in a schema, as "3 tables, 1 volume"; empty when nothing is. Counts
    only: the workflow's log is public."""
    catalog, name = schema.split(".")
    found = Counter[str]()
    for kind, (path, key) in _CONTENTS.items():
        for item in _items(
            get,
            f"{_UC}/{path}",
            key,
            catalog_name=catalog,
            schema_name=name,
            # Lists what this identity has no privilege on too.
            include_browse="true",
        ):
            found["view" if "VIEW" in item.get("table_type", "") else kind] += 1
    return ", ".join(
        f"{found[kind]} {kind}{'s' if found[kind] > 1 else ''}"
        for kind in ("table", "view", "volume", "function", "model")
        if found[kind]
    )


def holdings(
    owners: dict[str, str], layers: dict[str, str], get: Get
) -> dict[str, list[str]]:
    """What keeps each domain: what is in its layer schemas, whoever owns them, and
    the other schemas its principal owns and the jobs it created or runs. `owners`
    takes a principal's client id to its domain's id, `layers` a schema's full name."""
    held: defaultdict[str, list[str]] = defaultdict(list)
    for catalog in _items(get, f"{_UC}/catalogs", "catalogs"):
        if catalog.get("catalog_type") in _NOT_OURS:
            continue
        for schema in _items(
            get, f"{_UC}/schemas", "schemas", catalog_name=catalog["name"]
        ):
            name = schema["full_name"]
            if name in layers:
                if contents := _contents(name, get):
                    held[layers[name]].append(f"schema {name} ({contents})")
            elif schema.get("owner") in owners:
                held[owners[schema["owner"]]].append(f"schema {name}")
    for listed in _items(get, f"{_JOBS}/list", "jobs"):
        # The list leaves out who a job runs as.
        job = get(f"{_JOBS}/get", {"job_id": listed["job_id"]})
        line = f"job {job['job_id']} {job.get('settings', {}).get('name', '')}".strip()
        for client in {job.get("creator_user_name"), job.get("run_as_user_name")}:
            if client in owners:
                held[owners[client]].append(line)
    return dict(held)


def removals(domains: list[dict], state: dict, get: Get) -> dict[str, dict]:
    """Deleted domain id to its report. One with nothing in the state never had a
    principal, or lost it in a run whose report was lost: it is cleared."""
    # A platform older than this script marks nothing, so nothing is removed.
    removed = [d["id"] for d in domains if d.get("removed")]
    owners = {client: d for d, client in principals(state).items() if d in removed}
    layers = {name: d for name, d in layer_schemas(state).items() if d in removed}
    held = holdings(owners, layers, get) if owners or layers else {}
    return {d: {"cleared": d not in held, "holds": held.get(d, [])} for d in removed}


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
