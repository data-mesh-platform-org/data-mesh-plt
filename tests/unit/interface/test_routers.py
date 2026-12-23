"""
Router integration tests using FastAPI's TestClient with dependency overrides.
Covers data_contract and users router endpoints plus main.py custom_openapi.
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.domain.entities.contract_stakeholder import ContractStakeholder
from backend.domain.entities.contract_version import ContractVersion
from backend.domain.entities.data_contract import DataContract
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_assign_role_use_case,
    get_assign_stakeholder_use_case,
    get_create_data_contract_use_case,
    get_create_user_use_case,
    get_data_contract_repository,
    get_delete_data_contract_use_case,
    get_delete_user_use_case,
    get_domain_repository,
    get_get_data_contract_use_case,
    get_get_user_use_case,
    get_get_contract_version_yaml_use_case,
    get_github_client,
    get_list_contract_versions_use_case,
    get_list_data_contracts_use_case,
    get_list_users_use_case,
    get_remove_stakeholder_use_case,
    get_stakeholder_repository,
    get_update_data_contract_use_case,
    get_update_user_use_case,
    get_user_repository,
)
from backend.interface.security import get_current_user
from backend.domain.contract_evolution import (
    ContractEvolutionError,
    ContractInReviewError,
    ContractStatusConflictError,
    ContractVersionConflictError,
    RetiredContractError,
)
from backend.main import app
from backend.use_cases.data_contract.sync_from_github import SyncFromGitHubUseCase
from backend.use_cases.data_contract.titles import ContractTitleTaken
from backend.use_cases.data_contract.update import UpdatedContract
from tests.quality_rule_builders import library_rule

NOW = datetime.now(tz=timezone.utc)
CONTRACT_ID = uuid.uuid4()
OTHER_DOMAIN_ID = uuid.uuid4()
DOMAIN_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


def _contract(**kw) -> DataContract:
    return DataContract(
        id=kw.get("id", CONTRACT_ID),
        title=kw.get("title", "Orders"),
        version="1.0.0",
        owner="alice",
        domain="commerce",
        tier=2,
        status=kw.get("status", "draft"),
        models={"fields": []},
        servicelevels={"properties": [
            {"property": "freshness", "value": 24, "unit": "h"},
            {"property": "availability", "value": 99, "unit": "%"},
        ]},
        domain_id=DOMAIN_ID,
        created_at=NOW,
        updated_at=NOW,
        description=kw.get("description"),
        team_members=kw.get("team_members"),
        support=kw.get("support"),
        servers=kw.get("servers"),
    )


# Anyone who is not a platform admin: what they may do comes from the domain.
PERSON = UserRole.USER
OWNER, STEWARD, MEMBER = DomainRole.OWNER, DomainRole.STEWARD, DomainRole.MEMBER


def _user(role: UserRole = UserRole.PLATFORM_ADMIN) -> User:
    return User(id=USER_ID, name="Admin", email=Email("admin@example.com"), role=role)


def _stakeholder() -> ContractStakeholder:
    return ContractStakeholder(
        contract_id=CONTRACT_ID,
        user_id=USER_ID,
        assigned_by=USER_ID,
        assigned_at=NOW,
    )


@pytest.fixture
def admin_client():
    """TestClient authenticated as PLATFORM_ADMIN with a mocked DB."""
    mock_db = AsyncMock()
    admin = _user(UserRole.PLATFORM_ADMIN)
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_db_connection] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


# ── main.py: custom_openapi ──────────────────────────────────────────────────

def test_openapi_schema_includes_bearer_auth(admin_client):
    resp = admin_client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "BearerAuth" in schema["components"]["securitySchemes"]


def test_openapi_schema_cached_on_second_call(admin_client):
    admin_client.get("/openapi.json")
    resp = admin_client.get("/openapi.json")
    assert resp.status_code == 200


# ── data_contract router ─────────────────────────────────────────────────────

def test_list_data_contracts(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [_contract()]
    app.dependency_overrides[get_list_data_contracts_use_case] = lambda: mock_uc
    resp = admin_client.get("/api/v1/data-contracts")
    assert resp.status_code == 200
    assert resp.json()[0]["title"] == "Orders"


def test_get_data_contract_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract()
    mock_sr = AsyncMock()
    mock_sr.is_stakeholder = AsyncMock(return_value=True)
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: mock_sr
    resp = admin_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == 200
    assert resp.json()["title"] == "Orders"


def test_get_data_contract_not_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = None
    mock_sr = AsyncMock()
    mock_sr.is_stakeholder = AsyncMock(return_value=False)
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: mock_sr
    resp = admin_client.get(f"/api/v1/data-contracts/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_get_data_contract_yaml(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract()
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}/yaml")
    assert resp.status_code == 200
    assert "Orders" in resp.text


def test_get_data_contract_yaml_not_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = None
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.get(f"/api/v1/data-contracts/{uuid.uuid4()}/yaml")
    assert resp.status_code == 404


def test_create_data_contract(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract(title="Sales")
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/data-contracts", json={
        "title": "Sales",
        "version": "1.0.0",
        "owner": "bob",
        "domain_id": str(DOMAIN_ID),
        "tier": 2,
        "models": {"fields": []},
        "servicelevels": {"properties": [
            {"property": "freshness", "value": 24, "unit": "h"},
            {"property": "availability", "value": 99, "unit": "%"},
        ]},
    })
    assert resp.status_code == 201
    assert resp.json()["title"] == "Sales"


def test_update_data_contract(admin_client):
    mock_update = AsyncMock()
    mock_update.execute.return_value = UpdatedContract(_contract(), _contract(title="Updated"))
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_update
    resp = admin_client.put(f"/api/v1/data-contracts/{CONTRACT_ID}", json={
        "title": "Updated",
    })
    assert resp.status_code == 200
    assert resp.json()["title"] == "Updated"


def test_update_data_contract_not_found(admin_client):
    mock_update = AsyncMock()
    mock_update.execute.return_value = None
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_update
    resp = admin_client.put(f"/api/v1/data-contracts/{uuid.uuid4()}", json={
        "title": "X",
    })
    assert resp.status_code == 404


def test_delete_data_contract(admin_client):
    mock_delete = AsyncMock()
    mock_delete.execute.return_value = True
    mock_get = AsyncMock()
    mock_get.execute.return_value = _contract()
    app.dependency_overrides[get_delete_data_contract_use_case] = lambda: mock_delete
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    resp = admin_client.delete(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == 204


def test_delete_data_contract_not_found(admin_client):
    mock_delete = AsyncMock()
    mock_delete.execute.return_value = False
    mock_get = AsyncMock()
    mock_get.execute.return_value = _contract()
    app.dependency_overrides[get_delete_data_contract_use_case] = lambda: mock_delete
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    resp = admin_client.delete(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == 404


def test_assign_stakeholder(admin_client):
    mock_assign = AsyncMock()
    mock_assign.execute.return_value = _stakeholder()
    mock_get = AsyncMock()
    mock_get.execute.return_value = _contract()
    app.dependency_overrides[get_assign_stakeholder_use_case] = lambda: mock_assign
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    resp = admin_client.post(
        f"/api/v1/data-contracts/{CONTRACT_ID}/stakeholders",
        json={"user_id": str(USER_ID)},
    )
    assert resp.status_code == 201


def test_remove_stakeholder(admin_client):
    mock_remove = AsyncMock()
    mock_remove.execute.return_value = None
    mock_get = AsyncMock()
    mock_get.execute.return_value = _contract()
    app.dependency_overrides[get_remove_stakeholder_use_case] = lambda: mock_remove
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    resp = admin_client.delete(
        f"/api/v1/data-contracts/{CONTRACT_ID}/stakeholders/{USER_ID}"
    )
    assert resp.status_code == 204


# ── users router ─────────────────────────────────────────────────────────────

def test_create_user(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _user()
    app.dependency_overrides[get_create_user_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/users", json={
        "username": "admin",
        "email": "admin@example.com",
        "password": "Str0ng!Pass",
    })
    assert resp.status_code == 201


def test_list_users(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = [_user()]
    app.dependency_overrides[get_list_users_use_case] = lambda: mock_uc
    resp = admin_client.get("/api/v1/users")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


def test_get_user_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _user()
    app.dependency_overrides[get_get_user_use_case] = lambda: mock_uc
    resp = admin_client.get(f"/api/v1/users/{USER_ID}")
    assert resp.status_code == 200


def test_get_user_not_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = None
    app.dependency_overrides[get_get_user_use_case] = lambda: mock_uc
    resp = admin_client.get(f"/api/v1/users/{uuid.uuid4()}")
    assert resp.status_code == 404


def _existing_user(user):
    """The update reads the user first, to judge the edit."""
    mock_get = AsyncMock()
    mock_get.execute.return_value = user
    app.dependency_overrides[get_get_user_use_case] = lambda: mock_get


def test_update_user(admin_client):
    _existing_user(_user())
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _user()
    app.dependency_overrides[get_update_user_use_case] = lambda: mock_uc
    resp = admin_client.put(f"/api/v1/users/{USER_ID}", json={"username": "newname"})
    assert resp.status_code == 200


def test_update_user_not_found(admin_client):
    _existing_user(None)
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = None
    app.dependency_overrides[get_update_user_use_case] = lambda: mock_uc
    resp = admin_client.put(f"/api/v1/users/{uuid.uuid4()}", json={"username": "x"})
    assert resp.status_code == 404


def test_delete_user(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = True
    app.dependency_overrides[get_delete_user_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/users/{USER_ID}")
    assert resp.status_code == 204


def test_delete_user_not_found(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = False
    app.dependency_overrides[get_delete_user_use_case] = lambda: mock_uc
    resp = admin_client.delete(f"/api/v1/users/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_assign_user_role(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _user(UserRole.USER)
    app.dependency_overrides[get_assign_role_use_case] = lambda: mock_uc
    resp = admin_client.patch(
        f"/api/v1/users/{USER_ID}/role",
        json={"role": "USER"},
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "USER"
    assert mock_uc.execute.await_args.kwargs["role"] is UserRole.USER


@pytest.mark.parametrize("role", ["DATA_OWNER", "DATA_STEWARD", "INVALID_ROLE"])
def test_assign_user_role_invalid(admin_client, role):
    mock_uc = AsyncMock()
    app.dependency_overrides[get_assign_role_use_case] = lambda: mock_uc
    resp = admin_client.patch(
        f"/api/v1/users/{USER_ID}/role",
        json={"role": role},
    )
    assert (resp.status_code, resp.json()["detail"]) == (400, f"Invalid role: {role}")
    mock_uc.execute.assert_not_awaited()


def test_create_user_value_error(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.side_effect = ValueError("Email already taken")
    app.dependency_overrides[get_create_user_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/users", json={
        "username": "alice",
        "email": "alice@example.com",
        "password": "Str0ng!Pass",
    })
    assert resp.status_code == 400
    assert "Email already taken" in resp.json()["detail"]


def test_update_user_value_error(admin_client):
    _existing_user(_user())
    mock_uc = AsyncMock()
    mock_uc.execute.side_effect = ValueError("Invalid email format")
    app.dependency_overrides[get_update_user_use_case] = lambda: mock_uc
    resp = admin_client.put(f"/api/v1/users/{USER_ID}", json={"email": "bad"})
    assert resp.status_code == 400


def test_get_user_domains(admin_client):
    domain_id = uuid.uuid4()
    mock_db = AsyncMock()
    mock_db.fetch.return_value = [
        {"id": domain_id, "name": "Finance", "role": "steward"}
    ]
    app.dependency_overrides[get_db_connection] = lambda: mock_db
    resp = admin_client.get(f"/api/v1/users/{USER_ID}/domains")
    assert resp.status_code == 200
    assert resp.json() == [
        {"id": str(domain_id), "name": "Finance", "role": "steward"}
    ]


def test_get_user_domains_empty(admin_client):
    mock_db = AsyncMock()
    mock_db.fetch.return_value = []
    app.dependency_overrides[get_db_connection] = lambda: mock_db
    resp = admin_client.get(f"/api/v1/users/{USER_ID}/domains")
    assert resp.status_code == 200
    assert resp.json() == []


def test_yaml_with_quality_data(admin_client):
    contract = _contract()
    contract.models = {
        "fields": [{"name": "id", "type": "string"}],
        "quality": [library_rule(column="id", description="Must be complete")],
    }
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = contract
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}/yaml")
    assert resp.status_code == 200
    assert "metric: nullValues" in resp.text


# ── sync endpoint ─────────────────────────────────────────────────────────────

def test_sync_no_github_returns_503(admin_client):
    app.dependency_overrides[get_github_client] = lambda: None
    resp = admin_client.post("/api/v1/data-contracts/sync")
    assert resp.status_code == 503


def test_sync_with_github_returns_result(admin_client):
    mock_github = AsyncMock()
    mock_github.list_all_yaml_contents.return_value = []
    app.dependency_overrides[get_github_client] = lambda: mock_github
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    app.dependency_overrides[get_domain_repository] = lambda: AsyncMock()
    resp = admin_client.post("/api/v1/data-contracts/sync")
    assert resp.status_code == 200
    assert resp.json() == {"created": 0, "updated": 0, "errors": []}


# ── Stakeholders of an unknown contract, for someone who is not an admin ─────


def test_assign_stakeholder_contract_not_found(admin_client):
    app.dependency_overrides[get_current_user] = lambda: _user(PERSON)
    mock_get = AsyncMock()
    mock_get.execute.return_value = None
    mock_assign = AsyncMock()
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    app.dependency_overrides[get_assign_stakeholder_use_case] = lambda: mock_assign
    resp = admin_client.post(
        f"/api/v1/data-contracts/{CONTRACT_ID}/stakeholders",
        json={"user_id": str(USER_ID)},
    )
    assert resp.status_code == 404


def test_remove_stakeholder_contract_not_found(admin_client):
    app.dependency_overrides[get_current_user] = lambda: _user(PERSON)
    mock_get = AsyncMock()
    mock_get.execute.return_value = None
    mock_remove = AsyncMock()
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    app.dependency_overrides[get_remove_stakeholder_use_case] = lambda: mock_remove
    resp = admin_client.delete(
        f"/api/v1/data-contracts/{CONTRACT_ID}/stakeholders/{USER_ID}"
    )
    assert resp.status_code == 404


# ── data_contract.py: YAML endpoint stakeholder restriction ──────────────────

@pytest.fixture
def consumer_client():
    """TestClient authenticated as someone in no domain."""
    _as()
    yield TestClient(app)
    app.dependency_overrides.clear()


STORED = dict(
    description={"purpose": "p", "usage": "u", "limitations": ""},
    team_members=[{"username": "alice", "name": "", "role": "owner"}],
    support=[{"channel": "#c", "url": "", "tool": "slack", "scope": ""}],
    servers=[{"server": "dev", "type": "local", "environment": "", "host": "", "catalog": "",
              "schema_name": "", "port": None, "database": "", "location": "", "format": "csv",
              "path": "./a.csv"}],
)


def _put(admin_client, body):
    mock_update = AsyncMock()
    stored = _contract(**STORED)
    mock_update.execute.return_value = UpdatedContract(stored, stored)
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_update
    resp = admin_client.put(f"/api/v1/data-contracts/{CONTRACT_ID}", json=body)
    return resp, mock_update.execute.call_args.kwargs["changes"]


def test_update_empty_list_clears_only_that_section(admin_client):
    _, changes = _put(admin_client, {"servers": []})
    assert changes["servers"] == [] and "team_members" not in changes


def test_update_replaces_description_whole(admin_client):
    _, changes = _put(admin_client, {"description": {"purpose": "new"}})
    assert changes["description"] == {"purpose": "new", "usage": "", "limitations": ""}


def test_a_taken_contract_title_is_a_409_and_reaches_no_file(admin_client):
    mock_uc, github = AsyncMock(), AsyncMock()
    mock_uc.execute.side_effect = ContractTitleTaken("taken")
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_uc
    app.dependency_overrides[get_github_client] = lambda: github
    body = {"title": "S", "owner": "o", "domain_id": str(DOMAIN_ID), "tier": 3}
    created = admin_client.post("/api/v1/data-contracts", json=body)
    renamed = admin_client.put(f"/api/v1/data-contracts/{CONTRACT_ID}", json={"title": "S"})
    for resp in (created, renamed):
        assert (resp.status_code, resp.json()["detail"]) == (409, "taken")
    github.push.assert_not_awaited()


def _post(admin_client, extra):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract()
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    body = {"title": "S", "owner": "o", "domain_id": str(DOMAIN_ID), "tier": 3, **extra}
    return admin_client.post("/api/v1/data-contracts", json=body), mock_uc


def test_create_passes_metadata_and_dumps_rows(admin_client):
    resp, mock_uc = _post(admin_client, {"team_members": [{"username": "alice"}]})
    assert resp.status_code == 201
    kwargs = mock_uc.execute.call_args.kwargs
    assert kwargs["team_members"] == [{"username": "alice", "name": "", "role": ""}]
    assert kwargs["description"] == {"purpose": "", "usage": "", "limitations": ""}
    assert kwargs["servers"] == []


def test_create_rejects_a_password_on_a_server(admin_client):
    resp, mock_uc = _post(admin_client, {"servers": [{"server": "a", "type": "local", "path": "./a",
                                                      "format": "csv", "password": "not-a-real-secret"}]})
    assert resp.status_code == 422
    mock_uc.execute.assert_not_called()


def _post_contract(admin_client, models, servicelevels):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract(title="Sales")
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/data-contracts", json={
        "title": "Sales", "owner": "bob", "domain_id": str(DOMAIN_ID), "tier": 2,
        "models": models, "servicelevels": servicelevels,
    })
    return resp, mock_uc


def test_create_with_library_rule_and_structured_sla(admin_client):
    sla = {"properties": [{"property": "freshness", "value": 24, "unit": "h"}]}
    resp, mock_uc = _post_contract(
        admin_client,
        {"fields": [{"name": "email", "type": "string"}],
         "quality": [library_rule(operator="mustBeLessOrEqualTo", value=1, unit="percent")]},
        sla,
    )
    assert resp.status_code == 201
    assert mock_uc.execute.call_args.kwargs["servicelevels"] == sla
    assert mock_uc.execute.call_args.kwargs["models"]["quality"][0]["type"] == "library"


def test_create_rejects_two_rules_on_same_metric_and_column(admin_client):
    resp, mock_uc = _post_contract(
        admin_client,
        {"fields": [{"name": "email", "type": "string"}],
         "quality": [library_rule(), library_rule(operator="mustBeLessThan", value=5)]},
        {"properties": []},
    )
    assert resp.status_code == 422
    assert "cannot run two" in resp.text
    mock_uc.execute.assert_not_called()


VIOLATION = (
    "Contract changes require a MAJOR version bump (current 1.0.0, requested 1.0.1):"
    " property 'amount' removed"
)


def _put_contract(admin_client, body, *, side_effect=None, result=None, stored=None):
    mock_get, mock_update, github = AsyncMock(), AsyncMock(), AsyncMock()
    github.contract_path = MagicMock(
        side_effect=lambda domain, title: f"contracts/{domain}/{title.lower()}.yaml")
    mock_get.execute.return_value = stored or _contract()
    mock_update.execute.return_value = result or UpdatedContract(_contract(), _contract())
    if side_effect is not None:
        mock_update.execute.side_effect = side_effect
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_update
    app.dependency_overrides[get_github_client] = lambda: github
    resp = admin_client.put(f"/api/v1/data-contracts/{CONTRACT_ID}", json=body)
    return resp, mock_update, github


@pytest.mark.parametrize("error", [
    ContractEvolutionError(VIOLATION),
    ContractVersionConflictError("Version 1.1.0 already exists for this contract"),
    RetiredContractError("retired"),
], ids=["policy", "conflict", "retired"])
def test_update_policy_rejection_returns_409_and_skips_github(admin_client, error):
    resp, _, github = _put_contract(admin_client, {"version": "1.0.1"}, side_effect=error)
    assert resp.status_code == 409
    assert resp.json()["detail"] == str(error)
    github.push.assert_not_called()


def test_update_invalid_version_returns_400(admin_client):
    error = ValueError("Version '1.1' must match MAJOR.MINOR.PATCH")
    resp, _, _ = _put_contract(admin_client, {"version": "1.1"}, side_effect=error)
    assert resp.status_code == 400


CANNOT_EDIT = "Only Owners and Stewards of its domain can change this contract"
CANNOT_CREATE = "Only Owners and Stewards of the domain can create contracts"
CANNOT_DELETE = (
    "Only an Owner of its domain or a platform admin can delete this contract"
)


@pytest.mark.parametrize("role, status", [
    (OWNER, 200), (STEWARD, 200), (MEMBER, 403), (None, 403),
])
def test_who_updates_a_contract(consumer_client, role, status):
    _as({DOMAIN_ID: role} if role else {})
    resp, mock_update, _ = _put_contract(consumer_client, {"title": "Orders"})
    assert resp.status_code == status
    assert mock_update.execute.called is (status == 200)
    if status == 403:
        assert resp.json()["detail"] == CANNOT_EDIT


def test_updating_an_unknown_contract_is_404(consumer_client):
    _as({DOMAIN_ID: OWNER})
    mock_get, mock_update = AsyncMock(), AsyncMock()
    mock_get.execute.return_value = None
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: mock_update
    resp = consumer_client.put(f"/api/v1/data-contracts/{CONTRACT_ID}", json={"tier": 1})
    assert resp.status_code == 404
    mock_update.execute.assert_not_called()


@pytest.mark.parametrize("there, status", [
    (OWNER, 200), (STEWARD, 200), (MEMBER, 403), (None, 403),
])
def test_moving_a_contract_needs_the_role_in_both_domains(consumer_client, there, status):
    _as({DOMAIN_ID: STEWARD} | ({OTHER_DOMAIN_ID: there} if there else {}))
    resp, mock_update, _ = _put_contract(
        consumer_client, {"domain_id": str(OTHER_DOMAIN_ID)}
    )
    assert resp.status_code == status
    assert mock_update.execute.called is (status == 200)
    if status == 403:
        assert resp.json()["detail"] == CANNOT_CREATE


CANNOT_BRING_IN = (
    "Only an Owner of that domain or a platform admin can bring a published"
    " contract into it"
)


@pytest.mark.parametrize("contract_status", ["active", "deprecated"])
@pytest.mark.parametrize("there, status", [
    (OWNER, 200), (STEWARD, 403), (MEMBER, 403), (None, 403),
])
def test_a_published_contract_moves_only_into_a_domain_one_owns(
    consumer_client, contract_status, there, status
):
    """It arrives approved: only who approves there may bring it."""
    _as({DOMAIN_ID: OWNER} | ({OTHER_DOMAIN_ID: there} if there else {}))
    resp, mock_update, _ = _put_contract(
        consumer_client,
        {"domain_id": str(OTHER_DOMAIN_ID)},
        stored=_contract(status=contract_status),
    )
    assert resp.status_code == status
    assert mock_update.execute.called is (status == 200)
    if status == 403:
        assert resp.json()["detail"] == CANNOT_BRING_IN


def test_a_steward_still_edits_a_published_contract_of_the_domain(consumer_client):
    _as({DOMAIN_ID: STEWARD})
    resp, _, _ = _put_contract(
        consumer_client,
        {"domain_id": str(DOMAIN_ID), "title": "Orders"},
        stored=_contract(status="active"),
    )
    assert resp.status_code == 200


@pytest.mark.parametrize("sent", [{"domain_id": str(OTHER_DOMAIN_ID)}, {"tier": 1}])
def test_a_change_lands_only_on_the_status_it_was_allowed_for(consumer_client, sent):
    """A draft approved while its move waits would arrive as a published contract."""
    _as({DOMAIN_ID: STEWARD, OTHER_DOMAIN_ID: STEWARD})
    _, mock_update, _ = _put_contract(consumer_client, sent)
    assert mock_update.execute.call_args.kwargs["expected_status"] == "draft"


def test_an_edit_that_keeps_the_domain_needs_one_role(consumer_client):
    """The form sends the domain along with every edit."""
    _as({DOMAIN_ID: STEWARD})
    resp, _, _ = _put_contract(consumer_client, {"domain_id": str(DOMAIN_ID)})
    assert resp.status_code == 200


@pytest.mark.parametrize("role, status", [
    (OWNER, 201), (STEWARD, 201), (MEMBER, 403), (None, 403),
])
def test_who_creates_a_contract(consumer_client, role, status):
    _as({DOMAIN_ID: role} if role else {})
    resp, mock_uc = _post_contract(consumer_client, {"fields": []}, {"properties": []})
    assert resp.status_code == status
    assert mock_uc.execute.called is (status == 201)
    if status == 403:
        assert resp.json()["detail"] == CANNOT_CREATE


@pytest.mark.parametrize("role, status", [
    (OWNER, 204), (STEWARD, 403), (MEMBER, 403), (None, 403),
])
def test_who_deletes_a_contract(consumer_client, role, status):
    _as({DOMAIN_ID: role} if role else {})
    mock_get, mock_delete = AsyncMock(), AsyncMock()
    mock_get.execute.return_value = _contract()
    mock_delete.execute.return_value = True
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: mock_get
    app.dependency_overrides[get_delete_data_contract_use_case] = lambda: mock_delete
    app.dependency_overrides[get_github_client] = lambda: None
    resp = consumer_client.delete(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == status
    assert mock_delete.execute.called is (status == 204)
    if status == 403:
        assert resp.json()["detail"] == CANNOT_DELETE


def test_rename_removes_the_file_at_the_locked_path(admin_client):
    renamed = UpdatedContract(_contract(), _contract(title="Invoices"))
    resp, _, github = _put_contract(admin_client, {"title": "Invoices"}, result=renamed)
    assert resp.status_code == 200
    github.delete.assert_called_once_with(
        "contracts/commerce/orders.yaml", "Remove stale contract file: Orders")


def test_create_rejects_retired_status(admin_client):
    mock_uc = AsyncMock()
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/data-contracts", json={
        "title": "Sales", "owner": "bob", "domain_id": str(DOMAIN_ID), "tier": 2,
        "status": "retired",
    })
    assert resp.status_code == 422
    mock_uc.execute.assert_not_called()


def test_create_passes_the_user_to_the_snapshot(admin_client):
    resp, mock_uc = _post_contract(admin_client, {"fields": []}, {"properties": []})
    assert resp.status_code == 201
    assert mock_uc.execute.call_args.kwargs["created_by"] == USER_ID


def test_sync_passes_the_admin_id(admin_client, monkeypatch):
    execute = AsyncMock(return_value={"created": 0, "updated": 0, "errors": []})
    monkeypatch.setattr(SyncFromGitHubUseCase, "execute", execute)
    app.dependency_overrides[get_github_client] = lambda: AsyncMock()
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    app.dependency_overrides[get_domain_repository] = lambda: AsyncMock()
    resp = admin_client.post("/api/v1/data-contracts/sync")
    assert resp.status_code == 200
    assert execute.call_args.kwargs["created_by"] == USER_ID


LIST_PATH = f"/api/v1/data-contracts/{CONTRACT_ID}/versions"
YAML_PATH = f"/api/v1/data-contracts/{CONTRACT_ID}/versions/1.0.0/yaml"
VERSION_YAML = "apiVersion: v3.2.0\nversion: 1.0.0\n"


def _versions():
    return [ContractVersion(CONTRACT_ID, "1.1.0", USER_ID, NOW),
            ContractVersion(CONTRACT_ID, "1.0.0", None, NOW)]


def _version_reads(yaml_text=VERSION_YAML, stakeholder=True):
    get_uc, list_uc, yaml_uc, sr = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
    get_uc.execute.return_value = _contract()
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: get_uc
    list_uc.execute.return_value = _versions()
    yaml_uc.execute.return_value = yaml_text
    sr.is_stakeholder = AsyncMock(return_value=stakeholder)
    app.dependency_overrides[get_list_contract_versions_use_case] = lambda: list_uc
    app.dependency_overrides[get_get_contract_version_yaml_use_case] = lambda: yaml_uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: sr
    return list_uc, yaml_uc


def test_list_versions(admin_client):
    _version_reads()
    resp = admin_client.get(LIST_PATH)
    assert resp.status_code == 200
    body = resp.json()
    assert [v["version"] for v in body] == ["1.1.0", "1.0.0"]
    assert body[1]["created_by"] is None
    assert "yaml_content" not in body[0]


def test_list_versions_unknown_contract_is_404(admin_client):
    list_uc, _ = _version_reads()
    list_uc.execute.return_value = None
    assert admin_client.get(LIST_PATH).status_code == 404


def test_get_version_yaml(admin_client):
    _version_reads()
    resp = admin_client.get(YAML_PATH)
    assert resp.status_code == 200
    assert resp.text == VERSION_YAML
    assert resp.headers["content-type"].startswith("text/plain")


def test_get_version_yaml_unknown_version_is_404(admin_client):
    _version_reads(yaml_text=None)
    assert admin_client.get(YAML_PATH).status_code == 404


def test_sync_read_failure_returns_502(admin_client):
    github = AsyncMock()
    github.list_all_yaml_contents.side_effect = RuntimeError("GitHub API 301: Moved")
    app.dependency_overrides[get_github_client] = lambda: github
    app.dependency_overrides[get_data_contract_repository] = lambda: AsyncMock()
    app.dependency_overrides[get_domain_repository] = lambda: AsyncMock()
    resp = admin_client.post("/api/v1/data-contracts/sync")
    assert resp.status_code == 502
    assert "301" in resp.json()["detail"]


# ── Contract access layers: readers ──────────────────────────────────────────

DRAFT_MESSAGE = (
    "This contract is a draft. Only its domain and invited reviewers can read it."
)
READ_PATHS = ["", "/yaml", "/versions", "/versions/1.0.0/yaml"]


def _as(roles=None, admin=False):
    """Act as someone with `roles`, by domain (answered by the db), or as an admin."""
    db = AsyncMock()
    held = {d: role.value for d, role in (roles or {}).items()}

    async def fetchval(_sql, _user_id, domain_id):
        return held.get(domain_id)

    db.fetchval = AsyncMock(side_effect=fetchval)
    db.fetch = AsyncMock(
        return_value=[{"domain_id": d, "role": role} for d, role in held.items()]
    )
    who = _user(UserRole.PLATFORM_ADMIN if admin else PERSON)
    app.dependency_overrides[get_current_user] = lambda: who
    app.dependency_overrides[get_db_connection] = lambda: db
    return db


def _as_one(role):
    """Act as "admin", or with one role in the contract's domain, or in none."""
    if role == "admin":
        return _as(admin=True)
    return _as({DOMAIN_ID: role} if role else {})


