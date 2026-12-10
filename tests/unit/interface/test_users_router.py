"""Who edits a user, and what an email change does to their Databricks grants."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from backend.domain.entities.user import User
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_access_request_repository,
    get_data_product_repository,
    get_get_user_use_case,
    get_reconcile_access,
    get_update_user_use_case,
)
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.data_access.reconcile import Scope

ANA = User(uuid.uuid4(), "Ana", Email("ana@example.com"), role=UserRole.DATA_CONSUMER)
ADMIN = User(
    uuid.uuid4(), "Root", Email("root@example.com"), role=UserRole.PLATFORM_ADMIN
)
DOMAIN_ID = uuid.uuid4()
READ_PRODUCT = uuid.uuid4()
DOMAIN_PRODUCT = uuid.uuid4()


def _returning(value):
    # A lambda's default argument would read to FastAPI as a request parameter.
    return lambda: value


class Ctx:
    """The PUT route with its dependencies mocked: `caller` edits ANA."""

    def __init__(self, caller, *, target=ANA, member_of=(), mine=(), products=()):
        self.target = target
        self.get = AsyncMock()
        self.get.execute.return_value = target
        self.update = AsyncMock()
        self.update.execute.side_effect = self._save
        self.db = AsyncMock()
        self.db.fetch.side_effect = lambda *a: [{"domain_id": d} for d in member_of]
        self.requests = AsyncMock()
        self.requests.list_for_user.return_value = list(mine)
        self.reconcile = AsyncMock()
        self.products = AsyncMock()
        self.products.list.return_value = list(products)
        overrides = {
            get_current_user: caller,
            get_get_user_use_case: self.get,
            get_update_user_use_case: self.update,
            get_db_connection: self.db,
            get_access_request_repository: self.requests,
            get_reconcile_access: self.reconcile,
            get_data_product_repository: self.products,
        }
        for dependency, value in overrides.items():
            app.dependency_overrides[dependency] = _returning(value)
        self.client = TestClient(app)

    async def _save(self, user_id, name, email):
        if self.target is None:
            return None
        t = self.target
        email = Email(email) if email else t.email
        return User(t.id, name or t.name, email, role=t.role)

    def put(self, **body):
        user_id = self.target.id if self.target else uuid.uuid4()
        return self.client.put(f"/api/v1/users/{user_id}", json=body)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _request(product_id, port, status="approved", grantee=ANA.id):
    return SimpleNamespace(
        product_id=product_id, port_name=port, status=status, grantee_user_id=grantee
    )


@pytest.mark.parametrize(
    "role", [UserRole.DATA_CONSUMER, UserRole.DATA_OWNER, UserRole.DATA_STEWARD]
)
def test_only_an_admin_edits_someone_else(role):
    bruno = User(uuid.uuid4(), "Bruno", Email("bruno@example.com"), role=role)
    ctx = Ctx(bruno)
    resp = ctx.put(email="bruno@example.com")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "You can only edit your own account"
    ctx.update.execute.assert_not_awaited()


def test_a_person_renames_themselves():
    ctx = Ctx(ANA)
    resp = ctx.put(username="Ana Ribeiro", email="ana@example.com")
    assert resp.status_code == 200
    assert resp.json()["username"] == "Ana Ribeiro"


def test_a_person_cannot_change_their_own_email():
    ctx = Ctx(ANA)
    resp = ctx.put(email="someone.else@example.com")
    assert resp.status_code == 403
    assert resp.json()["detail"] == (
        "Only an admin can change an email: Databricks grants go to it"
    )
    ctx.update.execute.assert_not_awaited()
    ctx.reconcile.run.assert_not_awaited()


def test_an_admin_changes_an_email_and_the_grants_follow_it():
    domain_product = SimpleNamespace(id=DOMAIN_PRODUCT, domain_id=DOMAIN_ID)
    other_product = SimpleNamespace(id=uuid.uuid4(), domain_id=uuid.uuid4())
    ctx = Ctx(
        ADMIN,
        member_of=[DOMAIN_ID],
        mine=[
            _request(READ_PRODUCT, "orders"),
            _request(uuid.uuid4(), "pending", status="pending"),
            _request(uuid.uuid4(), "theirs", grantee=None),
        ],
        products=[domain_product, other_product],
    )
    assert ctx.put(email="ana.ribeiro@example.com").status_code == 200
    ctx.requests.list_for_user.assert_awaited_once_with(ANA.id, ())
    runs = [(c.args, c.kwargs) for c in ctx.reconcile.run.await_args_list]
    assert runs == [
        ((Scope(READ_PRODUCT, "orders"),), {"retired": {"ana@example.com"}}),
        ((Scope(DOMAIN_PRODUCT),), {"retired": {"ana@example.com"}}),
    ]


def test_a_rename_moves_no_grant():
    ctx = Ctx(ADMIN, mine=[_request(READ_PRODUCT, "orders")])
    assert ctx.put(username="Ana R").status_code == 200
    ctx.reconcile.run.assert_not_awaited()


def test_a_failed_reconcile_does_not_undo_the_change():
    ctx = Ctx(ADMIN, mine=[_request(READ_PRODUCT, "orders")])
    ctx.reconcile.run.side_effect = RuntimeError("Databricks down")
    resp = ctx.put(email="ana.ribeiro@example.com")
    assert resp.status_code == 200
    assert resp.json()["email"] == "ana.ribeiro@example.com"


def test_editing_a_missing_user_is_404():
    ctx = Ctx(ADMIN, target=None)
    assert ctx.put(username="x").status_code == 404
    ctx.update.execute.assert_not_awaited()


def test_an_invalid_email_is_400():
    ctx = Ctx(ADMIN)
    ctx.update.execute.side_effect = ValueError("Invalid email address: bad")
    assert ctx.put(email="bad").status_code == 400
    ctx.reconcile.run.assert_not_awaited()
