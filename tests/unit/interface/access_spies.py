"""Spies for the access hooks of the user, product and domain routers: they record
the order of revocations, reconciles and the original action."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

from backend.domain.entities.access_request import RunSummary
from backend.interface.dependencies import (
    get_access_request_repository,
    get_data_product_repository,
    get_reconcile_access,
)
from backend.main import app


class AccessSpies:
    def __init__(self, products=(), pairs=(), reconcile_error=None):
        self.calls: list[tuple] = []
        self.requests = AsyncMock()
        self.requests.revoke_for.side_effect = self._revoke(list(pairs))
        self.reconcile = AsyncMock()
        self.reconcile.run.side_effect = self._run(reconcile_error)
        self.products = AsyncMock()
        self.products.list.return_value = list(products)

    def _revoke(self, pairs):
        async def revoke_for(**kwargs):
            self.calls.append(("revoke", kwargs))
            return pairs

        return revoke_for

    def _run(self, error):
        async def run(scope=None, **kwargs):
            self.calls.append(("reconcile", scope))
            if error:
                raise error
            return RunSummary(started_at=datetime.now(UTC))

        return run

    def record(self, name, result=None):
        """A side effect that logs `name` and returns `result`."""

        async def effect(*args, **kwargs):
            self.calls.append((name, args))
            return result

        return effect

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]

    def install(self) -> "AccessSpies":
        app.dependency_overrides[get_access_request_repository] = lambda: self.requests
        app.dependency_overrides[get_reconcile_access] = lambda: self.reconcile
        app.dependency_overrides[get_data_product_repository] = lambda: self.products
        return self