def _reads(contract, stakeholder=False):
    get_uc, list_uc, yaml_uc, sr = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
    get_uc.execute.return_value = contract
    list_uc.execute.return_value = _versions()
    yaml_uc.execute.return_value = VERSION_YAML
    sr.is_stakeholder = AsyncMock(return_value=stakeholder)
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: get_uc
    app.dependency_overrides[get_list_contract_versions_use_case] = lambda: list_uc
    app.dependency_overrides[get_get_contract_version_yaml_use_case] = lambda: yaml_uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: sr
    return sr, list_uc, yaml_uc


def _list(contracts, stakeholder_of=()):
    uc, sr = AsyncMock(), AsyncMock()
    uc.execute.return_value = contracts
    sr.contract_ids_of = AsyncMock(return_value=set(stakeholder_of))
    app.dependency_overrides[get_list_data_contracts_use_case] = lambda: uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: sr
    return sr


def _in_domain(contract: DataContract, domain_id: uuid.UUID) -> DataContract:
    contract.domain_id = domain_id
    return contract


@pytest.mark.parametrize("status", ["active", "deprecated", "retired"])
@pytest.mark.parametrize("path", READ_PATHS)
def test_consumer_reads_a_published_contract(consumer_client, path, status):
    sr, _, _ = _reads(_contract(status=status))
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}{path}")
    assert resp.status_code == 200
    sr.is_stakeholder.assert_not_called()


