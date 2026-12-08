"""The platform as an OIDC relying party for its own GitHub Actions workflows.

Spec: docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md, A4.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from backend.infra.github_oidc import (
    GitHubOidcVerifier,
    InvalidOidcToken,
    get_oidc_verifier,
    require_workflow,
)

AUD = "https://dmplt-backend.example.azurecontainerapps.io"
ISSUER = "https://token.actions.githubusercontent.com"
WORKFLOW = "domain-identities.yml"
REF = (
    "data-mesh-platform-org/data-mesh-plt/.github/workflows/"
    "domain-identities.yml@refs/heads/main"
)


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class StubJwks:
    """Like PyJWKClient: finds the key by the token's kid, or raises."""

    def __init__(self, keys: dict):
        self._keys = keys

    def get_signing_key_from_jwt(self, token: str):
        kid = jwt.get_unverified_header(token).get("kid")
        if kid not in self._keys:
            raise jwt.PyJWKClientError(f"Unable to find a signing key for kid {kid}")
        return SimpleNamespace(key=self._keys[kid])


def _claims(**overrides) -> dict:
    claims = {
        "iss": ISSUER,
        "aud": AUD,
        "repository_id": "123",
        "job_workflow_ref": REF,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    claims.update(overrides)
    return claims


def _token(key, kid: str = "k1", **overrides) -> str:
    return jwt.encode(
        _claims(**overrides), key, algorithm="RS256", headers={"kid": kid}
    )


@pytest.fixture
def verifier(rsa_key):
    return GitHubOidcVerifier(
        AUD, "123", jwks=StubJwks({"k1": rsa_key.public_key()})
    )


def test_valid_token_returns_claims(verifier, rsa_key):
    claims = verifier.verify(_token(rsa_key), WORKFLOW)
    assert claims["repository_id"] == "123"
    assert claims["job_workflow_ref"] == REF


def test_rejects_other_issuer(verifier, rsa_key):
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, iss="https://evil.example"), WORKFLOW)


def test_rejects_other_audience(verifier, rsa_key):
    with pytest.raises(InvalidOidcToken):
        verifier.verify(
            _token(rsa_key, aud="https://github.com/data-mesh-platform-org"), WORKFLOW
        )


def test_rejects_other_repository_id(verifier, rsa_key):
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, repository_id="999"), WORKFLOW)


def test_rejects_other_workflow_file(verifier, rsa_key):
    other = REF.replace("domain-identities.yml", "ci.yml")
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, job_workflow_ref=other), WORKFLOW)


def test_rejects_pull_request_ref(verifier, rsa_key):
    pull = REF.replace("@refs/heads/main", "@refs/pull/7/merge")
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, job_workflow_ref=pull), WORKFLOW)


def test_rejects_expired(verifier, rsa_key):
    expired = datetime.now(UTC) - timedelta(minutes=1)
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, exp=expired), WORKFLOW)


def test_rejects_unknown_kid(verifier, rsa_key):
    with pytest.raises(InvalidOidcToken):
        verifier.verify(_token(rsa_key, kid="k2"), WORKFLOW)


# --- require_workflow: the FastAPI dependency the /internal endpoints use ---


def _app(verifier) -> TestClient:
    app = FastAPI()
    caller = require_workflow(WORKFLOW)

    @app.get("/probe")
    async def probe(claims: dict = Depends(caller)):
        return {"repository_id": claims["repository_id"]}

    app.dependency_overrides[get_oidc_verifier] = lambda: verifier
    return TestClient(app)


def test_require_workflow_returns_claims(verifier, rsa_key):
    response = _app(verifier).get(
        "/probe", headers={"Authorization": f"Bearer {_token(rsa_key)}"}
    )
    assert response.status_code == 200
    assert response.json() == {"repository_id": "123"}


def test_require_workflow_without_token_401(verifier):
    assert _app(verifier).get("/probe").status_code == 401


def test_require_workflow_pull_request_run_401(verifier, rsa_key):
    pull = REF.replace("@refs/heads/main", "@refs/pull/7/merge")
    response = _app(verifier).get(
        "/probe",
        headers={"Authorization": f"Bearer {_token(rsa_key, job_workflow_ref=pull)}"},
    )
    assert response.status_code == 401


def test_require_workflow_unconfigured_503(rsa_key):
    response = _app(None).get(
        "/probe", headers={"Authorization": f"Bearer {_token(rsa_key)}"}
    )
    assert response.status_code == 503
