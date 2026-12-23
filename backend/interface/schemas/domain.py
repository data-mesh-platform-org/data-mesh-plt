import uuid
from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, model_validator

from backend.domain.value_objects.domain_role import DomainRole


class DomainCreateModel(BaseModel):
    name: str
    description: str = ""
    owner_id: uuid.UUID | None = None


class DomainUpdateModel(BaseModel):
    name: str | None = None
    description: str | None = None


class DomainMemberResponse(BaseModel):
    user_id: uuid.UUID
    username: str
    role: DomainRole


class DomainWithMembersResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    members: list[DomainMemberResponse]
    contract_count: int
    created_at: datetime
    updated_at: datetime
    # The domain's Databricks principal: ready, pending, failed or none.
    identity_status: str = "none"
    databricks_client_id: str | None = None
    # Its schemas are b_, s_ and g_ plus this, in each catalog.
    schema_name: str


class DomainAddMemberModel(BaseModel):
    user_id: uuid.UUID
    role: DomainRole = DomainRole.MEMBER


class DomainUpdateMemberModel(BaseModel):
    role: DomainRole


class UserDomainModel(BaseModel):
    """One of a person's domains, with their role in it."""

    id: uuid.UUID
    name: str
    role: DomainRole


# Legacy — kept for backward compatibility
class DomainMemberModel(BaseModel):
    user_id: uuid.UUID


class RoleAssignModel(BaseModel):
    role: str


# --- /internal: the platform's own workflows ---


class InternalDomainResponse(BaseModel):
    id: str
    slug: str
    # Its schemas are b_, s_ and g_ plus this; None for a domain deleted before
    # domains had them.
    schema_name: str | None
    # Deleted in the platform, its principal still to be removed.
    removed: bool


class EnvironmentIdentity(BaseModel):
    client_id: str = Field(min_length=1)


class DomainIdentityModel(BaseModel):
    dev: EnvironmentIdentity


class DomainRemovalModel(BaseModel):
    """Whether a deleted domain's principal is gone, or what keeps it."""

    cleared: bool
    holds: list[str] = []

    @model_validator(mode="after")
    def _cleared_or_held(self) -> Self:
        if self.cleared == bool(self.holds):
            raise ValueError("A removal is either cleared or held by something")
        return self