@pytest.mark.parametrize("status", ["draft", "in_review"])
@pytest.mark.parametrize("path", READ_PATHS)
def test_consumer_outside_a_draft_gets_the_draft_message(consumer_client, path, status):
    _, list_uc, yaml_uc = _reads(_contract(status=status), stakeholder=False)
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}{path}")
    assert resp.status_code == 403
    assert resp.json()["detail"] == DRAFT_MESSAGE
    list_uc.execute.assert_not_called()
    yaml_uc.execute.assert_not_called()


@pytest.mark.parametrize("path", READ_PATHS)
def test_invited_consumer_reads_the_draft(consumer_client, path):
    _reads(_contract(status="in_review"), stakeholder=True)
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}{path}")
    assert resp.status_code == 200


@pytest.mark.parametrize("roles, code", [
    ({DOMAIN_ID: OWNER}, 200),
    ({DOMAIN_ID: STEWARD}, 200),
    ({DOMAIN_ID: MEMBER}, 403),
    ({OTHER_DOMAIN_ID: OWNER}, 403),
])
def test_who_in_the_domain_reads_its_drafts(consumer_client, roles, code):
    _as(roles)
    _reads(_contract(status="draft"), stakeholder=False)
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == code


def test_unknown_contract_is_404_before_any_access_check(consumer_client):
    sr, list_uc, _ = _reads(None)
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}/versions")
    assert resp.status_code == 404
    sr.is_stakeholder.assert_not_called()
    list_uc.execute.assert_not_called()


