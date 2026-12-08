"""The platform as an OIDC relying party for its own GitHub Actions workflows.

The workflows of data-mesh-plt (domain-identities.yml, later access-reconcile.yml)
call the platform's /internal endpoints with a GitHub Actions OIDC token as their
bearer: no secret is shared. A token is accepted only when GitHub signed it, for
the platform's audience, from this repository (by its immutable numeric id), from
the named workflow file on main. A pull-request run of the same file has another
job_workflow_ref, so it is refused.

Spec: docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md, A4.
"""

from collections.abc import Awaitable, Callable
from functools import cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool

from backend.infra.config import (
    PLATFORM_OIDC_AUDIENCE,
    PLATFORM_REPOSITORY,
    PLATFORM_REPOSITORY_ID,
)

GITHUB_ISSUER = "https://token.actions.githubusercontent.com"
GITHUB_JWKS_URL = f"{GITHUB_ISSUER}/.well-known/jwks"


class InvalidOidcToken(Exception):
    """The token is not one of the platform's own workflows."""


class GitHubOidcVerifier:
    def __init__(
        self,
        audience: str,
        repository_id: str,
        jwks: jwt.PyJWKClient | None = None,
    ) -> None:
        self._audience = audience
        self._repository_id = repository_id
        # GitHub rotates its keys rarely; an hour of caching keeps the JWKS
        # endpoint out of every request.
        self._jwks = jwks or jwt.PyJWKClient(
            GITHUB_JWKS_URL, cache_keys=True, lifespan=3600
        )

    def verify(self, token: str, workflow: str) -> dict[str, Any]:
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=GITHUB_ISSUER,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidOidcToken(str(exc)) from exc
        if str(claims.get("repository_id")) != self._repository_id:
            raise InvalidOidcToken("The token is not from the platform's repository")
        expected = f"{PLATFORM_REPOSITORY}/.github/workflows/{workflow}@refs/heads/main"
        if claims.get("job_workflow_ref") != expected:
            raise InvalidOidcToken(f"The token is not from {workflow} on main")
        return claims


@cache
def _verifier() -> GitHubOidcVerifier | None:
    # One per process, so the JWKS cache is shared.
    if not (PLATFORM_OIDC_AUDIENCE and PLATFORM_REPOSITORY_ID):
        return None
    return GitHubOidcVerifier(PLATFORM_OIDC_AUDIENCE, PLATFORM_REPOSITORY_ID)


def get_oidc_verifier() -> GitHubOidcVerifier | None:
    """None when PLATFORM_OIDC_AUDIENCE or PLATFORM_REPOSITORY_ID is not set."""
    return _verifier()


_bearer = HTTPBearer(auto_error=False)


def require_workflow(workflow: str) -> Callable[..., Awaitable[dict[str, Any]]]:
    """A dependency that admits only a token of ``workflow`` and returns its claims.

    Bind it once per workflow at module level, so tests can override it.
    """

    async def caller(
        credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
        verifier: GitHubOidcVerifier | None = Depends(get_oidc_verifier),
    ) -> dict[str, Any]:
        if verifier is None:
            raise HTTPException(
                status_code=503,
                detail="The platform's workflow identity is not configured",
            )
        if credentials is None:
            raise HTTPException(
                status_code=401, detail="A GitHub Actions OIDC token is required"
            )
        try:
            # PyJWKClient fetches the JWKS synchronously.
            return await run_in_threadpool(
                verifier.verify, credentials.credentials, workflow
            )
        except InvalidOidcToken:
            raise HTTPException(
                status_code=401, detail="Invalid GitHub Actions OIDC token"
            )

    return caller
