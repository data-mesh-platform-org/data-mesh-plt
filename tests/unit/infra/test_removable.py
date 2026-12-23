"""What a deleted domain's principal still owns, and what its schemas still hold,
decide whether the identity workflow removes them."""

import sys
from pathlib import Path

import pytest

STACK = Path(__file__).parents[3] / "infra/terraform/domain_identities"
sys.path.insert(0, str(STACK))

from removable import holdings, layer_schemas, principals, removals  # noqa: E402

CLEARED = {"cleared": True, "holds": []}


def _state(schemas: tuple[tuple[str, str, str], ...] = (), **clients: str) -> dict:
    """`terraform show -json` of the stack with one principal per domain, and the
    layer schemas given as (domain, catalog, name)."""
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
    layers = [
        {
            "type": "databricks_schema",
            "name": "domain",
            "index": f"{domain}/{catalog}/{name}",
            "values": {"catalog_name": catalog, "name": name},
        }
        for domain, catalog, name in schemas
    ]
    return {"values": {"root_module": {"resources": [*resources, member, *layers]}}}


def _layers(domain: str) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (domain, catalog, f"{letter}_{domain}")
        for catalog in ("dev", "pre", "pro")
        for letter in "bsg"
    )


class Workspace:
    """The workspace's REST API, one item per page."""

    def __init__(
        self,
        schemas=(),
        jobs=(),
        catalogs=(("dev", "MANAGED_CATALOG"),),
        contents=(),
    ):
        self.calls: list[str] = []
        # (full schema name, kind of content, item)
        self._contents = contents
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
        if path.rsplit("/", 1)[1] in ("tables", "volumes", "functions", "models"):
            kind = path.rsplit("/", 1)[1]
            schema = f"{params['catalog_name']}.{params['schema_name']}"
            assert schema in {s["full_name"] for s in self._schemas}, "404"
            # Without it, what the caller has no privilege on is left out.
            assert params["include_browse"] == "true"
            items = [i for s, k, i in self._contents if (s, k) == (schema, kind)]
            key = "registered_models" if kind == "models" else kind
            return self._page(key, items, params)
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
    assert holdings({"app-1": "d1"}, {}, workspace) == {"d1": ["job 7 job-7"]}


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
    assert holdings({"app-1": "d1"}, {}, workspace) == {
        "d1": ["schema dev.b", "schema pre.b", "job 2 job-2"]
    }


def test_system_catalogs_are_not_read():
    workspace = Workspace(
        catalogs=[("system", "SYSTEM_CATALOG"), ("dev", "MANAGED_CATALOG")],
        schemas=[("system.access", "app-1")],
    )
    assert holdings({"app-1": "d1"}, {}, workspace) == {}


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


# --- the domain's own bronze, silver and gold schemas ---------------------------

CATALOGS = [(name, "MANAGED_CATALOG") for name in ("dev", "pre", "pro")]
TABLE = {"table_type": "MANAGED"}


def _workspace(*domains: str, extra=(), missing=(), contents=()) -> Workspace:
    """The layer schemas as the stack makes them: the principal owns those in dev."""
    schemas = [
        (f"{catalog}.{name}", f"app-{domain}" if catalog == "dev" else "admin")
        for domain in domains
        for _, catalog, name in _layers(domain)
        if f"{catalog}.{name}" not in missing
    ]
    return Workspace(
        schemas=[*schemas, *extra], catalogs=CATALOGS, contents=list(contents)
    )


def _removals_of_d1(workspace: Workspace) -> dict:
    return removals([_domain("d1")], _state(_layers("d1"), d1="app-d1"), workspace)


def test_layer_schemas_are_read_from_the_state():
    state = _state((("d1", "dev", "g_riscos"), ("d2", "pro", "b_vendas")), d1="app-1")
    assert layer_schemas(state) == {"dev.g_riscos": "d1", "pro.b_vendas": "d2"}
    assert layer_schemas({"format_version": "1.0"}) == {}


def test_empty_layers_hold_nobody():
    assert _removals_of_d1(_workspace("d1")) == {"d1": CLEARED}


@pytest.mark.parametrize(
    ("contents", "held"),
    [
        ([("dev.g_d1", "tables", TABLE)] * 3, "schema dev.g_d1 (3 tables)"),
        ([("dev.b_d1", "volumes", {})], "schema dev.b_d1 (1 volume)"),
        # The principal owns nothing in pre and pro, and the data is still the domain's.
        ([("pre.g_d1", "tables", TABLE)], "schema pre.g_d1 (1 table)"),
        (
            [
                ("dev.s_d1", "models", {}),
                ("dev.s_d1", "functions", {}),
                ("dev.s_d1", "volumes", {}),
                ("dev.s_d1", "tables", {"table_type": "MATERIALIZED_VIEW"}),
                ("dev.s_d1", "tables", {"table_type": "VIEW"}),
                ("dev.s_d1", "tables", TABLE),
            ],
            "schema dev.s_d1 (1 table, 2 views, 1 volume, 1 function, 1 model)",
        ),
    ],
)
def test_a_layer_with_something_in_it_holds_the_domain(contents, held):
    found = _removals_of_d1(_workspace("d1", contents=contents))
    assert found == {"d1": {"cleared": False, "holds": [held]}}


def test_a_products_own_schema_holds_the_domain_even_when_empty():
    workspace = _workspace("d1", extra=[("dev.d1_x", "app-d1")])
    assert _removals_of_d1(workspace) == {
        "d1": {"cleared": False, "holds": ["schema dev.d1_x"]}
    }


def test_a_layer_dropped_by_hand_is_skipped():
    """Listing what is in it would fail every run."""
    workspace = _workspace("d1", missing=["dev.s_d1"])
    assert _removals_of_d1(workspace) == {"d1": CLEARED}


def test_a_full_layer_holds_only_its_own_domain():
    found = removals(
        [_domain("d1"), _domain("d2"), _domain("d3", removed=False)],
        _state(
            (*_layers("d1"), *_layers("d2"), *_layers("d3")),
            d1="app-d1",
            d2="app-d2",
            d3="app-d3",
        ),
        _workspace(
            "d1",
            "d2",
            "d3",
            contents=[("dev.g_d2", "tables", TABLE), ("dev.g_d3", "tables", TABLE)],
        ),
    )
    held = {"cleared": False, "holds": ["schema dev.g_d2 (1 table)"]}
    assert found == {"d1": CLEARED, "d2": held}


def test_an_error_listing_a_layer_is_not_read_as_empty():
    workspace = _workspace("d1")

    def broken(path, params):
        if path.endswith("/functions"):
            raise OSError("403")
        return workspace(path, params)

    with pytest.raises(OSError, match="403"):
        _removals_of_d1(broken)