def test_list_shows_published_in_full_and_hides_unreadable_drafts(consumer_client):
    published = _contract(id=uuid.uuid4(), status="active", **STORED)
    draft = _contract(id=uuid.uuid4(), status="draft")
    invited = _contract(id=uuid.uuid4(), status="in_review")
    _list([published, draft, invited], stakeholder_of={invited.id})
    listed = consumer_client.get("/api/v1/data-contracts").json()
    assert [c["id"] for c in listed] == [str(published.id), str(invited.id)]
    for key in ("team_members", "support", "servers"):
        assert listed[0][key] == STORED[key]


def test_list_shows_a_steward_the_drafts_of_their_domain(consumer_client):
    _as({DOMAIN_ID: STEWARD, OTHER_DOMAIN_ID: MEMBER})
    mine = _contract(id=uuid.uuid4(), status="draft")
    other = _in_domain(_contract(id=uuid.uuid4(), status="draft"), OTHER_DOMAIN_ID)
    _list([mine, other])
    listed = consumer_client.get("/api/v1/data-contracts").json()
    assert [c["id"] for c in listed] == [str(mine.id)]


def test_the_contract_list_reads_the_roles_once(consumer_client):
    db = _as({DOMAIN_ID: STEWARD})
    _list([_contract(id=uuid.uuid4(), status="draft") for _ in range(20)])
    assert len(consumer_client.get("/api/v1/data-contracts").json()) == 20
    assert (db.fetch.await_count, db.fetchval.await_count) == (1, 0)


