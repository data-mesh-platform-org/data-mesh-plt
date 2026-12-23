"""Requesting, deciding and inspecting read access to output ports."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.domain.entities.access_request import (
    AccessRequest,
    AccessRequestView,
    GrantState,
    RunSummary,
)
from backend.domain.entities.data_product import (
    ContractSummary,
    DataProduct,
    OutputPort,
)
from backend.domain.entities.domain import Domain
from backend.domain.entities.user import User
from backend.domain.interfaces.access_request_repository import LiveRequestExists
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.github_oidc import get_oidc_verifier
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
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.data_access.reconcile import Scope

NOW = datetime.now(tz=UTC)
PRODUCER = uuid.uuid4()
CONSUMER = uuid.uuid4()
PRODUCT_ID = uuid.uuid4()
CONTRACT_ID = uuid.uuid4()
REQUEST_ID = uuid.uuid4()
ANA = uuid.uuid4()
OLGA = uuid.uuid4()
OWNER, STEWARD, MEMBER = DomainRole.OWNER, DomainRole.STEWARD, DomainRole.MEMBER
PORT = f"/api/v1/data-products/{PRODUCT_ID}/output-ports/exposicao"
TERMS = {"usage": "Credit risk reporting only", "limitations": "No export"}


def _port(name, contract=CONTRACT_ID, version="1.2.0") -> OutputPort:
    """An output port; its contract, when it has one, is the producing domain's."""
    summary = ContractSummary("Exposicao", "active", "1.2.0", "Risco", PRODUCER)
    return OutputPort(name, contract, version, contract=contract and summary)


def _product(status="active", contract=CONTRACT_ID) -> DataProduct:
    return DataProduct(
        id=PRODUCT_ID,
        name="Exposicao",
        domain_id=PRODUCER,
        domain="Risco",
        domain_schema="risco",
        status=status,
        output_ports=[_port("exposicao", contract, "1.2.0" if contract else None)],
        created_at=NOW,
        updated_at=NOW,
    )


def _view(**kw) -> AccessRequestView:
    fields = {
        "id": REQUEST_ID,
        "product_id": PRODUCT_ID,
        "port_name": "exposicao",
        "contract_id": CONTRACT_ID,
        "grantee_user_id": ANA,
        "status": "pending",
        "requested_by": ANA,
        "created_at": NOW,
        "product_name": "Exposicao",
        "producing_domain_id": PRODUCER,
        "grantee_label": "ana",
        "requested_by_name": "ana",
    }
    return AccessRequestView(**(fields | kw))


def _request(**kw) -> AccessRequest:
    view = _view(**kw)
    return AccessRequest(
        **{name: getattr(view, name) for name in AccessRequest.__dataclass_fields__}
    )


class Ctx:
    def __init__(self):
        self.user = User(ANA, "ana", Email("ana@x.io"))
        # The caller's role in each of their domains.
        self.roles: dict[uuid.UUID, DomainRole] = {}
        self.product: DataProduct | None = _product()
        # The other products of the platform.
        self.others: list[DataProduct] = []
        self.snapshot: dict = {}
        self.published = True
        self.requests = AsyncMock()
        self.requests.list_for_product.return_value = []
        self.requests.get.return_value = _view()
        self.requests.create.return_value = _request()
        self.requests.transition.side_effect = lambda id, frm, to, *a, **k: _request(
            status=to
        )
        self.requests.states_for_product.return_value = []
        self.requests.states_for_products.return_value = []
        self.requests.latest_run.return_value = None
        self.reconcile = AsyncMock()
        self.reconcile.run.return_value = RunSummary(started_at=NOW, finished_at=NOW)
        self.domains = AsyncMock()
        self.domains.list.return_value = [
            Domain(
                PRODUCER,
                "Risco",
                schema_name="risco",
                databricks_identity={"dev": {"client_id": "r"}},
            ),
            Domain(
                CONSUMER,
                "Cobranca",
                schema_name="cobranca",
                databricks_identity={"dev": {"client_id": "c"}},
            ),
        ]
        self.domains.list_removed.return_value = []
        self.users = AsyncMock()
        self.users.list.return_value = [
            self.user,
            User(OLGA, "olga", Email("olga@x.io")),
        ]

    def be(self, roles=None, user_id=None, admin=False):
        """Someone with these domain roles."""
        role = UserRole.PLATFORM_ADMIN if admin else UserRole.USER
        self.user = User(user_id or ANA, "ana", Email("ana@x.io"), role=role)
        self.roles = roles or {}


