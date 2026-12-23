"""Read access to output ports: request it, decide on it, see who has it, and
keep Unity Catalog in step.

The router gathers the facts about the caller and the port; the rules live in
backend/domain/data_access.py. After a decision commits, the port is reconciled
at once; if that fails, the request stays decided, the failure is recorded as
the grantee's state, and the next pass retries.
"""

import logging
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

import yaml
from fastapi import APIRouter, Depends, HTTPException

from backend.domain.data_access import (
    LIVE_EXISTS,
    LIVE_STATUSES,
    AccessRefused,
    Actor,
    PortContext,
    can_cancel,
    can_decide,
    can_relinquish,
    check_request,
    expiry,
    in_renewal_window,
    next_status,
    role_options,
    terms,
)
from backend.domain.entities.access_request import AccessRequestView, GrantState
from backend.domain.entities.data_product import DataProduct, OutputPort
from backend.domain.entities.user import User
from backend.domain.interfaces.access_request_repository import (
    IAccessRequestRepository,
    LiveRequestExists,
)
from backend.domain.interfaces.data_product_repository import IDataProductRepository
from backend.domain.value_objects.user_role import UserRole
from backend.infra.config import AZURE_CLIENT_ID
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_access_request_repository,
    get_data_contract_repository,
    get_data_product_repository,
    get_domain_repository,
    get_get_data_product_use_case,
    get_reconcile_access,
    get_user_repository,
)
from backend.interface.permissions import domain_roles, require_roles
from backend.interface.schemas.access_request import (
    AccessRequestCreateModel,
    AccessRequestResponseModel,
    AccessTermsModel,
    ApproveModel,
    GranteeDomainModel,
    GrantStateModel,
    NoteModel,
    ProductAccessModel,
    RejectModel,
    RoleOptionModel,
    RunSummaryModel,
    TermsModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_access.port_snapshots import output_snapshots
from backend.use_cases.data_access.principals import (
    databricks_principal,
    domain_principal,
)
from backend.use_cases.data_access.reconcile import ReconcileAccess, Scope
from backend.use_cases.data_access.reconcile_core import reaches_data
from backend.use_cases.data_access.table_trust import NO_REPOSITORY, TableTrust
from backend.use_cases.data_product.locations import (
    TARGETS,
    declared_platforms,
    only_elsewhere,
    output_tables,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_NOT_APPLIED = "Not applied in Unity Catalog yet; the next pass retries"


def _now() -> datetime:
    return datetime.now(UTC)


def _refused(e: AccessRefused) -> HTTPException:
    return HTTPException(status_code=e.status, detail=e.message)


async def _actor(user: User, db) -> Actor:
    is_admin = user.role == UserRole.PLATFORM_ADMIN
    return Actor(user.id, is_admin, await domain_roles(user.id, db))


async def _output_port(
    product_id: uuid.UUID, port_name: str, products
) -> tuple[DataProduct, OutputPort]:
    """The product and its port, which must have a contract to be requested."""
    product = await products.execute(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    port = next((p for p in product.output_ports if p.name == port_name), None)
    if port is None:
        raise HTTPException(status_code=404, detail="Output port not found")
    if port.contract_id is None:
        raise HTTPException(
            status_code=422, detail="A port without a contract cannot be requested"
        )
    return product, port


async def _snapshot(contracts, port: OutputPort) -> dict:
    """The port's contract at its pinned version, as ODCS."""
    text = await contracts.get_version_yaml(port.contract_id, port.version or "")
    return (yaml.safe_load(text) or {}) if text else {}


def _response(
    view: AccessRequestView,
    states: Iterable[GrantState] = (),
    warnings: list[str] | None = None,
) -> AccessRequestResponseModel:
    response = AccessRequestResponseModel.model_validate(view)
    return response.model_copy(
        update={
            "states": [GrantStateModel.model_validate(s) for s in states],
            "warnings": warnings or [],
        }
    )


async def _principals_of(domains, users) -> Callable[[AccessRequestView], set[str]]:
    """Who each request's grantee is in Databricks: a person's principal, or a
    domain's principals (and its name, which stands for it where it has none)."""
    users_by_id = {u.id: u for u in await users.list()}
    domains_by_id = {d.id: d for d in await domains.list()}

    def principals(view: AccessRequestView) -> set[str]:
        if view.grantee_user_id is not None:
            user = users_by_id.get(view.grantee_user_id)
            return {databricks_principal(user)} if user else set()
        domain = domains_by_id.get(view.grantee_domain_id)
        if domain is None:
            return set()
        found = {domain_principal(domain, env) for env in TARGETS}
        return {p for p in found if p} | {domain.name}

    return principals


def _states_for(
    view: AccessRequestView, states: list[GrantState], principals: set[str]
) -> list[GrantState]:
    return [
        s
        for s in states
        if s.product_id == view.product_id
        and s.port_name == view.port_name
        and s.principal in principals
    ]


# --- requesting -----------------------------------------------------------------


@router.get(
    "/data-products/{product_id}/output-ports/{port_name}/access-terms",
    response_model=AccessTermsModel,
)
async def get_access_terms(
    product_id: uuid.UUID,
    port_name: str,
    products=Depends(get_get_data_product_use_case),
    contracts=Depends(get_data_contract_repository),
    every_product: IDataProductRepository = Depends(get_data_product_repository),
    domains=Depends(get_domain_repository),
    _: User = Depends(get_current_user),
):
    """The contract's roles (requestable or not) and terms of use, at the port's
    pinned version, and the tables a request would read: not those its contract
    names and the port may not open."""
    product, port = await _output_port(product_id, port_name, products)
    snapshots = await output_snapshots([product], contracts)
    snapshot = snapshots.get((port.contract_id, port.version or ""), {})
    trust = TableTrust(
        await every_product.list(),
        await contracts.published_versions(list(snapshots)),
        [*await domains.list(), *await domains.list_removed()],
    )
    stated = terms(snapshot)
    return AccessTermsModel(
        roles=[RoleOptionModel.model_validate(o) for o in role_options(snapshot)],
        terms=TermsModel(
            usage=stated.usage,
            limitations=stated.limitations,
            version=port.version or "",
        )
        if stated
        else None,
        tables=[
            location
            for table in output_tables(product, snapshots)[port.name]
            for target in TARGETS
            if (location := table.locations[target])
            # Without a repository there is no table yet, as with any other table
            # not created.
            and trust.withheld(product, port, snapshot, target, location)
            in (None, NO_REPOSITORY)
        ],
    )


def _renewal_live(
    existing: list[AccessRequestView], renews: uuid.UUID, now: datetime
) -> bool:
    """Whether a renewal conflicts with a live request; refuses a renewal of
    anything but this grantee's approved access, inside its renewal window."""
    current = next(
        (r for r in existing if r.id == renews and r.status == "approved"), None
    )
    if current is None:
        raise HTTPException(
            status_code=409,
            detail="Only approved access of this grantee and port can be renewed",
        )
    if not in_renewal_window(current.expires_at, now):
        raise HTTPException(status_code=409, detail="This access cannot be renewed yet")
    return any(r.status == "pending" for r in existing)


@router.post(
    "/data-products/{product_id}/output-ports/{port_name}/access-requests",
    response_model=AccessRequestResponseModel,
    status_code=201,
)
async def request_access(
    product_id: uuid.UUID,
    port_name: str,
    body: AccessRequestCreateModel,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    products=Depends(get_get_data_product_use_case),
    contracts=Depends(get_data_contract_repository),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
):
    product, port = await _output_port(product_id, port_name, products)
    snapshot = await _snapshot(contracts, port)
    if only_elsewhere(declared_platforms(snapshot)):
        raise HTTPException(
            status_code=422,
            detail="This port's data is not in Databricks, where the platform grants"
            " access",
        )
    ref = (port.contract_id, port.version or "")
    context = PortContext(
        producing_domain_id=product.domain_id,
        product_status=product.status,
        roles=role_options(snapshot),
        terms=terms(snapshot),
        contract_version=port.version or "",
        contract_published=ref in await contracts.published_versions([ref]),
    )
    actor = await _actor(user, db)
    grantee_domain = (
        body.grantee.domain_id if isinstance(body.grantee, GranteeDomainModel) else None
    )
    grantee_user = None if grantee_domain else user.id
    existing = [
        r
        for r in await access_requests.list_for_product(product.id)
        if r.port_name == port.name
        and r.status in LIVE_STATUSES
        and (r.grantee_user_id, r.grantee_domain_id) == (grantee_user, grantee_domain)
    ]
    now = _now()
    has_live = (
        _renewal_live(existing, body.renews, now) if body.renews else bool(existing)
    )
    try:
        warnings = check_request(
            actor,
            grantee_domain,
            context,
            body.role,
            body.accept_terms_version,
            has_live,
        )
    except AccessRefused as e:
        raise _refused(e) from None
    accepted = context.terms is not None
    try:
        created = await access_requests.create(
            product_id=product.id,
            port_name=port.name,
            contract_id=port.contract_id,
            role=body.role,
            grantee_user_id=grantee_user,
            grantee_domain_id=grantee_domain,
            reason=body.reason,
            terms_version=context.contract_version if accepted else None,
            terms_accepted_at=now if accepted else None,
            renews_id=body.renews,
            requested_by=user.id,
        )
    except LiveRequestExists:
        raise HTTPException(status_code=409, detail=LIVE_EXISTS) from None
    return _response(await access_requests.get(created.id), warnings=warnings)


# --- lists --------------------------------------------------------------------------


@router.get("/access-requests", response_model=list[AccessRequestResponseModel])
async def list_access_requests(
    inbox: bool = False,
    mine: bool = False,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
    domains=Depends(get_domain_repository),
    users=Depends(get_user_repository),
):
    """`inbox`: pending requests the caller decides on. `mine`: what they
    requested, and what grants to them or to their domains."""
    if inbox == mine:
        raise HTTPException(status_code=422, detail="Ask for inbox=true or mine=true")
    actor = await _actor(user, db)
    if inbox:
        if actor.is_admin:
            domain_ids = [d.id for d in await domains.list()]
        else:
            domain_ids = [d for d in actor.member_of if can_decide(actor, d, None)]
        if not domain_ids:
            return []
        views = await access_requests.list_pending_for_domains(domain_ids)
        return [
            _response(v)
            for v in views
            if can_decide(actor, v.producing_domain_id, v.requested_by)
        ]
    views = await access_requests.list_for_user(user.id, list(actor.member_of))
    if not views:
        return []
    states = await access_requests.states_for_products(
        list({v.product_id for v in views})
    )
    principals = await _principals_of(domains, users)
    return [_response(v, _states_for(v, states, principals(v))) for v in views]


# --- decisions ------------------------------------------------------------------------


async def _found(request_id: uuid.UUID, access_requests) -> AccessRequestView:
    view = await access_requests.get(request_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Access request not found")
    return view


def _check_move(status: str, action) -> None:
    try:
        next_status(status, action)
    except AccessRefused as e:
        raise _refused(e) from None


async def _moved(access_requests, view: AccessRequestView, to: str, actor_id, **kwargs):
    moved = await access_requests.transition(
        view.id, view.status, to, actor_id, **kwargs
    )
    if moved is None:
        raise HTTPException(
            status_code=409, detail="This request changed meanwhile; reload it"
        )
    return moved


async def _reconcile(
    reconcile: ReconcileAccess, access_requests, domains, users, view: AccessRequestView
) -> None:
    """Applies the decision to its port now. A failure leaves the request decided
    and shows as the grantee's state until the next pass applies it."""
    try:
        await reconcile.run(Scope(view.product_id, view.port_name))
    except Exception:
        logger.exception(
            "Reconciling %s/%s after a decision failed", view.product_id, view.port_name
        )
        try:
            principals = (await _principals_of(domains, users))(view)
            await access_requests.record_states(
                [
                    GrantState(
                        view.product_id,
                        view.port_name,
                        "",
                        "",
                        p,
                        "error",
                        _NOT_APPLIED,
                    )
                    for p in sorted(principals)
                ]
            )
        except Exception:
            logger.exception("Recording the failed reconcile of %s failed", view.id)


@router.post(
    "/access-requests/{request_id}/approve", response_model=AccessRequestResponseModel
)
async def approve_access_request(
    request_id: uuid.UUID,
    body: ApproveModel,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    domains=Depends(get_domain_repository),
    users=Depends(get_user_repository),
):
    view = await _found(request_id, access_requests)
    actor = await _actor(user, db)
    if not can_decide(actor, view.producing_domain_id, view.requested_by):
        raise HTTPException(status_code=403, detail="You cannot decide on this request")
    _check_move(view.status, "approve")
    try:
        expires_at = expiry(_now(), body.valid_days, actor.is_admin)
    except AccessRefused as e:
        raise _refused(e) from None
    await _moved(access_requests, view, "approved", user.id, expires_at=expires_at)
    await _reconcile(reconcile, access_requests, domains, users, view)
    return _response(await access_requests.get(request_id))


@router.post(
    "/access-requests/{request_id}/reject", response_model=AccessRequestResponseModel
)
async def reject_access_request(
    request_id: uuid.UUID,
    body: RejectModel,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
):
    view = await _found(request_id, access_requests)
    actor = await _actor(user, db)
    if not can_decide(actor, view.producing_domain_id, view.requested_by):
        raise HTTPException(status_code=403, detail="You cannot decide on this request")
    _check_move(view.status, "reject")
    await _moved(access_requests, view, "rejected", user.id, note=body.note)
    return _response(await access_requests.get(request_id))


@router.post(
    "/access-requests/{request_id}/cancel", response_model=AccessRequestResponseModel
)
async def cancel_access_request(
    request_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    domains=Depends(get_domain_repository),
    users=Depends(get_user_repository),
):
    view = await _found(request_id, access_requests)
    if not can_cancel(await _actor(user, db), view.requested_by):
        raise HTTPException(
            status_code=403, detail="Only the requester can cancel this request"
        )
    _check_move(view.status, "cancel")
    await _moved(access_requests, view, "cancelled", user.id)
    await _reconcile(reconcile, access_requests, domains, users, view)
    return _response(await access_requests.get(request_id))


@router.post(
    "/access-requests/{request_id}/revoke", response_model=AccessRequestResponseModel
)
async def revoke_access_request(
    request_id: uuid.UUID,
    body: NoteModel,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    domains=Depends(get_domain_repository),
    users=Depends(get_user_repository),
):
    """The producing domain's owner revokes, or the grantee relinquishes."""
    view = await _found(request_id, access_requests)
    actor = await _actor(user, db)
    if not (
        can_decide(actor, view.producing_domain_id, view.requested_by)
        or can_relinquish(actor, view.grantee_user_id, view.grantee_domain_id)
    ):
        raise HTTPException(status_code=403, detail="You cannot revoke this access")
    _check_move(view.status, "revoke")
    await _moved(access_requests, view, "revoked", user.id, note=body.note)
    await _reconcile(reconcile, access_requests, domains, users, view)
    return _response(await access_requests.get(request_id))


# --- who reads a product --------------------------------------------------------------


@router.get("/data-products/{product_id}/access", response_model=ProductAccessModel)
async def get_product_access(
    product_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    products=Depends(get_get_data_product_use_case),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
    domains=Depends(get_domain_repository),
    users=Depends(get_user_repository),
):
    """The producing domain's members and admins see every grant, and who else
    reaches the data; anyone else, only their own and their domains' grants."""
    product = await products.execute(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    actor = await _actor(user, db)
    producing = actor.is_admin or product.domain_id in actor.member_of
    grants = [
        v
        for v in await access_requests.list_for_product(product_id)
        if v.status == "approved"
        and (
            producing
            or v.grantee_user_id == user.id
            or v.grantee_domain_id in actor.member_of
        )
    ]
    states = await access_requests.states_for_product(product_id)
    principals = await _principals_of(domains, users)
    per_grant = {v.id: principals(v) for v in grants}
    if not producing:
        visible = set().union(*per_grant.values()) if per_grant else set()
        states = [s for s in states if s.principal in visible]
    outside = []
    if producing:
        run = await access_requests.latest_run()
        outside = [
            g
            for g in (run.unmanaged.get(str(product_id), []) if run else [])
            if reaches_data(g["privilege"]) and g["principal"] != AZURE_CLIENT_ID
        ]
    return ProductAccessModel(
        grants=[_response(v, _states_for(v, states, per_grant[v.id])) for v in grants],
        states=[GrantStateModel.model_validate(s) for s in states],
        outside_platform=outside,
    )


# --- the reconcile pass, from the admin page ----------------------------------------


@router.post("/admin/access/reconcile", response_model=RunSummaryModel)
async def reconcile_access_now(
    dry_run: bool = False,
    force: bool = False,
    _: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
):
    """A full pass; `force` applies one the removal limit stopped."""
    return await reconcile.run(None, dry_run=dry_run, force=force)


@router.get("/admin/access/reconcile/latest", response_model=RunSummaryModel | None)
async def latest_reconcile(
    _: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)),
    access_requests: IAccessRequestRepository = Depends(get_access_request_repository),
):
    return await access_requests.latest_run()