def test_list_hides_domain_drafts_from_a_plain_member(consumer_client):
    _as({DOMAIN_ID: MEMBER})
    _list([_contract(status="draft")])
    assert consumer_client.get("/api/v1/data-contracts").json() == []


def test_list_of_published_contracts_asks_nothing_more(consumer_client):
    db = _as({DOMAIN_ID: STEWARD})
    sr = _list([_contract(status="active"), _contract(id=uuid.uuid4(), status="retired")])
    assert len(consumer_client.get("/api/v1/data-contracts").json()) == 2
    sr.contract_ids_of.assert_not_called()
    db.fetch.assert_not_called()


def test_admin_lists_every_draft_without_access_queries(admin_client):
    sr = _list([_contract(status="draft"), _contract(id=uuid.uuid4(), status="in_review")])
    assert len(admin_client.get("/api/v1/data-contracts").json()) == 2
    sr.contract_ids_of.assert_not_called()


# ── Contract access layers: approval and owner ───────────────────────────────

STATUS_PATH = f"/api/v1/data-contracts/{CONTRACT_ID}/status"


def _status_change(current, result_status=None):
    get_uc, update_uc, github = AsyncMock(), AsyncMock(), AsyncMock()
    github.contract_path = MagicMock(return_value="contracts/commerce/orders.yaml")
    get_uc.execute.return_value = _contract(status=current)
    moved = _contract(status=result_status or current)
    update_uc.execute.return_value = UpdatedContract(_contract(status=current), moved)
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: get_uc
    app.dependency_overrides[get_update_data_contract_use_case] = lambda: update_uc
    app.dependency_overrides[get_github_client] = lambda: github
    app.dependency_overrides[get_stakeholder_repository] = lambda: AsyncMock()
    return update_uc, github


