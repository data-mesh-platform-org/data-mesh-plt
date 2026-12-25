from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Iterable
    from datetime import datetime

    from backend.domain.entities.access_request import (
        AccessRequest,
        AccessRequestView,
        GrantState,
        RunSummary,
    )

Port = tuple["uuid.UUID", str]


class LiveRequestExists(Exception):
    """The grantee already has a pending (or, for a renewal, approved) request
    for this port."""


class IAccessRequestRepository(ABC):
    @abstractmethod
    async def create(self, **fields) -> AccessRequest:
        """Raises LiveRequestExists when the grantee has the same live request."""

    @abstractmethod
    async def get(self, id: uuid.UUID) -> AccessRequestView | None: ...

    @abstractmethod
    async def list_pending_for_domains(
        self, domain_ids: Collection[uuid.UUID]
    ) -> list[AccessRequestView]:
        """Pending requests for ports of products of these domains, in one query."""

    @abstractmethod
    async def list_for_user(
        self, user_id: uuid.UUID, domain_ids: Collection[uuid.UUID]
    ) -> list[AccessRequestView]:
        """What the user requested, and what grants to them or to these domains."""

    @abstractmethod
    async def list_for_product(
        self, product_id: uuid.UUID
    ) -> list[AccessRequestView]: ...

    @abstractmethod
    async def approved(
        self, product_ids: Collection[uuid.UUID] | None = None
    ) -> list[AccessRequest]: ...

    @abstractmethod
    async def ended(self) -> list[AccessRequest]:
        """Requests that were approved and expired or were revoked, unless another
        approved one gives the same grantee the same port."""

    @abstractmethod
    async def transition(
        self,
        id: uuid.UUID,
        frm: str,
        to: str,
        actor_id: uuid.UUID | None,
        note: str = "",
        expires_at: datetime | None = None,
    ) -> AccessRequest | None:
        """Moves the request only if it is still `frm`; None when it was not, as
        after a concurrent decision. Approving a renewal expires the request it
        renews, in the same transaction."""

    @abstractmethod
    async def expire_due(self, now: datetime) -> list[Port]:
        """Expires approved requests past their expiry; the ports they were on."""

    @abstractmethod
    async def revoke_for(
        self,
        *,
        user_id: uuid.UUID | None = None,
        domain_id: uuid.UUID | None = None,
        product_port: Port | None = None,
        reason: str,
    ) -> list[Port]:
        """Cancels pending and revokes approved requests that lost their basis
        (exactly one of user, domain or port); the ports they were on."""

    @abstractmethod
    async def access_summary(
        self,
        user_id: uuid.UUID | None,
        domain_ids: Collection[uuid.UUID],
        product_ids: Collection[uuid.UUID],
    ) -> dict[Port, str]:
        """(product, port) to "approved" or "pending" for the user or these
        domains, in one query."""

    @abstractmethod
    async def domain_access(
        self,
        domain_ids: Collection[uuid.UUID],
        product_ids: Collection[uuid.UUID],
    ) -> dict[tuple[uuid.UUID, uuid.UUID, str], str]:
        """(domain, product, port) to "approved" or "pending" for each of these
        domains, in one query: what an input port's domain reads."""

    @abstractmethod
    async def record_states(
        self, rows: Iterable[GrantState], ports: Collection[Port] = ()
    ) -> None:
        """Upserts the rows; the states of `ports` not among them are dropped."""

    @abstractmethod
    async def states_for_product(self, product_id: uuid.UUID) -> list[GrantState]: ...

    @abstractmethod
    async def states_for_products(
        self, product_ids: Collection[uuid.UUID]
    ) -> list[GrantState]: ...

    @abstractmethod
    async def record_run(self, summary: RunSummary) -> None: ...

    @abstractmethod
    async def latest_run(self) -> RunSummary | None: ...