@pytest.fixture
def ctx():
    ctx = Ctx()
    db = AsyncMock()
    db.fetch.side_effect = lambda *args: [
        {"domain_id": d, "role": r.value} for d, r in ctx.roles.items()
    ]
    products = AsyncMock()
    products.execute.side_effect = lambda _id: ctx.product
    every_product = AsyncMock()
    every_product.list.side_effect = lambda: [ctx.product, *ctx.others]
    contracts = AsyncMock()
    contracts.get_version_yaml.side_effect = lambda *_: yaml.safe_dump(ctx.snapshot)
    contracts.published_versions.side_effect = lambda refs: (
        dict.fromkeys(refs, PRODUCER) if ctx.published else {}
    )
    contracts.get_version_yamls.side_effect = lambda refs: {
        ref: yaml.safe_dump(ctx.snapshot) for ref in refs
    }
    app.dependency_overrides[get_current_user] = lambda: ctx.user
    app.dependency_overrides[get_db_connection] = lambda: db
    app.dependency_overrides[get_get_data_product_use_case] = lambda: products
    app.dependency_overrides[get_data_product_repository] = lambda: every_product
    app.dependency_overrides[get_data_contract_repository] = lambda: contracts
    app.dependency_overrides[get_access_request_repository] = lambda: ctx.requests
    app.dependency_overrides[get_reconcile_access] = lambda: ctx.reconcile
    app.dependency_overrides[get_domain_repository] = lambda: ctx.domains
    app.dependency_overrides[get_user_repository] = lambda: ctx.users
    yield ctx
    app.dependency_overrides.clear()


@pytest.fixture
def client(ctx):
    return TestClient(app)


def _request_access(client, **body):
    return client.post(
        f"{PORT}/access-requests", json={"grantee": "me", "reason": "x"} | body
    )


# --- requesting -------------------------------------------------------------------


def test_a_person_requests_for_themselves(client, ctx):
    response = _request_access(client)
    assert response.status_code == 201
    assert response.json()["id"] == str(REQUEST_ID)
    fields = ctx.requests.create.await_args.kwargs
    assert (
        fields["product_id"],
        fields["port_name"],
        fields["contract_id"],
        fields["grantee_user_id"],
        fields["grantee_domain_id"],
        fields["requested_by"],
        fields["role"],
        fields["terms_version"],
    ) == (PRODUCT_ID, "exposicao", CONTRACT_ID, ANA, None, ANA, "read", None)


def test_an_owner_requests_for_their_domain(client, ctx):
    ctx.be({CONSUMER: OWNER})
    response = _request_access(client, grantee={"domain_id": str(CONSUMER)})
    assert response.status_code == 201
    fields = ctx.requests.create.await_args.kwargs
    assert (fields["grantee_user_id"], fields["grantee_domain_id"]) == (None, CONSUMER)


def test_a_steward_of_another_domain_cannot_request_for_this_one(client, ctx):
    ctx.be({PRODUCER: STEWARD, CONSUMER: MEMBER})
    response = _request_access(client, grantee={"domain_id": str(CONSUMER)})
    assert (response.status_code, response.json()["detail"]) == (
        403,
        "Only an Owner or Steward of that domain can request for it",
    )
    ctx.requests.create.assert_not_awaited()


def test_a_member_cannot_request_for_their_domain(client, ctx):
    ctx.be({CONSUMER: MEMBER})
    response = _request_access(client, grantee={"domain_id": str(CONSUMER)})
    assert response.status_code == 403


def test_terms_accepted_at_the_ports_version(client, ctx):
    ctx.snapshot = {"description": TERMS}
    response = _request_access(client, accept_terms_version="1.2.0")
    assert response.status_code == 201
    fields = ctx.requests.create.await_args.kwargs
    assert fields["terms_version"] == "1.2.0"
    assert fields["terms_accepted_at"] is not None


def test_terms_not_accepted(client, ctx):
    ctx.snapshot = {"description": TERMS}
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        422,
        "Accept the contract's terms of use",
    )
    ctx.requests.create.assert_not_awaited()


def test_a_port_whose_data_is_not_in_databricks(client, ctx):
    ctx.snapshot = {"servers": [{"server": "app", "type": "postgres"}]}
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        422,
        "This port's data is not in Databricks, where the platform grants access",
    )
    ctx.requests.create.assert_not_awaited()


