import logging
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.domain.entities.domain import Domain, DomainMember
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_add_domain_member_use_case,
    get_create_domain_use_case,
    get_data_contract_repository,
    get_delete_domain_use_case,
    get_domain_repository,
    get_github_client,
    get_list_domains_use_case,
    get_remove_domain_member_use_case,
    get_update_domain_member_use_case,
    get_update_domain_use_case,
)
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.domain.names import DomainNameTaken

NOW = datetime.now(tz=timezone.utc)
DOMAIN_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


def _domain(**kw) -> Domain:
    return Domain(
        id=kw.get("id", DOMAIN_ID),
        name=kw.get("name", "Commerce"),
        schema_name=kw.get("schema_name", "commerce"),
        description=kw.get("description", ""),
        members=kw.get("members", []),
        contract_count=kw.get("contract_count", 0),
        created_at=NOW,
        updated_at=NOW,
    )


def _member() -> DomainMember:
    return DomainMember(user_id=USER_ID, username="alice", role=DomainRole.MEMBER)


def _admin() -> User:
    return User(
        id=USER_ID,
        name="Admin",
        email=Email("admin@example.com"),
        role=UserRole.PLATFORM_ADMIN,
    )


@pytest.fixture
def admin_client():
    mock_db = AsyncMock()
    app.dependency_overrides[get_current_user] = lambda: _admin()
    app.dependency_overrides[get_db_connection] = lambda: mock_db
    app.dependency_overrides[get_github_client] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_list_domains(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [_domain()]
    app.dependency_overrides[get_list_domains_use_case] = lambda: mock_uc
    resp = admin_client.get("/api/v1/domains")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert (data[0]["name"], data[0]["schema_name"]) == ("Commerce", "commerce")


def test_list_domains_empty(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = []
    app.dependency_overrides[get_list_domains_use_case] = lambda: mock_uc
    resp = admin_client.get("/api/v1/domains")
    assert resp.status_code == 200
    assert resp.json() == []


def test_create_domain(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _domain(name="Finance")
    app.dependency_overrides[get_create_domain_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/domains", json={"name": "Finance"})
    assert resp.status_code == 201
    assert resp.json()["name"] == "Finance"


def test_create_domain_with_owner(admin_client):
    mock_uc = AsyncMock()
    owner = DomainMember(USER_ID, "alice", DomainRole.OWNER)
    mock_uc.execute.return_value = _domain(name="Ops", members=[owner])
    app.dependency_overrides[get_create_domain_use_case] = lambda: mock_uc
    resp = admin_client.post(
        "/api/v1/domains",
        json={"name": "Ops", "description": "Operations", "owner_id": str(USER_ID)},
    )
    assert resp.status_code == 201
    assert mock_uc.execute.await_args.kwargs["owner_id"] == USER_ID
    assert resp.json()["members"] == [
        {"user_id": str(USER_ID), "username": "alice", "role": "owner"}
    ]
    assert not {"owner_id", "owner_username"} & set(resp.json())


@pytest.mark.parametrize(
    ("error", "status"),
    [(DomainNameTaken("taken"), 409), (ValueError("no letters"), 400)],
)
def test_a_refused_domain_name_says_why(admin_client, error, status):
    mock_uc = MagicMock()
    mock_uc.repository.get_by_id = AsyncMock(return_value=_domain(name="Old"))
    mock_uc.execute = AsyncMock(side_effect=error)
    app.dependency_overrides[get_create_domain_use_case] = lambda: mock_uc
    app.dependency_overrides[get_update_domain_use_case] = lambda: mock_uc
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    created = admin_client.post("/api/v1/domains", json={"name": "X"})
    renamed = admin_client.put(f"/api/v1/domains/{DOMAIN_ID}", json={"name": "X"})
    for resp in (created, renamed):
        assert (resp.status_code, resp.json()["detail"]) == (status, str(error))


def test_update_domain(admin_client):
    existing = _domain(name="Old")
    updated = _domain(name="New")
    mock_uc = MagicMock()
    mock_uc.repository.get_by_id = AsyncMock(return_value=existing)
    mock_uc.execute = AsyncMock(return_value=updated)
    app.dependency_overrides[get_update_domain_use_case] = lambda: mock_uc
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    resp = admin_client.put(f"/api/v1/domains/{DOMAIN_ID}", json={"name": "New"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "New"


def test_update_domain_not_found(admin_client):
    mock_uc = MagicMock()
    mock_uc.repository.get_by_id = AsyncMock(return_value=None)
    app.dependency_overrides[get_update_domain_use_case] = lambda: mock_uc
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    resp = admin_client.put(f"/api/v1/domains/{uuid.uuid4()}", json={"name": "X"})
    assert resp.status_code == 404


def test_update_domain_execute_returns_none(admin_client):
    existing = _domain(name="Old")
    mock_uc = MagicMock()
    mock_uc.repository.get_by_id = AsyncMock(return_value=existing)
    mock_uc.execute = AsyncMock(return_value=None)
    app.dependency_overrides[get_update_domain_use_case] = lambda: mock_uc
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    resp = admin_client.put(f"/api/v1/domains/{DOMAIN_ID}", json={"name": "X"})
    assert resp.status_code == 404


def test_delete_domain(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = True
    app.dependency_overrides[get_delete_domain_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}")
    assert resp.status_code == 204


def test_deleting_a_domain_names_who_deleted_it(admin_client):
    use_case = AsyncMock()
    app.dependency_overrides[get_delete_domain_use_case] = lambda: use_case
    admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}")
    use_case.execute.assert_awaited_once_with(DOMAIN_ID, USER_ID)


def test_delete_domain_not_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = False
    app.dependency_overrides[get_delete_domain_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/domains/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_delete_domain_conflict(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.side_effect = ValueError("Has contracts")
    app.dependency_overrides[get_delete_domain_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}")
    assert resp.status_code == 409


def test_add_domain_member(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _member()
    app.dependency_overrides[get_add_domain_member_use_case] = lambda: mock_uc
    resp = admin_client.post(
        f"/api/v1/domains/{DOMAIN_ID}/members",
        json={"user_id": str(USER_ID), "role": "member"},
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "member"


def test_update_domain_member(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _member()
    app.dependency_overrides[get_update_domain_member_use_case] = lambda: mock_uc
    resp = admin_client.patch(
        f"/api/v1/domains/{DOMAIN_ID}/members/{USER_ID}",
        json={"role": "steward"},
    )
    assert resp.status_code == 200
    assert resp.json()["username"] == "alice"


@pytest.mark.parametrize("role", list(DomainRole))
def test_a_member_gets_each_role_of_the_domain(admin_client, role):
    use_case = AsyncMock()
    use_case.execute.return_value = DomainMember(USER_ID, "alice", role)
    app.dependency_overrides[get_update_domain_member_use_case] = lambda: use_case
    resp = admin_client.patch(
        f"/api/v1/domains/{DOMAIN_ID}/members/{USER_ID}", json={"role": role.value}
    )
    assert (resp.status_code, resp.json()["role"]) == (200, role.value)
    assert use_case.execute.await_args.kwargs["role"] is role


@pytest.mark.parametrize("role", ["boss", "maintainer"])
@pytest.mark.parametrize("verb", ["post", "patch"])
def test_an_unknown_member_role_is_422(admin_client, verb, role):
    use_case = AsyncMock()
    use_case.execute.return_value = _member()
    path = f"/api/v1/domains/{DOMAIN_ID}/members"
    body = {"role": role}
    if verb == "post":
        app.dependency_overrides[get_add_domain_member_use_case] = lambda: use_case
        body["user_id"] = str(USER_ID)
    else:
        app.dependency_overrides[get_update_domain_member_use_case] = lambda: use_case
        path += f"/{USER_ID}"
    assert getattr(admin_client, verb)(path, json=body).status_code == 422
    use_case.execute.assert_not_awaited()


def test_remove_domain_member(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = None
    app.dependency_overrides[get_remove_domain_member_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}/members/{USER_ID}")
    assert resp.status_code == 204


# --- Databricks identity state ---


def test_list_domains_reports_no_identity(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [_domain()]
    app.dependency_overrides[get_list_domains_use_case] = lambda: mock_uc
    data = admin_client.get("/api/v1/domains").json()
    assert data[0]["identity_status"] == "none"
    assert data[0]["databricks_client_id"] is None


def test_list_domains_reports_ready_identity(admin_client):
    domain = _domain()
    domain.databricks_identity = {"dev": {"client_id": "app-id-1"}}
    domain.identity_requested_at = NOW
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [domain]
    app.dependency_overrides[get_list_domains_use_case] = lambda: mock_uc
    data = admin_client.get("/api/v1/domains").json()
    assert data[0]["identity_status"] == "ready"
    assert data[0]["databricks_client_id"] == "app-id-1"


def test_list_domains_reports_pending_identity(admin_client):
    domain = _domain()
    domain.identity_requested_at = NOW
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [domain]
    app.dependency_overrides[get_list_domains_use_case] = lambda: mock_uc
    data = admin_client.get("/api/v1/domains").json()
    assert data[0]["identity_status"] == "pending"


# --- The identity workflow: dispatched on creation, retried by an admin ---

PLATFORM_REPO = "data-mesh-platform-org/data-mesh-plt"


def _github(error: Exception | None = None) -> MagicMock:
    github = MagicMock()
    github.dispatch_workflow = AsyncMock(side_effect=error)
    return github


def _create_use_case() -> MagicMock:
    use_case = MagicMock()
    use_case.execute = AsyncMock(return_value=_domain(name="Finance"))
    use_case.repository.mark_identity_requested = AsyncMock()
    return use_case


def test_create_domain_dispatches_and_marks_requested(admin_client):
    use_case, github = _create_use_case(), _github()
    app.dependency_overrides[get_create_domain_use_case] = lambda: use_case
    app.dependency_overrides[get_github_client] = lambda: github
    resp = admin_client.post("/api/v1/domains", json={"name": "Finance"})
    assert resp.status_code == 201
    assert resp.json()["identity_status"] == "pending"
    mark = use_case.repository.mark_identity_requested
    mark.assert_awaited_once()
    assert mark.await_args.args[0] == DOMAIN_ID
    github.dispatch_workflow.assert_awaited_once_with(
        PLATFORM_REPO, "domain-identities.yml"
    )


def test_create_domain_without_github_creates_it(admin_client):
    use_case = _create_use_case()
    app.dependency_overrides[get_create_domain_use_case] = lambda: use_case
    resp = admin_client.post("/api/v1/domains", json={"name": "Finance"})
    assert resp.status_code == 201
    assert resp.json()["identity_status"] == "none"
    use_case.repository.mark_identity_requested.assert_not_awaited()


def test_create_domain_dispatch_failure_still_creates(admin_client, caplog):
    request = httpx.Request("POST", "https://api.github.com/x")
    error = httpx.HTTPStatusError(
        "403", request=request, response=httpx.Response(403, request=request)
    )
    use_case, github = _create_use_case(), _github(error)
    app.dependency_overrides[get_create_domain_use_case] = lambda: use_case
    app.dependency_overrides[get_github_client] = lambda: github
    with caplog.at_level(logging.WARNING):
        resp = admin_client.post("/api/v1/domains", json={"name": "Finance"})
    assert resp.status_code == 201
    assert resp.json()["identity_status"] == "pending"
    assert "identity workflow" in caplog.text


def _ana() -> User:
    return User(id=USER_ID, name="Ana", email=Email("ana@example.com"))


@pytest.fixture
def domain_repo():
    repo = AsyncMock()
    repo.get_by_id.return_value = _domain()
    app.dependency_overrides[get_domain_repository] = lambda: repo
    return repo


def test_retry_requires_admin(admin_client, domain_repo):
    app.dependency_overrides[get_current_user] = lambda: _ana()
    app.dependency_overrides[get_github_client] = lambda: _github()
    resp = admin_client.post(f"/api/v1/domains/{DOMAIN_ID}/identity/retry")
    assert resp.status_code == 403
    domain_repo.mark_identity_requested.assert_not_awaited()


def test_retry_dispatches(admin_client, domain_repo):
    github = _github()
    app.dependency_overrides[get_github_client] = lambda: github
    resp = admin_client.post(f"/api/v1/domains/{DOMAIN_ID}/identity/retry")
    assert resp.status_code == 202
    domain_repo.mark_identity_requested.assert_awaited_once()
    github.dispatch_workflow.assert_awaited_once_with(
        PLATFORM_REPO, "domain-identities.yml"
    )


def test_retry_without_github_503(admin_client, domain_repo):
    resp = admin_client.post(f"/api/v1/domains/{DOMAIN_ID}/identity/retry")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "GitHub is not configured"


def test_retry_dispatch_failure_502(admin_client, domain_repo):
    app.dependency_overrides[get_github_client] = lambda: _github(
        RuntimeError("GitHub API 404: Not Found")
    )
    resp = admin_client.post(f"/api/v1/domains/{DOMAIN_ID}/identity/retry")
    assert resp.status_code == 502
    assert resp.json()["detail"].startswith("Could not start the identity workflow:")


def test_retry_unknown_domain_404(admin_client, domain_repo):
    domain_repo.get_by_id.return_value = None
    app.dependency_overrides[get_github_client] = lambda: _github()
    resp = admin_client.post(f"/api/v1/domains/{DOMAIN_ID}/identity/retry")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Domain not found"


def test_create_domain_mark_failure_reports_no_identity(admin_client):
    use_case, github = _create_use_case(), _github()
    use_case.repository.mark_identity_requested.side_effect = RuntimeError("db down")
    app.dependency_overrides[get_create_domain_use_case] = lambda: use_case
    app.dependency_overrides[get_github_client] = lambda: github
    resp = admin_client.post("/api/v1/domains", json={"name": "Finance"})
    assert resp.status_code == 201
    assert resp.json()["identity_status"] == "none"
    github.dispatch_workflow.assert_not_awaited()


# ── Access follows the domain ──────────────────────────────────────────────


def _products_of(domain_id, n=2):
    from backend.domain.entities.data_product import DataProduct, OutputPort

    return [
        DataProduct(
            id=uuid.uuid4(),
            name=f"P{i}",
            domain_id=domain_id,
            output_ports=[OutputPort("o")],
        )
        for i in range(n)
    ]


def _deletable(spies, contract_count=0, result=True):
    repo = AsyncMock()
    repo.get_by_id.return_value = _domain(contract_count=contract_count)
    app.dependency_overrides[get_domain_repository] = lambda: repo
    use_case = AsyncMock()
    if isinstance(result, Exception):
        use_case.execute.side_effect = result
    else:
        use_case.execute.side_effect = spies.record("delete", result)
    app.dependency_overrides[get_delete_domain_use_case] = lambda: use_case


def test_deleting_a_domain_revokes_and_reconciles_before_the_delete(admin_client):
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    elsewhere = uuid.uuid4()
    spies = AccessSpies(
        products=_products_of(uuid.uuid4()), pairs=[(elsewhere, "exposicao")]
    ).install()
    _deletable(spies)
    assert admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}").status_code == 204
    assert spies.names() == ["revoke", "reconcile", "delete"]
    assert spies.calls[0][1] == {"domain_id": DOMAIN_ID, "reason": "Domain removed"}
    assert spies.calls[1][1] == Scope(elsewhere, "exposicao")


@pytest.mark.parametrize("in_use", ["products", "contracts"])
def test_a_domain_still_in_use_keeps_its_access(admin_client, in_use):
    from tests.unit.interface.access_spies import AccessSpies

    products = _products_of(DOMAIN_ID) if in_use == "products" else []
    spies = AccessSpies(products=products).install()
    _deletable(
        spies,
        contract_count=1 if in_use == "contracts" else 0,
        result=ValueError("Still in use"),
    )
    assert admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}").status_code == 409
    assert spies.names() == []


def test_a_failed_reconcile_does_not_block_deleting_a_domain(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies(
        pairs=[(uuid.uuid4(), "p")], reconcile_error=RuntimeError("down")
    ).install()
    _deletable(spies)
    assert admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}").status_code == 204
    assert spies.names() == ["revoke", "reconcile", "delete"]


def test_deleting_a_domain_starts_the_identity_workflow(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    _deletable(spies)
    github = _github()
    github.dispatch_workflow.side_effect = spies.record("dispatch", None)
    app.dependency_overrides[get_github_client] = lambda: github
    assert admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}").status_code == 204
    # Once the deletion is recorded: the run reads it from the platform.
    assert spies.names() == ["revoke", "delete", "dispatch"]
    github.dispatch_workflow.assert_awaited_once_with(
        PLATFORM_REPO, "domain-identities.yml"
    )


@pytest.mark.parametrize(
    ("result", "status"), [(False, 404), (ValueError("Still in use"), 409)]
)
def test_a_domain_not_deleted_starts_no_workflow(admin_client, result, status):
    from tests.unit.interface.access_spies import AccessSpies

    _deletable(AccessSpies().install(), result=result)
    github = _github()
    app.dependency_overrides[get_github_client] = lambda: github
    assert admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}").status_code == status
    github.dispatch_workflow.assert_not_awaited()


def test_a_failed_dispatch_does_not_undo_deleting_a_domain(admin_client, caplog):
    from tests.unit.interface.access_spies import AccessSpies

    _deletable(AccessSpies().install())
    app.dependency_overrides[get_github_client] = lambda: _github(RuntimeError("down"))
    with caplog.at_level(logging.WARNING):
        resp = admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}")
    assert resp.status_code == 204
    assert "identity workflow" in caplog.text


@pytest.mark.parametrize("change", ["add", "remove"])
def test_a_membership_change_reconciles_the_domains_products(admin_client, change):
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    mine = _products_of(DOMAIN_ID)
    spies = AccessSpies(products=[*mine, *_products_of(uuid.uuid4())]).install()
    use_case = AsyncMock()
    use_case.execute.side_effect = spies.record(change, _member())
    if change == "add":
        app.dependency_overrides[get_add_domain_member_use_case] = lambda: use_case
        response = admin_client.post(
            f"/api/v1/domains/{DOMAIN_ID}/members",
            json={"user_id": str(USER_ID), "role": "member"},
        )
    else:
        app.dependency_overrides[get_remove_domain_member_use_case] = lambda: use_case
        response = admin_client.delete(
            f"/api/v1/domains/{DOMAIN_ID}/members/{USER_ID}"
        )
    assert response.status_code in (201, 204)
    assert spies.names() == [change, "reconcile", "reconcile"]
    assert {c[1] for c in spies.calls[1:]} == {Scope(p.id) for p in mine}


def test_a_failed_reconcile_does_not_block_a_membership_change(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies(
        products=_products_of(DOMAIN_ID), reconcile_error=RuntimeError("down")
    ).install()
    use_case = AsyncMock()
    app.dependency_overrides[get_remove_domain_member_use_case] = lambda: use_case
    response = admin_client.delete(f"/api/v1/domains/{DOMAIN_ID}/members/{USER_ID}")
    assert response.status_code == 204


# ── Who changes a domain's members ─────────────────────────────────────────


def _domain_where_ana_is(role: DomainRole | None) -> Domain:
    """With another person as its Owner, and Ana with `role`, if any."""
    members = [DomainMember(uuid.uuid4(), "olga", DomainRole.OWNER)]
    if role:
        members.append(DomainMember(USER_ID, "ana", role))
    return _domain(members=members)


@pytest.fixture
def change_member(admin_client, domain_repo):
    """Adds, changes or removes a member as USER_ID: `(response, use_case)`."""
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    app.dependency_overrides[get_current_user] = _ana
    members = f"/api/v1/domains/{DOMAIN_ID}/members"
    one = f"{members}/{uuid.uuid4()}"
    role = {"role": "member"}
    calls = {
        "add": (get_add_domain_member_use_case, "POST", members),
        "change": (get_update_domain_member_use_case, "PATCH", one),
        "remove": (get_remove_domain_member_use_case, "DELETE", one),
    }
    bodies = {"add": role | {"user_id": str(uuid.uuid4())}, "change": role}

    def act(change):
        use_case = AsyncMock()
        use_case.execute.return_value = _member()
        dependency, verb, path = calls[change]
        app.dependency_overrides[dependency] = lambda: use_case
        return admin_client.request(verb, path, json=bodies.get(change)), use_case

    return act


_CHANGES = [("add", 201), ("change", 200), ("remove", 204)]


@pytest.mark.parametrize("change", [c for c, _ in _CHANGES])
@pytest.mark.parametrize("role", [None, DomainRole.MEMBER, DomainRole.STEWARD])
def test_a_steward_does_not_manage_members(change_member, domain_repo, change, role):
    """Nor does a Member, nor someone outside."""
    domain_repo.get_by_id.return_value = _domain_where_ana_is(role)
    response, use_case = change_member(change)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only the domain's Owners or a platform admin can change its members"
    )
    use_case.execute.assert_not_awaited()


@pytest.mark.parametrize(("change", "status"), _CHANGES)
def test_any_owner_changes_members(change_member, domain_repo, change, status):
    domain_repo.get_by_id.return_value = _domain_where_ana_is(DomainRole.OWNER)
    response, use_case = change_member(change)
    assert response.status_code == status
    use_case.execute.assert_awaited_once()


@pytest.mark.parametrize("change", [c for c, _ in _CHANGES])
def test_changing_members_of_an_unknown_domain_is_404(
    change_member, domain_repo, change
):
    domain_repo.get_by_id.return_value = None
    response, use_case = change_member(change)
    assert response.status_code == 404
    assert response.json()["detail"] == "Domain not found"
    use_case.execute.assert_not_awaited()


# ── Who edits the domain ───────────────────────────────────────────────────


def _edit_as_ana(client, role):
    use_case = AsyncMock()
    use_case.repository.get_by_id.return_value = _domain_where_ana_is(role)
    use_case.execute.return_value = _domain(description="Orders and carts")
    app.dependency_overrides[get_update_domain_use_case] = lambda: use_case
    app.dependency_overrides[get_current_user] = _ana
    body = {"description": "Orders and carts"}
    return client.put(f"/api/v1/domains/{DOMAIN_ID}", json=body), use_case


def test_any_owner_edits_the_domain(admin_client):
    response, _ = _edit_as_ana(admin_client, DomainRole.OWNER)
    assert response.status_code == 200
    assert response.json()["description"] == "Orders and carts"


@pytest.mark.parametrize("role", [None, DomainRole.MEMBER, DomainRole.STEWARD])
def test_no_one_else_edits_the_domain(admin_client, role):
    response, use_case = _edit_as_ana(admin_client, role)
    assert (response.status_code, response.json()["detail"]) == (
        403,
        "Only the domain's Owners or a platform admin can edit it",
    )
    use_case.execute.assert_not_awaited()
