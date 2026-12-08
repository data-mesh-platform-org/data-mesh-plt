"""Access requests, what the reconciler found per table, and its pass summaries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    import uuid
    from datetime import datetime


@dataclass(frozen=True, kw_only=True)
class AccessRequest:
    """A request to read an output port, for a person or a domain (exactly one)."""

    id: uuid.UUID
    product_id: uuid.UUID
    port_name: str
    contract_id: uuid.UUID
    role: str = "read"
    grantee_user_id: uuid.UUID | None = None
    grantee_domain_id: uuid.UUID | None = None
    status: str = "pending"
    reason: str = ""
    decision_note: str = ""
    terms_version: str | None = None
    terms_accepted_at: datetime | None = None
    expires_at: datetime | None = None
    renews_id: uuid.UUID | None = None
    requested_by: uuid.UUID | None = None
    decided_by: uuid.UUID | None = None
    created_at: datetime | None = None
    decided_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class AccessRequestView(AccessRequest):
    """A request with the names the pages show."""

    product_name: str = ""
    producing_domain_id: uuid.UUID | None = None
    # The person's name or the domain's name.
    grantee_label: str = ""
    requested_by_name: str = ""
    decided_by_name: str = ""


class GrantState(NamedTuple):
    """Whether a principal reads a table, as the last reconcile found it."""

    product_id: uuid.UUID
    port_name: str
    environment: str
    # `catalog.schema.table`
    securable: str
    principal: str
    # applied | waiting_for_table | no_databricks_principal | error
    result: str
    detail: str = ""
    updated_at: datetime | None = None


@dataclass
class RunSummary:
    """What a reconcile pass did, or would do on a dry run."""

    started_at: datetime
    finished_at: datetime | None = None
    dry_run: bool = False
    forced: bool = False
    stopped: bool = False
    stop_reason: str = ""
    added: int = 0
    removed: int = 0
    waiting: int = 0
    errors: int = 0
    # Product id to the grants on its tables whose principal the platform does
    # not manage: [{securable, principal, privilege}].
    unmanaged: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Dry runs only, never stored: [{action, securable, principal, privilege}].
    changes: list[dict[str, Any]] = field(default_factory=list)
