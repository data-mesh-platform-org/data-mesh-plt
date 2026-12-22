"""Reading and changing grants through the Unity Catalog permissions API."""

import json
from types import SimpleNamespace

import httpx
import pytest

from backend.infra.databricks_client import DatabricksClient, DatabricksError
from backend.infra.unity_catalog_grants import UnityCatalogGrants, UnknownPrincipal
from backend.use_cases.data_access.reconcile_core import Securable

HOST = "https://adb-1.azuredatabricks.net"
TABLE = Securable("table", "dev.risco_x.exposicao")
SCHEMA = Securable("schema", "dev.risco_x")


class _Credential:
    def get_token(self, *scopes):
        return SimpleNamespace(token="tok")


def _grants(handler) -> UnityCatalogGrants:
    client = DatabricksClient(
        HOST, _Credential(), transport=httpx.MockTransport(handler)
    )
    return UnityCatalogGrants(client)


async def test_current_reads_the_securables_permissions():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(
            200,
            json={
                "privilege_assignments": [
                    {"principal": "ana@x.io", "privileges": ["SELECT"]},
                    {"principal": "app-1", "privileges": ["SELECT", "MODIFY"]},
                ]
            },
        )

    current = await _grants(handler).current(TABLE)
    assert seen == [("GET", "/api/2.1/unity-catalog/permissions/table/dev.risco_x.exposicao")]
    assert current == {("ana@x.io", "SELECT"), ("app-1", "SELECT"), ("app-1", "MODIFY")}


async def test_a_name_never_changes_the_request():
    """Names come from contracts, written by hand."""
    seen = []

    def handler(request):
        seen.append(request.url.raw_path)
        return httpx.Response(200, json={})

    name = "dev.x.t/../../schema/y?a=1#b"
    await _grants(handler).current(Securable("table", name))
    await _grants(handler).apply(Securable("table", name), {"a": ["SELECT"]}, {})
    path = (
        b"/api/2.1/unity-catalog/permissions/table/"
        b"dev.x.t%2F..%2F..%2Fschema%2Fy%3Fa%3D1%23b"
    )
    assert seen == [path, path]


async def test_current_of_a_securable_without_grants_is_empty():
    grants = _grants(lambda request: httpx.Response(200, json={}))
    assert await grants.current(SCHEMA) == set()


async def test_current_follows_the_pages():
    pages = {
        None: {
            "privilege_assignments": [{"principal": "a", "privileges": ["SELECT"]}],
            "next_page_token": "p2",
        },
        "p2": {"privilege_assignments": [{"principal": "b", "privileges": ["SELECT"]}]},
    }

    def handler(request):
        return httpx.Response(200, json=pages[request.url.params.get("page_token")])

    assert await _grants(handler).current(TABLE) == {("a", "SELECT"), ("b", "SELECT")}


async def test_a_securable_that_does_not_exist_is_none():
    def handler(request):
        return httpx.Response(
            404, json={"error_code": "TABLE_DOES_NOT_EXIST", "message": "no"}
        )

    assert await _grants(handler).current(TABLE) is None


async def test_apply_sends_one_patch_grouped_per_principal():
    bodies = []

    def handler(request):
        bodies.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"privilege_assignments": []})

    await _grants(handler).apply(
        SCHEMA,
        add={"ana@x.io": ["USE_SCHEMA"], "app-1": ["USE_SCHEMA"]},
        remove={"bob@x.io": ["USE_SCHEMA"], "ana@x.io": []},
    )
    method, path, body = bodies[0]
    assert (method, path, len(bodies)) == (
        "PATCH",
        "/api/2.1/unity-catalog/permissions/schema/dev.risco_x",
        1,
    )
    assert sorted(body["changes"], key=lambda c: c["principal"]) == [
        {"principal": "ana@x.io", "add": ["USE_SCHEMA"]},
        {"principal": "app-1", "add": ["USE_SCHEMA"]},
        {"principal": "bob@x.io", "remove": ["USE_SCHEMA"]},
    ]


async def test_a_principal_both_added_to_and_removed_from_is_one_change():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={})

    await _grants(handler).apply(
        TABLE, add={"ana@x.io": ["SELECT"]}, remove={"ana@x.io": ["MODIFY"]}
    )
    assert bodies == [
        {"changes": [{"principal": "ana@x.io", "add": ["SELECT"], "remove": ["MODIFY"]}]}
    ]


async def test_no_changes_send_nothing():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={})

    await _grants(handler).apply(TABLE, add={}, remove={"ana@x.io": []})
    assert calls == []


async def test_a_server_error_raises():
    grants = _grants(lambda request: httpx.Response(500, text="boom"))
    with pytest.raises(DatabricksError):
        await grants.current(TABLE)
    with pytest.raises(DatabricksError):
        await grants.apply(TABLE, add={"ana@x.io": ["SELECT"]}, remove={})


async def test_a_principal_databricks_does_not_know_is_named():
    def handler(request):
        return httpx.Response(
            400,
            json={
                "error_code": "PRINCIPAL_DOES_NOT_EXIST",
                "message": "Could not find principal with name ana@x.io",
            },
        )

    with pytest.raises(UnknownPrincipal):
        await _grants(handler).apply(TABLE, add={"ana@x.io": ["SELECT"]}, remove={})
