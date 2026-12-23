import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

MemberRole = Literal["maintainer", "member"]


class DomainCreateModel(BaseModel):
    name: str
    description: str = ""
    owner_id: uuid.UUID | None = None


class DomainUpdateModel(BaseModel):
    name: str | None = None
    description: str | None = None
    owner_id: uuid.UUID | None = None


class DomainMemberResponse(BaseModel):
    user_id: uuid.UUID
    username: str
    role: str


class DomainWithMembersResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    owner_id: uuid.UUID | None
    owner_username: str
    members: list[DomainMemberResponse]
    contract_count: int
    created_at: datetime
    updated_at: datetime
    # The domain's Databricks principal: ready, pending, failed or none.
    identity_status: str = "none"
    databricks_client_id: str | None = None


class DomainAddMemberModel(BaseModel):
    user_id: uuid.UUID
    role: MemberRole = "member"


class DomainUpdateMemberModel(BaseModel):
    role: MemberRole


# Legacy — kept for backward compatibility
class DomainResponseModel(BaseModel):
    id: uuid.UUID
    name: str


class DomainMemberModel(BaseModel):
    user_id: uuid.UUID


class RoleAssignModel(BaseModel):
    role: str


# --- /internal: the platform's own workflows ---


class InternalDomainResponse(BaseModel):
    id: str
    slug: str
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