@pytest.mark.parametrize("role, current, target, code", [
    (STEWARD, "draft", "in_review", 200),
    (STEWARD, "in_review", "draft", 200),
    (STEWARD, "in_review", "active", 403),
    (OWNER, "draft", "in_review", 200),
    (OWNER, "in_review", "active", 200),
    (OWNER, "in_review", "draft", 200),
    (OWNER, "active", "retired", 200),
    (OWNER, "retired", "active", 409),
    (MEMBER, "draft", "in_review", 403),
    (None, "draft", "in_review", 403),
    (None, "in_review", "active", 403),
    ("admin", "in_review", "active", 200),
    ("admin", "active", "draft", 409),
])
def test_status_change(consumer_client, role, current, target, code):
    _as_one(role)
    update_uc, github = _status_change(current, target)
    resp = consumer_client.post(STATUS_PATH, json={"status": target})
    assert resp.status_code == code
    if code == 200:
        kwargs = update_uc.execute.call_args.kwargs
        assert kwargs["changes"] == {"status": target}
        assert kwargs["expected_status"] == current
        assert kwargs["created_by"] == USER_ID
        assert resp.json()["status"] == target
        github.push.assert_called_once()
    else:
        update_uc.execute.assert_not_called()
        github.push.assert_not_called()


@pytest.mark.parametrize("domain_id, code", [(DOMAIN_ID, 200), (OTHER_DOMAIN_ID, 403)])
def test_the_role_counts_only_in_its_own_domain(consumer_client, domain_id, code):
    """An Owner of one domain who is a Steward of another approves only in the first."""
    _as({DOMAIN_ID: OWNER, OTHER_DOMAIN_ID: STEWARD})
    update_uc, _ = _status_change("in_review", "active")
    app.dependency_overrides[get_get_data_contract_use_case]().execute.return_value = (
        _in_domain(_contract(status="in_review"), domain_id)
    )
    resp = consumer_client.post(STATUS_PATH, json={"status": "active"})
    assert resp.status_code == code
    assert update_uc.execute.called is (code == 200)