def test_a_port_also_in_databricks_can_be_requested(client, ctx):
    ctx.snapshot = {"servers": [{"type": "postgres"}, {"type": "databricks"}]}
    assert _request_access(client).status_code == 201


def test_a_contract_without_a_read_role(client, ctx):
    ctx.snapshot = {"roles": [{"role": "loader", "access": "write"}]}
    response = _request_access(client, role="loader")
    assert (response.status_code, response.json()["detail"]) == (
        422,
        "This contract offers no read access",
    )


def test_a_live_duplicate(client, ctx):
    ctx.requests.create.side_effect = LiveRequestExists()
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "A request for this port is already pending or approved",
    )


def test_an_approved_request_already_there(client, ctx):
    ctx.requests.list_for_product.return_value = [_view(status="approved")]
    assert _request_access(client).status_code == 409


def test_a_retired_product(client, ctx):
    ctx.product = _product(status="retired")
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "This product is retired",
    )


def test_a_deprecated_product_warns(client, ctx):
    ctx.product = _product(status="deprecated")
    response = _request_access(client)
    assert response.status_code == 201
    assert response.json()["warnings"] == ["This product is deprecated"]


def test_a_member_of_the_producing_domain_already_reads(client, ctx):
    ctx.be({PRODUCER: MEMBER})
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Your domain already reads this port",
    )


def test_a_port_whose_contract_is_not_approved(client, ctx):
    ctx.published = False
    response = _request_access(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "This port's contract is not approved yet",
    )
    ctx.requests.create.assert_not_awaited()


def test_an_unknown_port(client, ctx):
    response = client.post(
        f"/api/v1/data-products/{PRODUCT_ID}/output-ports/nope/access-requests",
        json={"grantee": "me"},
    )
    assert response.status_code == 404


def test_a_port_without_a_contract_cannot_be_requested(client, ctx):
    ctx.product = _product(contract=None)
    assert _request_access(client).status_code == 422


def test_a_renewal_links_the_access_it_renews(client, ctx):
    current = _view(status="approved", expires_at=NOW + timedelta(days=5))
    ctx.requests.list_for_product.return_value = [current]
    ctx.requests.get.side_effect = lambda id: current if id == REQUEST_ID else _view()
    response = _request_access(client, renews=str(REQUEST_ID))
    assert response.status_code == 201
    assert ctx.requests.create.await_args.kwargs["renews_id"] == REQUEST_ID


def test_a_renewal_before_the_window(client, ctx):
    current = _view(status="approved", expires_at=NOW + timedelta(days=40))
    ctx.requests.list_for_product.return_value = [current]
    ctx.requests.get.side_effect = lambda id: current
    response = _request_access(client, renews=str(REQUEST_ID))
    assert response.status_code == 409


# --- terms --------------------------------------------------------------------------


def test_the_terms_and_roles_of_a_port(client, ctx):
    ctx.snapshot = {
        "description": TERMS,
        "roles": [
            {"role": "analyst", "access": "read", "firstLevelApprovers": "CRO"},
            {"role": "loader", "access": "write"},
        ],
    }
    response = client.get(f"{PORT}/access-terms")
    assert response.status_code == 200
    assert response.json() == {
        "roles": [
            {
                "name": "analyst",
                "access": "read",
                "requestable": True,
                "first_level_approvers": "CRO",
            },
            {
                "name": "loader",
                "access": "write",
                "requestable": False,
                "first_level_approvers": "",
            },
        ],
        "terms": {
            "usage": "Credit risk reporting only",
            "limitations": "No export",
            "version": "1.2.0",
        },
        "tables": [
            "dev.g_risco.exposicao",
            "pre.g_risco.exposicao",
            "pro.g_risco.exposicao",
        ],
    }


def test_a_port_without_roles_or_terms(client, ctx):
    body = client.get(f"{PORT}/access-terms").json()
    assert body == {
        "roles": [
            {
                "name": "read",
                "access": "read",
                "requestable": True,
                "first_level_approvers": "",
            }
        ],
        "terms": None,
        "tables": [
            "dev.g_risco.exposicao",
            "pre.g_risco.exposicao",
            "pro.g_risco.exposicao",
        ],
    }


