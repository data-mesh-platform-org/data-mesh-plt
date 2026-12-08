"""The Databricks workspace REST API, called as the backend's own identity.

In Azure the credential is the Container App's user-assigned managed identity
(AZURE_CLIENT_ID), a Databricks principal with MANAGE on every catalog and no
account right; locally, the developer's `az login`. Unity Catalog changes go
through the REST API, so no SQL warehouse runs for them.
"""

import asyncio
from typing import Any, Protocol

import httpx

# The AzureDatabricks first-party application: tokens for it open any workspace
# the identity is a member of.
DATABRICKS_SCOPE = "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default"


class TokenCredential(Protocol):
    def get_token(self, *scopes: str) -> Any: ...


class DatabricksError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Databricks {status}: {message}")
        self.status = status


class DatabricksNotFound(DatabricksError):
    """The securable does not exist (yet)."""


class DatabricksClient:
    def __init__(
        self,
        host: str,
        credential: TokenCredential,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._host = host.rstrip("/")
        self._credential = credential
        self._transport = transport

    async def _token(self) -> str:
        # azure-identity's credentials are synchronous here (no aiohttp) and
        # cache their token, so a thread keeps the event loop free.
        token = await asyncio.to_thread(self._credential.get_token, DATABRICKS_SCOPE)
        return token.token

    async def _call(self, method: str, path: str, **kwargs: Any) -> dict:
        headers = {"Authorization": f"Bearer {await self._token()}"}
        async with httpx.AsyncClient(
            base_url=self._host, transport=self._transport, timeout=30.0
        ) as client:
            r = await client.request(method, path, headers=headers, **kwargs)
        if r.is_success:
            return r.json() if r.content else {}
        try:
            body = r.json()
            message = f"{body.get('error_code', '')}: {body.get('message', r.text)}"
        except ValueError:
            message = r.text
        error = DatabricksNotFound if r.status_code == 404 else DatabricksError
        raise error(r.status_code, message)

    async def get(self, path: str, params: dict | None = None) -> dict:
        return await self._call("GET", path, params=params)

    async def patch(self, path: str, body: dict) -> dict:
        return await self._call("PATCH", path, json=body)
