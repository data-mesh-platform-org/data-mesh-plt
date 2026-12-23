from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uuid
    from contextlib import AbstractAsyncContextManager
    from datetime import datetime

    from backend.domain.entities.domain import Domain, DomainMember, RemovedDomain
    from backend.domain.value_objects.domain_role import DomainRole


class AlreadyMember(Exception):
    """The person is already a member of the domain."""


class UnknownUser(Exception):
    """No platform user has this id."""


class IDomainRepository(ABC):
    @abstractmethod
    def transaction(self) -> AbstractAsyncContextManager[Any]:
        """One transaction for a whole use case; nested writes become savepoints."""

    @abstractmethod
    async def lock_roles(
        self, domain_id: uuid.UUID
    ) -> dict[uuid.UUID, DomainRole] | None:
        """Each member's role, which no one else changes through here until the
        transaction ends; None when there is no such domain."""

    @abstractmethod
    async def create(
        self, name: str, description: str, owner_id: uuid.UUID | None
    ) -> Domain:
        """With that person, if any, as its Owner, and the schema name its name
        gives. Raises UnknownUser, and creates nothing."""

    @abstractmethod
    async def get_by_id(self, domain_id: uuid.UUID) -> Domain | None: ...

    @abstractmethod
    async def find_by_name(self, name: str) -> Domain | None: ...

    @abstractmethod
    async def list(self) -> list[Domain]: ...

    @abstractmethod
    async def update(
        self,
        domain_id: uuid.UUID,
        name: str | None,
        description: str | None,
    ) -> Domain | None: ...

    @abstractmethod
    async def delete(self, domain_id: uuid.UUID, removed_by: uuid.UUID) -> bool:
        """Delete the domain and record its deletion; False when it is unknown,
        ValueError when contracts or products still use it."""

    @abstractmethod
    async def list_removed(self) -> list[RemovedDomain]:
        """The deleted domains whose principal is still there, oldest first."""

    @abstractmethod
    async def record_removal(
        self, domain_id: uuid.UUID, cleared: bool, holds: list[str]
    ) -> bool:
        """Store whether the deleted domain's principal is gone, or what keeps it;
        False when no such deletion is recorded."""

    @abstractmethod
    async def add_member(
        self, domain_id: uuid.UUID, user_id: uuid.UUID, role: DomainRole
    ) -> DomainMember:
        """Raises AlreadyMember, leaving their role as it is, or UnknownUser."""

    @abstractmethod
    async def update_member_role(
        self, domain_id: uuid.UUID, user_id: uuid.UUID, role: DomainRole
    ) -> DomainMember | None: ...

    @abstractmethod
    async def remove_member(self, domain_id: uuid.UUID, user_id: uuid.UUID) -> None: ...

    @abstractmethod
    async def is_member(self, domain_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    @abstractmethod
    async def set_identity(self, domain_id: uuid.UUID, identity: dict) -> bool:
        """Store the reported identity; False when the domain is unknown."""

    @abstractmethod
    async def mark_identity_requested(
        self, domain_id: uuid.UUID, at: datetime
    ) -> None: ...
