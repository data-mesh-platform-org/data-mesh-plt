"""Grants on Unity Catalog securables, through the permissions REST API.

REST calls only, as the backend's identity (MANAGE on every catalog lets it
grant and revoke on schemas and tables it does not own); no SQL warehouse.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import quote

from backend.infra.databricks_client import DatabricksError, DatabricksNotFound

if TYPE_CHECKING:
    from backend.infra.databricks_client import DatabricksClient
    from backend.use_cases.data_access.reconcile_core import Securable

_PERMISSIONS = "/api/2.1/unity-catalog/permissions"


class UnknownPrincipal(DatabricksError):
    """A principal of the change has no Databricks account."""


class UnityCatalogGrants:
    def __init__(self, client: DatabricksClient) -> None:
        self._client = client

    @staticmethod
    def _path(securable: Securable) -> str:
        # The name comes from a contract, written by hand.
        return f"{_PERMISSIONS}/{securable.kind}/{quote(securable.full_name, safe='')}"

    async def current(self, securable: Securable) -> set[tuple[str, str]] | None:
        """(principal, privilege) of each grant made directly on the securable;
        None when the securable does not exist."""
        found: set[tuple[str, str]] = set()
        token = None
        while True:
            params = {"page_token": token} if token else None
            try:
                page = await self._client.get(self._path(securable), params)
            except DatabricksNotFound:
                return None
            for assignment in page.get("privilege_assignments") or []:
                for privilege in assignment.get("privileges") or []:
                    found.add((assignment["principal"], privilege))
            token = page.get("next_page_token")
            if not token:
                return found

    async def apply(
        self,
        securable: Securable,
        add: dict[str, list[str]],
        remove: dict[str, list[str]],
    ) -> None:
        """One PATCH with every principal's additions and removals."""
        changes = []
        for principal in dict.fromkeys([*add, *remove]):
            change: dict = {"principal": principal}
            if add.get(principal):
                change["add"] = sorted(add[principal])
            if remove.get(principal):
                change["remove"] = sorted(remove[principal])
            if len(change) > 1:
                changes.append(change)
        if not changes:
            return
        try:
            await self._client.patch(self._path(securable), {"changes": changes})
        except DatabricksError as e:
            if "PRINCIPAL_DOES_NOT_EXIST" in str(e):
                message = str(e).removeprefix(f"Databricks {e.status}: ")
                raise UnknownPrincipal(e.status, message) from e
            raise
