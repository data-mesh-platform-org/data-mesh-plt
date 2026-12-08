"""The Unity Catalog REST client the backend calls as its managed identity."""

import json
from types import SimpleNamespace

import httpx
import pytest

from backend.infra.databricks_client import (
    DATABRICKS_SCOPE,
    DatabricksClient,
    DatabricksError,
    DatabricksNotFound,
)

HOST = "https://adb-1.azuredatabricks.net"


class FakeCredential:
    def __init__(self):
        self.scopes = []

    def get_token(self, *scopes):
        self.scopes.append(scopes)
        return SimpleNamespace(token="tok")


def _client(handler, credential=None) -> DatabricksClient:
    return DatabricksClient(
        HOST, credential or FakeCredential(), transport=httpx.MockTransport(handler)
    )


async def test_sends_bearer_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.url.path, request.url.params.get("x")))
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={"ok": True})

    credential = FakeCredential()
    body = await _client(handler, credential).get(
        "/api/2.1/unity-catalog/tables", {"x": "1"}
    )
    assert body == {"ok": True}
    assert seen == [
        ("adb-1.azuredatabricks.net", "/api/2.1/unity-catalog/tables", "1"),
        "Bearer tok",
    ]
    assert credential.scopes == [(DATABRICKS_SCOPE,)]
    assert DATABRICKS_SCOPE == "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default"


async def test_404_raises_not_found():
    def handler(request):
        return httpx.Response(
            404, json={"error_code": "SCHEMA_DOES_NOT_EXIST", "message": "nope"}
        )

    with pytest.raises(DatabricksNotFound) as error:
        await _client(handler).get("/api/2.1/unity-catalog/schemas/dev.x")
    assert error.value.status == 404


async def test_error_carries_status_and_message():
    def handler(request):
        return httpx.Response(
            403,
            json={
                "error_code": "PERMISSION_DENIED",
                "message": "User does not have MANAGE on Schema 'dev.x'",
            },
        )

    with pytest.raises(DatabricksError) as error:
        await _client(handler).patch("/api/2.1/unity-catalog/schemas/dev.x", {})
    assert error.value.status == 403
    assert "PERMISSION_DENIED" in str(error.value)
    assert "User does not have MANAGE on Schema 'dev.x'" in str(error.value)
    assert not isinstance(error.value, DatabricksNotFound)


async def test_patch_sends_json():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"owner": "app-1"})

    body = await _client(handler).patch(
        "/api/2.1/unity-catalog/schemas/dev.x", {"owner": "app-1"}
    )
    assert body == {"owner": "app-1"}
    assert seen == [("PATCH", "/api/2.1/unity-catalog/schemas/dev.x", {"owner": "app-1"})]
