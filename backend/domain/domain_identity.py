"""The state of a domain's Databricks identity, as the platform shows it.

The identity workflow (domain-identities.yml) creates the domain's principal and
reports its client id back. Until then the domain waits; after an hour without a
report it has failed, and an admin can retry.
"""

from datetime import datetime, timedelta
from typing import Literal

IdentityStatus = Literal["ready", "pending", "failed", "none"]

IDENTITY_TIMEOUT = timedelta(hours=1)


def dev_client_id(identity: dict | None) -> str | None:
    """The application id of the domain's principal in dev, once reported."""
    dev = (identity or {}).get("dev")
    if not isinstance(dev, dict):
        return None
    return dev.get("client_id") or None


def identity_status(
    identity: dict | None, requested_at: datetime | None, now: datetime
) -> IdentityStatus:
    if dev_client_id(identity):
        return "ready"
    if requested_at is None:
        return "none"
    if now - requested_at < IDENTITY_TIMEOUT:
        return "pending"
    return "failed"
