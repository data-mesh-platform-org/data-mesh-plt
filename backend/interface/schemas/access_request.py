"""Request and response bodies of access requests and the reconcile pass."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.domain.data_access import DEFAULT_VALIDITY_DAYS


class GranteeDomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: uuid.UUID


class AccessRequestCreateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grantee: Literal["me"] | GranteeDomainModel = "me"
    role: str = Field(default="read", min_length=1)
    reason: str = ""
    # The contract version whose terms the requester accepted.
    accept_terms_version: str | None = None
    # The approved request this one renews.
    renews: uuid.UUID | None = None


class ApproveModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # null: no expiry (Platform Admins only).
    valid_days: int | None = DEFAULT_VALIDITY_DAYS


class RejectModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=1)

    @field_validator("note")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A rejection needs a note")
        return value.strip()


class NoteModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = ""


class GrantStateModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: uuid.UUID
    port_name: str
    environment: str
    securable: str
    principal: str
    result: str
    detail: str = ""
    updated_at: datetime | None = None


class AccessRequestResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    port_name: str
    contract_id: uuid.UUID
    role: str
    grantee_user_id: uuid.UUID | None
    grantee_domain_id: uuid.UUID | None
    status: str
    reason: str
    decision_note: str
    terms_version: str | None
    terms_accepted_at: datetime | None
    expires_at: datetime | None
    renews_id: uuid.UUID | None
    requested_by: uuid.UUID | None
    decided_by: uuid.UUID | None
    created_at: datetime | None
    decided_at: datetime | None
    product_name: str
    producing_domain_id: uuid.UUID | None
    grantee_label: str
    requested_by_name: str
    decided_by_name: str
    # What the last reconcile found for this grantee, per table.
    states: list[GrantStateModel] = []
    warnings: list[str] = []


class RoleOptionModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    access: str
    requestable: bool
    first_level_approvers: str


class TermsModel(BaseModel):
    usage: str
    limitations: str
    # The contract version these terms are from.
    version: str


class AccessTermsModel(BaseModel):
    roles: list[RoleOptionModel]
    terms: TermsModel | None
    # `catalog.schema.table` of what an approved request reads, in every
    # environment; a table not created yet is read once it exists.
    tables: list[str]


class ProductAccessModel(BaseModel):
    grants: list[AccessRequestResponseModel]
    states: list[GrantStateModel]
    # Grants on the product's tables, schemas and catalogs that reach its data and
    # that the platform did not make, as the last full pass found them.
    outside_platform: list[dict[str, Any]]


class RunSummaryModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    started_at: datetime
    finished_at: datetime | None
    dry_run: bool
    forced: bool
    stopped: bool
    stop_reason: str
    added: int
    removed: int
    waiting: int
    errors: int
    unmanaged: dict[str, list[dict[str, Any]]]
    changes: list[dict[str, Any]]
