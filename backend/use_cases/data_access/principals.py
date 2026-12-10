"""Who a grant goes to in Databricks: the one place that decides it.

Nothing else in access requests knows how people sign in. Once the platform signs
people in with Entra ID, their user principal name, recorded at sign-in, is what
Databricks knows them by; until then, their email.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.domain.entities.domain import Domain
    from backend.domain.entities.user import User


def databricks_principal(user: User) -> str:
    return getattr(user, "entra_upn", None) or str(user.email)


def domain_principal(domain: Domain, environment: str) -> str | None:
    """The client id of the domain's principal in `environment`, once the
    identity workflow reported it."""
    identity = (domain.databricks_identity or {}).get(environment)
    if not isinstance(identity, dict):
        return None
    return identity.get("client_id") or None