def test_the_tables_a_request_gives_are_the_requested_ports_only(client, ctx):
    """Where the contract says they are, else by the platform's convention."""
    ctx.product.output_ports += (_port("limites", version="2.0.0"),)
    ctx.snapshot = {
        "schema": [{"name": "saldo"}, {"name": "atraso"}],
        "servers": [
            {
                "type": "databricks",
                "environment": "pro",
                "catalog": "risco_pro",
                "schema": "credito",
            }
        ],
    }
    body = client.get(f"{PORT}/access-terms").json()
    assert body["tables"] == [
        "dev.g_risco.saldo",
        "pre.g_risco.saldo",
        "risco_pro.credito.saldo",
        "dev.g_risco.atraso",
        "pre.g_risco.atraso",
        "risco_pro.credito.atraso",
    ]


def _in_pro(schema):
    return {
        "servers": [
            {
                "type": "databricks",
                "environment": "pro",
                "catalog": "pro",
                "schema": schema,
            }
        ]
    }


CONVENTION = ["dev.g_risco.exposicao", "pre.g_risco.exposicao"]


def test_a_table_of_another_domains_product_is_not_among_them(client, ctx):
    """No approval opens it, so the request does not offer it."""
    other = _product()
    other.id, other.domain_id = uuid.uuid4(), CONSUMER
    other.repo_url = "https://github.com/org/dp-cobranca-fila"
    ctx.others = [other]
    ctx.snapshot = _in_pro("cobranca_fila")
    assert client.get(f"{PORT}/access-terms").json()["tables"] == CONVENTION


def test_a_working_schema_of_any_domain_is_not_among_them(client, ctx):
    for schema in ("s_risco", "b_cobranca"):
        ctx.snapshot = _in_pro(schema)
        assert client.get(f"{PORT}/access-terms").json()["tables"] == CONVENTION


def test_a_table_only_an_unapproved_contract_names_is_not_among_them(client, ctx):
    ctx.snapshot = _in_pro("credito")
    ctx.published = False
    assert client.get(f"{PORT}/access-terms").json()["tables"] == CONVENTION


# --- lists --------------------------------------------------------------------------


def test_the_inbox_of_an_admin_covers_every_domain(client, ctx):
    ctx.be(admin=True)
    ctx.requests.list_pending_for_domains.return_value = [_view()]
    response = client.get("/api/v1/access-requests?inbox=true")
    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == [str(REQUEST_ID)]
    (domain_ids,) = ctx.requests.list_pending_for_domains.await_args.args
    assert set(domain_ids) == {PRODUCER, CONSUMER}