def test_status_change_explains_the_refusal(admin_client):
    _status_change("active")
    resp = admin_client.post(STATUS_PATH, json={"status": "draft"})
    assert resp.json()["detail"] == "A active contract cannot move to draft."


def test_status_change_of_an_unknown_contract_is_404(admin_client):
    _status_change("draft")
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: AsyncMock(
        execute=AsyncMock(return_value=None))
    assert admin_client.post(STATUS_PATH, json={"status": "in_review"}).status_code == 404


def test_status_change_lost_race_is_409(admin_client):
    update_uc, _ = _status_change("in_review", "active")
    update_uc.execute.side_effect = ContractStatusConflictError(
        "The contract is now draft. Reload and try again.")
    resp = admin_client.post(STATUS_PATH, json={"status": "active"})
    assert resp.status_code == 409
    assert resp.json()["detail"] == "The contract is now draft. Reload and try again."


def test_status_change_rejects_an_unknown_status(admin_client):
    _status_change("draft")
    assert admin_client.post(STATUS_PATH, json={"status": "published"}).status_code == 422


def test_put_with_status_is_refused(admin_client):
    resp, mock_update, _ = _put_contract(admin_client, {"status": "active"})
    assert resp.status_code == 422
    assert "Change the status with POST /data-contracts/{id}/status" in resp.text
    mock_update.execute.assert_not_called()


def test_put_while_in_review_is_409(admin_client):
    error = ContractInReviewError("This contract is in review. Withdraw it to edit.")
    resp, _, github = _put_contract(admin_client, {"title": "X"}, side_effect=error)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "This contract is in review. Withdraw it to edit."
    github.push.assert_not_called()


@pytest.mark.parametrize("status", ["active", "in_review", "deprecated"])
def test_create_refuses_any_status_but_draft(admin_client, status):
    mock_uc = AsyncMock()
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/data-contracts", json={
        "title": "Sales", "owner": "bob", "domain_id": str(DOMAIN_ID), "tier": 2,
        "status": status,
    })
    assert resp.status_code == 422
    mock_uc.execute.assert_not_called()


def test_create_is_always_a_draft(admin_client):
    mock_uc = AsyncMock()
    mock_uc.execute.return_value = _contract(title="Sales")
    app.dependency_overrides[get_create_data_contract_use_case] = lambda: mock_uc
    resp = admin_client.post("/api/v1/data-contracts", json={
        "title": "Sales", "owner": "bob", "domain_id": str(DOMAIN_ID), "tier": 2,
    })
    assert resp.status_code == 201
    assert mock_uc.execute.call_args.kwargs["status"] == "draft"


# ── Contract access layers: permissions on the detail ────────────────────────

NOTHING = {"edit": False, "delete": False, "transitions": [], "manage_stakeholders": False}


@pytest.mark.parametrize("role, stakeholder, status, expected", [
    (STEWARD, False, "draft",
     {"edit": True, "delete": False, "transitions": ["in_review"],
      "manage_stakeholders": True}),
    (STEWARD, False, "in_review",
     {"edit": False, "delete": False, "transitions": ["draft"],
      "manage_stakeholders": True}),
    (OWNER, False, "in_review",
     {"edit": False, "delete": True, "transitions": ["draft", "active"],
      "manage_stakeholders": True}),
    (OWNER, False, "active",
     {"edit": True, "delete": True, "transitions": ["deprecated", "retired"],
      "manage_stakeholders": False}),
    (None, True, "in_review", NOTHING),  # invited, of another domain
    (MEMBER, False, "active", NOTHING),
    (None, False, "active", NOTHING),
    ("admin", False, "retired",
     {"edit": False, "delete": True, "transitions": [], "manage_stakeholders": False}),
])
def test_detail_carries_the_callers_permissions(
    consumer_client, role, stakeholder, status, expected
):
    _as_one(role)
    _reads(_contract(status=status), stakeholder=stakeholder)
    resp = consumer_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}")
    assert resp.status_code == 200
    assert resp.json()["permissions"] == expected


def test_status_response_carries_the_new_permissions(consumer_client):
    _as({DOMAIN_ID: OWNER})
    _status_change("in_review", "active")
    resp = consumer_client.post(STATUS_PATH, json={"status": "active"})
    assert resp.json()["permissions"]["transitions"] == ["deprecated", "retired"]


def test_list_leaves_permissions_out(admin_client):
    _list([_contract(status="active")])
    assert admin_client.get("/api/v1/data-contracts").json()[0]["permissions"] is None


