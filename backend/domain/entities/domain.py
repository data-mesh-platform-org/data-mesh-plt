import uuid
from dataclasses import dataclass
from datetime import datetime

from backend.domain.value_objects.domain_role import DomainRole


@dataclass
class DomainMember:
    user_id: uuid.UUID
    username: str
    role: DomainRole


class Domain:
    def __init__(
        self,
        id: uuid.UUID,
        name: str,
        description: str = "",
        owner_id: uuid.UUID | None = None,
        owner_username: str = "",
        members: list | None = None,
        contract_count: int = 0,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        databricks_identity: dict | None = None,
        identity_requested_at: datetime | None = None,
    ):
        self.id = id
        self.name = name
        self.description = description
        self.owner_id = owner_id
        self.owner_username = owner_username
        self.members: list[DomainMember] = members if members is not None else []
        self.contract_count = contract_count
        self.created_at = created_at
        self.updated_at = updated_at
        # {"dev": {"client_id": ...}} once the identity workflow reports it.
        self.databricks_identity = databricks_identity
        self.identity_requested_at = identity_requested_at

    def role_of(self, user_id: uuid.UUID) -> DomainRole | None:
        """The person's role here; None when they are not a member."""
        return next((m.role for m in self.members if m.user_id == user_id), None)

    def __repr__(self):
        return f"Domain(id={self.id}, name={self.name})"