def test_the_inbox_of_an_owner_leaves_out_their_own_requests(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    mine = _view(id=uuid.uuid4(), requested_by=OLGA)
    ctx.requests.list_pending_for_domains.return_value = [_view(), mine]
    body = client.get("/api/v1/access-requests?inbox=true").json()
    assert [r["id"] for r in body] == [str(REQUEST_ID)]
    ctx.requests.list_pending_for_domains.assert_awaited_once_with([PRODUCER])


def test_an_owner_decides_only_on_the_domains_they_own(client, ctx):
    ctx.be({PRODUCER: OWNER, CONSUMER: STEWARD}, user_id=OLGA)
    ctx.requests.list_pending_for_domains.return_value = [_view()]
    body = client.get("/api/v1/access-requests?inbox=true").json()
    assert [r["id"] for r in body] == [str(REQUEST_ID)]
    ctx.requests.list_pending_for_domains.assert_awaited_once_with([PRODUCER])


def test_the_inbox_of_a_steward_is_empty(client, ctx):
    ctx.be({PRODUCER: STEWARD})
    assert client.get("/api/v1/access-requests?inbox=true").json() == []


def test_mine(client, ctx):
    ctx.be({CONSUMER: STEWARD})
    approved = _view(status="approved")
    ctx.requests.list_for_user.return_value = [approved]
    ctx.requests.states_for_products.return_value = [
        GrantState(PRODUCT_ID, "exposicao", "dev", "dev.s.t", "ana@x.io", "applied"),
        GrantState(PRODUCT_ID, "exposicao", "dev", "dev.s.t", "bob@x.io", "applied"),
    ]
    body = client.get("/api/v1/access-requests?mine=true").json()
    ctx.requests.list_for_user.assert_awaited_once_with(ANA, [CONSUMER])
    assert [s["principal"] for s in body[0]["states"]] == ["ana@x.io"]


def test_a_list_needs_inbox_or_mine(client, ctx):
    assert client.get("/api/v1/access-requests").status_code == 422


# --- decisions ------------------------------------------------------------------------


def _decide(client, action, body=None):
    return client.post(f"/api/v1/access-requests/{REQUEST_ID}/{action}", json=body or {})


def _in_ninety_days(at):
    """Counted from now: NOW is when the module was read, long before in a slow run."""
    return abs(at - datetime.now(UTC) - timedelta(days=90)) < timedelta(minutes=1)


def test_an_owner_approves_for_ninety_days(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    response = _decide(client, "approve", {"valid_days": 90})
    assert response.status_code == 200
    args, kwargs = ctx.requests.transition.await_args
    assert args == (REQUEST_ID, "pending", "approved", OLGA)
    assert _in_ninety_days(kwargs["expires_at"])
    ctx.reconcile.run.assert_awaited_once_with(Scope(PRODUCT_ID, "exposicao"))


def test_approval_defaults_to_ninety_days(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    assert _decide(client, "approve").status_code == 200
    assert _in_ninety_days(ctx.requests.transition.await_args.kwargs["expires_at"])


def test_no_expiry_is_for_admins(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    assert _decide(client, "approve", {"valid_days": None}).status_code == 422
    ctx.be(admin=True, user_id=OLGA)
    assert _decide(client, "approve", {"valid_days": None}).status_code == 200
    assert ctx.requests.transition.await_args.kwargs["expires_at"] is None


def test_the_requester_cannot_approve_their_own_request(client, ctx):
    ctx.be({PRODUCER: OWNER})
    assert _decide(client, "approve").status_code == 403
    ctx.requests.transition.assert_not_awaited()


def test_an_owner_of_another_domain_cannot_approve(client, ctx):
    ctx.be({CONSUMER: OWNER}, user_id=OLGA)
    assert _decide(client, "approve").status_code == 403


def test_a_concurrent_decision_answers_409(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    ctx.requests.transition.side_effect = None
    ctx.requests.transition.return_value = None
    assert _decide(client, "approve").status_code == 409
    ctx.reconcile.run.assert_not_awaited()


def test_approving_a_decided_request(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    ctx.requests.get.return_value = _view(status="rejected")
    response = _decide(client, "approve")
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Cannot approve a rejected request",
    )


def test_an_unknown_request(client, ctx):
    ctx.requests.get.return_value = None
    assert _decide(client, "cancel").status_code == 404


def test_a_failed_reconcile_still_answers_200(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    ctx.reconcile.run.side_effect = RuntimeError("Databricks is down")
    assert _decide(client, "approve").status_code == 200
    rows = ctx.requests.record_states.await_args.args[0]
    assert {(r.principal, r.result) for r in rows} == {("ana@x.io", "error")}


def test_reject_needs_a_note(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    assert _decide(client, "reject").status_code == 422
    assert _decide(client, "reject", {"note": "  "}).status_code == 422
    response = _decide(client, "reject", {"note": "No business need"})
    assert response.status_code == 200
    assert ctx.requests.transition.await_args.kwargs["note"] == "No business need"
    ctx.reconcile.run.assert_not_awaited()


def test_the_owner_revokes(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    ctx.requests.get.return_value = _view(status="approved")
    assert _decide(client, "revoke").status_code == 200
    args = ctx.requests.transition.await_args.args
    assert args == (REQUEST_ID, "approved", "revoked", OLGA)
    ctx.reconcile.run.assert_awaited_once_with(Scope(PRODUCT_ID, "exposicao"))


def test_the_grantee_relinquishes(client, ctx):
    ctx.requests.get.return_value = _view(status="approved")
    assert _decide(client, "revoke").status_code == 200


def test_a_stranger_cannot_revoke(client, ctx):
    ctx.be(user_id=uuid.uuid4())
    ctx.requests.get.return_value = _view(status="approved")
    assert _decide(client, "revoke").status_code == 403


def test_the_requester_cancels(client, ctx):
    assert _decide(client, "cancel").status_code == 200
    args = ctx.requests.transition.await_args.args
    assert args == (REQUEST_ID, "pending", "cancelled", ANA)
    ctx.reconcile.run.assert_awaited_once()


def test_someone_else_cannot_cancel(client, ctx):
    ctx.be({PRODUCER: OWNER}, user_id=OLGA)
    assert _decide(client, "cancel").status_code == 403


# --- product access ----------------------------------------------------------------


def _states():
    return [
        GrantState(PRODUCT_ID, "exposicao", "dev", "dev.s.t", "ana@x.io", "applied"),
        GrantState(PRODUCT_ID, "exposicao", "dev", "dev.s.t", "c", "waiting_for_table"),
        GrantState(PRODUCT_ID, "exposicao", "dev", "dev.s.t", "bob@x.io", "applied"),
    ]


def _access_world(ctx):
    ctx.requests.list_for_product.return_value = [
        _view(status="approved"),
        _view(
            id=uuid.uuid4(),
            status="approved",
            grantee_user_id=None,
            grantee_domain_id=CONSUMER,
            grantee_label="Cobranca",
        ),
        _view(id=uuid.uuid4(), status="approved", grantee_user_id=uuid.uuid4()),
        _view(id=uuid.uuid4(), status="pending"),
    ]
    ctx.requests.states_for_product.return_value = _states()
    ctx.requests.latest_run.return_value = RunSummary(
        started_at=NOW,
        unmanaged={
            str(PRODUCT_ID): [
                {"securable": "dev", "principal": "x", "privilege": "USE_CATALOG"},
                {"securable": "dev", "principal": "x", "privilege": "SELECT"},
                {"securable": "dev", "principal": "backend", "privilege": "MANAGE"},
            ]
        },
    )


def test_the_producing_domain_sees_every_grant(client, ctx):
    ctx.be({PRODUCER: MEMBER}, user_id=OLGA)
    _access_world(ctx)
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}/access").json()
    assert len(body["grants"]) == 3
    assert len(body["states"]) == 3


def test_outside_the_platform_is_who_else_reaches_the_data(client, ctx, monkeypatch):
    """Not what opens a catalog without reading it, nor the platform itself."""
    monkeypatch.setattr(
        "backend.interface.routers.access_requests.AZURE_CLIENT_ID", "backend"
    )
    ctx.be({PRODUCER: MEMBER}, user_id=OLGA)
    _access_world(ctx)
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}/access").json()
    assert body["outside_platform"] == [
        {"securable": "dev", "principal": "x", "privilege": "SELECT"}
    ]


def test_a_consumer_sees_only_their_own_and_their_domains(client, ctx):
    ctx.be({CONSUMER: STEWARD})
    _access_world(ctx)
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}/access").json()
    assert {g["grantee_label"] for g in body["grants"]} == {"ana", "Cobranca"}
    assert {s["principal"] for s in body["states"]} == {"ana@x.io", "c"}
    assert body["outside_platform"] == []


def test_the_access_of_an_unknown_product(client, ctx):
    ctx.product = None
    response = client.get(f"/api/v1/data-products/{PRODUCT_ID}/access")
    assert response.status_code == 404


# --- reconcile endpoints -----------------------------------------------------------


class _Verifier:
    def verify(self, token, workflow):
        assert workflow == "access-reconcile.yml"
        return {}


def test_the_internal_reconcile_needs_a_token(client, ctx):
    app.dependency_overrides[get_oidc_verifier] = lambda: _Verifier()
    response = client.post("/api/v1/internal/access/reconcile")
    assert response.status_code == 401
    ctx.reconcile.run.assert_not_awaited()


def test_the_internal_reconcile_runs_a_full_pass(client, ctx):
    app.dependency_overrides[get_oidc_verifier] = lambda: _Verifier()
    response = client.post(
        "/api/v1/internal/access/reconcile?dry_run=true",
        headers={"Authorization": "Bearer t"},
    )
    assert response.status_code == 200
    assert response.json()["stopped"] is False
    ctx.reconcile.run.assert_awaited_once_with(None, dry_run=True, force=False)


def test_only_an_admin_reconciles_from_the_ui(client, ctx):
    ctx.be({PRODUCER: OWNER})
    response = client.post("/api/v1/admin/access/reconcile?force=true")
    assert response.status_code == 403
    ctx.be(admin=True)
    response = client.post("/api/v1/admin/access/reconcile?force=true")
    assert response.status_code == 200
    ctx.reconcile.run.assert_awaited_once_with(None, dry_run=False, force=True)


def test_the_latest_run(client, ctx):
    ctx.be(admin=True)
    assert client.get("/api/v1/admin/access/reconcile/latest").json() is None
    ctx.requests.latest_run.return_value = RunSummary(
        started_at=NOW, stopped=True, stop_reason="Would remove 60 of 100"
    )
    body = client.get("/api/v1/admin/access/reconcile/latest").json()
    assert (body["stopped"], body["stop_reason"]) == (True, "Would remove 60 of 100")