# ── Contract access layers: stakeholders of a draft ──────────────────────────

STAKEHOLDERS_PATH = f"/api/v1/data-contracts/{CONTRACT_ID}/stakeholders"
PUBLISHED_MESSAGE = "Published contracts are readable by everyone."


def _stakeholder_view(**kw):
    from backend.domain.entities.stakeholder_view import StakeholderView

    return StakeholderView(**{
        "user_id": USER_ID, "username": "ana", "role": "USER",
        "assigned_by_username": "joao", "assigned_at": NOW, **kw})


def _stakeholder_calls(status="draft", stakeholder=False):
    get_uc, assign_uc, remove_uc, sr = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
    get_uc.execute.return_value = _contract(status=status)
    assign_uc.execute.return_value = _stakeholder()
    sr.is_stakeholder = AsyncMock(return_value=stakeholder)
    sr.list_for_contract = AsyncMock(return_value=[_stakeholder_view()])
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: get_uc
    app.dependency_overrides[get_assign_stakeholder_use_case] = lambda: assign_uc
    app.dependency_overrides[get_remove_stakeholder_use_case] = lambda: remove_uc
    app.dependency_overrides[get_stakeholder_repository] = lambda: sr
    return assign_uc, remove_uc, sr


def test_list_stakeholders(admin_client):
    _, _, sr = _stakeholder_calls()
    resp = admin_client.get(STAKEHOLDERS_PATH)
    assert resp.status_code == 200
    [row] = resp.json()
    assert row["username"] == "ana"
    assert row["role"] == "USER"
    assert row["assigned_by_username"] == "joao"
    assert row["user_id"] == str(USER_ID)
    sr.list_for_contract.assert_awaited_once_with(CONTRACT_ID)


def test_stakeholder_list_follows_the_read_rule(consumer_client):
    _, _, sr = _stakeholder_calls(status="draft", stakeholder=False)
    resp = consumer_client.get(STAKEHOLDERS_PATH)
    assert resp.status_code == 403
    assert resp.json()["detail"] == DRAFT_MESSAGE
    sr.list_for_contract.assert_not_called()


@pytest.mark.parametrize("status", ["active", "deprecated", "retired"])
@pytest.mark.parametrize("method", ["post", "delete"])
def test_stakeholders_frozen_once_published(admin_client, method, status):
    assign_uc, remove_uc, _ = _stakeholder_calls(status=status)
    if method == "post":
        resp = admin_client.post(STAKEHOLDERS_PATH, json={"user_id": str(USER_ID)})
    else:
        resp = admin_client.delete(f"{STAKEHOLDERS_PATH}/{USER_ID}")
    assert resp.status_code == 409
    assert resp.json()["detail"] == PUBLISHED_MESSAGE
    assign_uc.execute.assert_not_called()
    remove_uc.execute.assert_not_called()


@pytest.mark.parametrize("role, post_code, delete_code", [
    (STEWARD, 201, 204),
    (OWNER, 201, 204),
    (MEMBER, 403, 403),
    (None, 403, 403),
    ("admin", 201, 204),
])
def test_who_invites(consumer_client, role, post_code, delete_code):
    _as_one(role)
    assign_uc, remove_uc, _ = _stakeholder_calls(status="in_review")
    post = consumer_client.post(STAKEHOLDERS_PATH, json={"user_id": str(USER_ID)})
    delete = consumer_client.delete(f"{STAKEHOLDERS_PATH}/{USER_ID}")
    assert (post.status_code, delete.status_code) == (post_code, delete_code)
    assert assign_uc.execute.called is (post_code == 201)
    assert remove_uc.execute.called is (delete_code == 204)


@pytest.mark.parametrize("method", ["get", "post", "delete"])
def test_stakeholders_of_an_unknown_contract_is_404(admin_client, method):
    _stakeholder_calls()
    app.dependency_overrides[get_get_data_contract_use_case] = lambda: AsyncMock(
        execute=AsyncMock(return_value=None))
    if method == "post":
        resp = admin_client.post(STAKEHOLDERS_PATH, json={"user_id": str(USER_ID)})
    elif method == "delete":
        resp = admin_client.delete(f"{STAKEHOLDERS_PATH}/{USER_ID}")
    else:
        resp = admin_client.get(STAKEHOLDERS_PATH)
    assert resp.status_code == 404


# ── Deleting a user ends their access first ────────────────────────────────


def _hooked_user_delete(spies, member_of=()):
    db = AsyncMock()
    db.fetch.side_effect = lambda *args: [{"domain_id": d} for d in member_of]
    app.dependency_overrides[get_db_connection] = lambda: db
    domains = AsyncMock()
    domains.remove_member.side_effect = spies.record("leave")
    app.dependency_overrides[get_domain_repository] = lambda: domains
    use_case = AsyncMock()
    use_case.execute.side_effect = spies.record("delete", True)
    app.dependency_overrides[get_delete_user_use_case] = lambda: use_case


def test_deleting_a_user_revokes_and_reconciles_before_the_delete(admin_client):
    from backend.domain.entities.data_product import DataProduct, OutputPort
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    owned, elsewhere = uuid.uuid4(), uuid.uuid4()
    product = DataProduct(
        id=owned, name="P", domain_id=DOMAIN_ID, output_ports=[OutputPort("o")]
    )
    spies = AccessSpies(products=[product], pairs=[(elsewhere, "exposicao")]).install()
    _hooked_user_delete(spies, member_of=[DOMAIN_ID])
    assert admin_client.delete(f"/api/v1/users/{USER_ID}").status_code == 204
    assert spies.names() == ["leave", "revoke", "reconcile", "reconcile", "delete"]
    assert spies.calls[1][1] == {"user_id": USER_ID, "reason": "User removed"}
    assert {spies.calls[2][1], spies.calls[3][1]} == {
        Scope(elsewhere, "exposicao"),
        Scope(owned),
    }


def test_a_failed_reconcile_does_not_block_deleting_a_user(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies(
        pairs=[(uuid.uuid4(), "p")], reconcile_error=RuntimeError("down")
    ).install()
    _hooked_user_delete(spies)
    assert admin_client.delete(f"/api/v1/users/{USER_ID}").status_code == 204
    assert spies.names() == ["revoke", "reconcile", "delete"]
