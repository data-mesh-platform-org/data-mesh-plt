"""Access follows its basis.

When a person leaves the platform, a domain is deleted, or a port is removed or
loses its contract, the requests that rested on it are revoked (with no decider
and the reason recorded) and Unity Catalog is reconciled. For deletes this
happens before the row goes: once a person or a domain is gone, the platform no
longer manages their principal and would never remove its grants. A membership
change reconciles the domain's products, since members read their own domain's
ports. A domain's principal becoming known applies what the domain was already
approved for. A person's new email moves their grants: the old one is named to the
pass, since the platform no longer manages it and would otherwise leave its grants.

A reconcile failure never blocks the change itself: it is logged, and the next
full pass applies it.
"""

import logging
import uuid
from collections.abc import Collection, Iterable

from backend.domain.entities.data_product import DataProduct
from backend.domain.entities.user import User
from backend.interface.permissions import member_domain_ids
from backend.use_cases.data_access.principals import databricks_principal
from backend.use_cases.data_access.reconcile import ReconcileAccess, Scope

logger = logging.getLogger(__name__)

USER_REMOVED = "User removed"
DOMAIN_REMOVED = "Domain removed"
PORT_GONE = "Port removed or its contract changed"
PRODUCT_REMOVED = "Product removed"


async def reconcile_quietly(
    reconcile: ReconcileAccess,
    scopes: Iterable[Scope],
    retired: Collection[str] = (),
) -> None:
    for scope in dict.fromkeys(scopes):
        try:
            await reconcile.run(scope, retired=retired)
        except Exception:
            logger.exception("Reconciling %s failed; the next pass retries", scope)


def _scopes(pairs: Iterable[tuple[uuid.UUID, str]]) -> list[Scope]:
    return [Scope(product_id, port) for product_id, port in pairs]


async def _products_of(products, domain_ids: Collection[uuid.UUID]) -> list[Scope]:
    if not domain_ids:
        return []
    return [Scope(p.id) for p in await products.list() if p.domain_id in domain_ids]


async def end_access_of_user(
    user_id: uuid.UUID, db, domains, products, requests, reconcile: ReconcileAccess
) -> None:
    """Before a user is deleted: their memberships end, their requests are
    revoked, and every port they read through either is reconciled."""
    member_of = await member_domain_ids(user_id, db)
    for domain_id in member_of:
        await domains.remove_member(domain_id, user_id)
    pairs = await requests.revoke_for(user_id=user_id, reason=USER_REMOVED)
    await reconcile_quietly(
        reconcile, [*_scopes(pairs), *await _products_of(products, member_of)]
    )


async def end_access_of_domain(
    domain_id: uuid.UUID, domains, products, requests, reconcile: ReconcileAccess
) -> None:
    """Before a domain is deleted: its requests as grantee are revoked and their
    ports reconciled. A domain that still has contracts or products cannot be
    deleted, so its access is left alone."""
    domain = await domains.get_by_id(domain_id)
    if domain is None or domain.contract_count:
        return
    if any(p.domain_id == domain_id for p in await products.list()):
        return
    pairs = await requests.revoke_for(domain_id=domain_id, reason=DOMAIN_REMOVED)
    await reconcile_quietly(reconcile, _scopes(pairs))


async def end_access_to_product(
    product: DataProduct, requests, reconcile: ReconcileAccess
) -> None:
    """Before a product is deleted: the requests to its ports are revoked and
    every grant on its tables removed. Its requests and grant states go with it,
    so afterwards nothing would ever read those tables again."""
    for port in product.output_ports:
        await requests.revoke_for(
            product_port=(product.id, port.name), reason=PRODUCT_REMOVED
        )
    await reconcile_quietly(reconcile, [Scope(product.id, gone=True)])


async def after_membership_change(
    domain_id: uuid.UUID, products, reconcile: ReconcileAccess
) -> None:
    await reconcile_quietly(reconcile, await _products_of(products, {domain_id}))


async def after_identity_change(
    domain_id: uuid.UUID, requests, reconcile: ReconcileAccess
) -> None:
    """After a domain's principal is reported: the ports the domain was approved
    for are reconciled, since a request may be approved before the principal
    exists."""
    pairs = [
        (r.product_id, r.port_name)
        for r in await requests.approved()
        if r.grantee_domain_id == domain_id
    ]
    await reconcile_quietly(reconcile, _scopes(pairs))


def _shape(product: DataProduct) -> tuple:
    """What the product's grants depend on: its domain and its outputs' contracts."""
    return product.domain_id, frozenset(
        (p.name, p.contract_id, p.version) for p in product.output_ports
    )


async def after_product_update(
    before: DataProduct, after: DataProduct, requests, reconcile: ReconcileAccess
) -> None:
    """Revokes the requests of each output port removed or whose contract was
    dropped or replaced, then reconciles the product if anything its grants
    depend on changed (a new contract version may add or drop tables)."""
    now = {p.name: p for p in after.output_ports}
    lost = [
        p.name
        for p in before.output_ports
        if p.name not in now
        or now[p.name].contract_id is None
        or now[p.name].contract_id != p.contract_id
    ]
    for name in lost:
        await requests.revoke_for(product_port=(after.id, name), reason=PORT_GONE)
    if lost or _shape(before) != _shape(after):
        await reconcile_quietly(reconcile, [Scope(after.id)])


async def after_principal_change(
    before: User, after: User, db, products, requests, reconcile: ReconcileAccess
) -> None:
    """After a person's email changed: every port they read, through their own
    requests or their domains, is reconciled with the old principal retired.
    Unlike the other hooks, a failure here is not retried: the next full pass no
    longer knows the old principal, so its grants show as outside the platform,
    for an admin to remove."""
    old = databricks_principal(before)
    if old == databricks_principal(after):
        return
    pairs = [
        (r.product_id, r.port_name)
        for r in await requests.list_for_user(after.id, ())
        if r.status == "approved" and r.grantee_user_id == after.id
    ]
    member_of = await member_domain_ids(after.id, db)
    await reconcile_quietly(
        reconcile,
        [*_scopes(pairs), *await _products_of(products, member_of)],
        retired={old},
    )
