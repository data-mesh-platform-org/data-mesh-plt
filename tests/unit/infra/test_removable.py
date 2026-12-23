"""What a deleted domain's principal still owns decides whether the identity
workflow removes it."""

import sys
from pathlib import Path

import pytest

STACK = Path(__file__).parents[3] / "infra/terraform/domain_identities"
sys.path.insert(0, str(STACK))

from removable import holdings, principals, removals  # noqa: E402

CLEARED = {"cleared": True, "holds": []}


def _state(**clients: str) -> dict:
    """`terraform show -json` of the stack with one principal per domain."""
    resources = [
        {
            "address": f'databricks_service_principal.domain["{domain}"]',
            "type": "databricks_service_principal",
            "name": "domain",
            "index": domain,
            "values": {"application_id": client},
        }
        for domain, client in clients.items()
    ]
    member = {
        "type": "databricks_group_member",
        "name": "domain",
        "index": "d1",
        "values": {"member_id": "1"},
    }
    return {"values": {"root_module": {"resources": [*resources, member]}}}


class Workspace:
    """The workspace's REST API, one item per page."""

    def __init__(self, schemas=(), jobs=(), catalogs=(("dev", "MANAGED_CATALOG"),)):
        self.calls: list[str] = []
        self._catalogs = [{"name": n, "catalog_type": t} for n, t in catalogs]
        self._schemas = [{"full_name": name, "owner": owner} for name, owner in schemas]
        self._jobs = {
            job_id: {
                "job_id": job_id,
                "creator_user_name": creator,
                "run_as_user_name": run_as,
                "settings": {"name": f"job-{job_id}"},
            }
            for job_id, creator, run_as in jobs
        }

    def __call__(self, path: str, params: dict) -> dict:
        self.calls.append(path)
        if path.endswith("/catalogs"):
            return self._page("catalogs", self._catalogs, params)
        if path.endswith("/schemas"):
            of_catalog = [
                s
                for s in self._schemas
                if s["full_name"].split(".")[0] == params["catalog_name"]
            ]
            return self._page("schemas", of_catalog, params)
        if path.endswith("/jobs/list"):
            # The list does not say who a job runs as.
            listed = [
                {k: v for k, v in job.items() if k != "run_as_user_name"}
                for job in self._jobs.values()
            ]
            return self._page("jobs", listed, params)
        if path.endswith("/jobs/get"):
            return self._jobs[params["job_id"]]
        raise AssertionError(path)

    @staticmethod
    def _page(key: str, items: list[dict], params: dict) -> dict:
        at = int(params.get("page_token") or 0)
        page = {key: items[at : at + 1]}
        if at + 1 < len(items):
            page["next_page_token"] = str(at + 1)
        return page


def _domain(domain_id: str, removed: bool = True) -> dict:
    return {"id": domain_id, "slug": domain_id, "removed": removed}


def test_principals_are_read_from_the_state():
    assert principals(_state(d1="app-1", d2="app-2")) == {"d1": "app-1", "d2": "app-2"}
    assert principals({"format_version": "1.0"}) == {}


def test_a_principal_that_owns_nothing_is_cleared():
    workspace = Workspace(
        schemas=[("dev.other", "app-2")], jobs=[(1, "app-2", "app-2")]
    )
    assert removals([_domain("d1")], _state(d1="app-1"), workspace) == {"d1": CLEARED}


def test_a_schema_it_owns_holds_it():
    workspace = Workspace(schemas=[("dev.risco_x", "app-1")])
    assert removals([_domain("d1")], _state(d1="app-1"), workspace) == {
        "d1": {"cleared": False, "holds": ["schema dev.risco_x"]}
    }


@pytest.mark.parametrize(
    ("creator", "run_as"), [("app-1", "app-2"), ("ana@example.com", "app-1")]
)
def test_a_job_it_created_or_runs_holds_it(creator, run_as):
    workspace = Workspace(jobs=[(7, creator, run_as)])
    assert holdings({"app-1"}, workspace) == {"app-1": ["job 7 job-7"]}


def test_one_held_domain_does_not_hold_the_other():
    found = removals(
        [_domain("d1"), _domain("d2"), _domain("d3", removed=False)],
        _state(d1="app-1", d2="app-2", d3="app-3"),
        Workspace(schemas=[("dev.a", "app-1"), ("dev.c", "app-3")]),
    )
    assert found == {"d1": {"cleared": False, "holds": ["schema dev.a"]}, "d2": CLEARED}


def test_every_list_is_read_to_its_last_page():
    workspace = Workspace(
        catalogs=[("dev", "MANAGED_CATALOG"), ("pre", "MANAGED_CATALOG")],
        schemas=[
            ("dev.a", "x"),
            ("dev.b", "app-1"),
            ("pre.a", "x"),
            ("pre.b", "app-1"),
        ],
        jobs=[(1, "x", "x"), (2, "app-1", "app-1")],
    )
    assert holdings({"app-1"}, workspace) == {
        "app-1": ["schema dev.b", "schema pre.b", "job 2 job-2"]
    }


def test_system_catalogs_are_not_read():
    workspace = Workspace(
        catalogs=[("system", "SYSTEM_CATALOG"), ("dev", "MANAGED_CATALOG")],
        schemas=[("system.access", "app-1")],
    )
    assert holdings({"app-1"}, workspace) == {"app-1": []}


def test_a_domain_deleted_before_it_had_a_principal_is_cleared():
    workspace = Workspace(schemas=[("dev.risco_x", "app-9")])
    assert removals([_domain("d1")], _state(d9="app-9"), workspace) == {"d1": CLEARED}
    assert workspace.calls == []


@pytest.mark.parametrize(
    "domains", [[], [_domain("d1", removed=False)], [{"id": "d1", "slug": "d1"}]]
)
def test_nothing_is_removed_or_read_without_a_recorded_deletion(domains):
    # The last case is a platform that does not say which domains were deleted.
    workspace = Workspace()
    assert removals(domains, _state(d1="app-1"), workspace) == {}
    assert workspace.calls == []


def test_an_api_error_is_not_read_as_owning_nothing():
    def broken(path, params):
        raise OSError("403")

    with pytest.raises(OSError, match="403"):
        removals([_domain("d1")], _state(d1="app-1"), broken)
