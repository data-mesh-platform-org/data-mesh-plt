"""The /internal endpoints the platform's own workflows call."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from backend.domain.entities.access_request import AccessRequest
from backend.domain.entities.domain import Domain, RemovedDomain
from backend.infra.github_oidc import InvalidOidcToken, get_oidc_verifier
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import get_domain_repository
from backend.main import app
from backend.use_cases.data_access.reconcile import Scope
from tests.unit.interface.access_spies import AccessSpies

NOW = datetime.now(tz=UTC)
RISCO = uuid.uuid4()
COBRANCA = uuid.uuid4()
GONE = uuid.uuid4()
PRODUCT = uuid.uuid4()
BEARER = {"Authorization": "Bearer a-github-actions-token"}


class StubVerifier:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def verify(self, token: str, workflow: str) -> dict:
        self.calls.append((token, workflow))
        if self.error:
            raise self.error
        return {"repository_id": "1087487046"}


def _domain(domain_id, name, schema_name) -> Domain:
    return Domain(
        id=domain_id,
        name=name,
        schema_name=schema_name,
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.fixture
def repo():
    repo = AsyncMock()
    repo.list.return_value = [
        _domain(RISCO, "Risco", "risco"),
        # Created as "Recuperação": its schemas kept that name.
        _domain(COBRANCA, "Cobrança", "recuperacao"),
    ]
    repo.list_removed.return_value = []
    repo.get_by_id.return_value = _domain(RISCO, "Risco", "risco")
    repo.set_identity.return_value = True
    repo.record_removal.return_value = True
    return repo


@pytest.fixture
def verifier():
    return StubVerifier()


@pytest.fixture
def spies():
    spies = AccessSpies()
    spies.requests.approved.return_value = []
    return spies


@pytest.fixture
def client(repo, verifier, spies):
    spies.install()
    app.dependency_overrides[get_db_connection] = lambda: AsyncMock()
    app.dependency_overrides[get_domain_repository] = lambda: repo
    app.dependency_overrides[get_oidc_verifier] = lambda: verifier
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_list_domains_returns_what_the_stack_names_things_after(client, verifier):
    response = client.get("/api/v1/internal/domains", headers=BEARER)
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": str(RISCO),
            "slug": "risco",
            "schema_name": "risco",
            "removed": False,
        },
        {
            "id": str(COBRANCA),
            "slug": "cobranca",
            "schema_name": "recuperacao",
            "removed": False,
        },
    ]
    assert verifier.calls == [("a-github-actions-token", "domain-identities.yml")]


def test_put_identity_stores_it(client, repo):
    response = client.put(
        f"/api/v1/internal/domains/{RISCO}/identity",
        headers=BEARER,
        json={"dev": {"client_id": "0b6c1d6e-1111-4c1f-9a43-5a1c5bb0e8f2"}},
    )
    assert response.status_code == 204
    repo.set_identity.assert_awaited_once_with(
        RISCO, {"dev": {"client_id": "0b6c1d6e-1111-4c1f-9a43-5a1c5bb0e8f2"}}
    )


def test_put_identity_unknown_domain_404(client, repo, spies):
    repo.get_by_id.return_value = None
    repo.set_identity.return_value = False
    response = client.put(
        f"/api/v1/internal/domains/{uuid.uuid4()}/identity",
        headers=BEARER,
        json={"dev": {"client_id": "x"}},
    )
    assert response.status_code == 404
    repo.set_identity.assert_awaited_once()
    assert spies.calls == []


def _approved(port, **grantee) -> AccessRequest:
    return AccessRequest(
        id=uuid.uuid4(),
        product_id=PRODUCT,
        port_name=port,
        contract_id=uuid.uuid4(),
        status="approved",
        **grantee,
    )


def _report_identity(client, client_id="risco-app"):
    return client.put(
        f"/api/v1/internal/domains/{RISCO}/identity",
        headers=BEARER,
        json={"dev": {"client_id": client_id}},
    )


@pytest.mark.parametrize("before", [None, {"dev": {"client_id": "old-app"}}])
def test_a_new_identity_applies_what_the_domain_was_approved_for(
    client, repo, spies, before
):
    """The approvals came first: without this they wait for the daily pass."""
    repo.get_by_id.return_value.databricks_identity = before
    repo.set_identity.side_effect = spies.record("identity", True)
    spies.requests.approved.return_value = [
        _approved("exposicao", grantee_domain_id=RISCO),
        _approved("limites", grantee_domain_id=COBRANCA),
        _approved("perdas", grantee_user_id=uuid.uuid4()),
    ]
    assert _report_identity(client).status_code == 204
    # Stored first, since the pass reads the principal from the domain.
    assert spies.names() == ["identity", "reconcile"]
    assert spies.calls[-1] == ("reconcile", Scope(PRODUCT, "exposicao"))


def test_an_identity_reported_again_reconciles_nothing(client, repo, spies):
    """The workflow reports every domain on every run."""
    repo.get_by_id.return_value.databricks_identity = {"dev": {"client_id": "risco-app"}}
    spies.requests.approved.return_value = [
        _approved("exposicao", grantee_domain_id=RISCO)
    ]
    assert _report_identity(client).status_code == 204
    repo.set_identity.assert_awaited_once()
    assert spies.calls == []


def test_an_identity_is_stored_even_if_the_reconcile_fails(client, repo, spies):
    spies.reconcile.run.side_effect = RuntimeError("down")
    spies.requests.approved.return_value = [
        _approved("exposicao", grantee_domain_id=RISCO)
    ]
    assert _report_identity(client).status_code == 204
    repo.set_identity.assert_awaited_once()
    spies.reconcile.run.assert_awaited_once()


def test_put_identity_empty_client_id_422(client, repo):
    response = client.put(
        f"/api/v1/internal/domains/{RISCO}/identity",
        headers=BEARER,
        json={"dev": {"client_id": ""}},
    )
    assert response.status_code == 422
    repo.set_identity.assert_not_awaited()


def test_no_token_401(client, repo):
    assert client.get("/api/v1/internal/domains").status_code == 401
    response = client.put(
        f"/api/v1/internal/domains/{RISCO}/identity", json={"dev": {"client_id": "x"}}
    )
    assert response.status_code == 401
    repo.set_identity.assert_not_awaited()


def test_verifier_raising_401(client, verifier, repo):
    verifier.error = InvalidOidcToken("not from domain-identities.yml on main")
    assert client.get("/api/v1/internal/domains", headers=BEARER).status_code == 401
    repo.list.assert_not_awaited()
    assert _report(client, {"cleared": True}).status_code == 401
    repo.record_removal.assert_not_awaited()


# None: deleted before domains had schemas of their own.
@pytest.mark.parametrize("schema_name", ["meu_coracao", None])
def test_deleted_domains_are_listed_as_removed(client, repo, schema_name):
    repo.list_removed.return_value = [RemovedDomain(GONE, "Meu Coração", schema_name)]
    listed = client.get("/api/v1/internal/domains", headers=BEARER).json()
    assert listed[-1] == {
        "id": str(GONE),
        "slug": "meu-coracao",
        "schema_name": schema_name,
        "removed": True,
    }
    assert [d["removed"] for d in listed] == [False, False, True]


def _report(client, body, headers=BEARER):
    return client.put(
        f"/api/v1/internal/domains/{GONE}/removal", headers=headers, json=body
    )


@pytest.mark.parametrize(
    ("body", "stored"),
    [
        ({"cleared": True}, (True, [])),
        ({"cleared": False, "holds": ["schema dev.x"]}, (False, ["schema dev.x"])),
    ],
)
def test_a_removal_is_stored_as_reported(client, repo, verifier, body, stored):
    assert _report(client, body).status_code == 204
    repo.record_removal.assert_awaited_once_with(GONE, *stored)
    assert verifier.calls == [("a-github-actions-token", "domain-identities.yml")]


def test_the_removal_of_a_domain_never_deleted_is_404(client, repo):
    repo.record_removal.return_value = False
    response = _report(client, {"cleared": True})
    assert response.status_code == 404
    assert response.json()["detail"] == "No deletion of this domain is recorded"


@pytest.mark.parametrize(
    "body",
    [{"cleared": True, "holds": ["schema dev.x"]}, {"cleared": False, "holds": []}],
)
def test_a_removal_is_either_cleared_or_held(client, repo, body):
    assert _report(client, body).status_code == 422
    repo.record_removal.assert_not_awaited()


def test_a_removal_without_a_token_is_401(client, repo):
    assert _report(client, {"cleared": True}, headers={}).status_code == 401
    repo.record_removal.assert_not_awaited()
