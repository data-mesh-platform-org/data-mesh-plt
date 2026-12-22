import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from backend.domain.value_objects.domain_role import DomainRole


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
    role: DomainRole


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
    role: DomainRole = DomainRole.MEMBER


class DomainUpdateMemberModel(BaseModel):
    role: DomainRole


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


class EnvironmentIdentity(BaseModel):
    client_id: str = Field(min_length=1)


class DomainIdentityModel(BaseModel):
    dev: EnvironmentIdentity
