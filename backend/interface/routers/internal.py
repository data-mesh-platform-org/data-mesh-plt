"""Endpoints only the platform's own GitHub Actions workflows may call.

Each accepts a GitHub Actions OIDC token from one workflow file of data-mesh-plt
on main (backend/infra/github_oidc.py), never a user's token.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException

from backend.domain.naming import slugify
from backend.infra.github_oidc import require_workflow
from backend.interface.dependencies import get_domain_repository
from backend.interface.schemas.domain import (
    DomainIdentityModel,
    InternalDomainResponse,
)

router = APIRouter()

# Bound once, so tests and callers share the same dependency object.
domain_identities_caller = require_workflow("domain-identities.yml")


@router.get("/internal/domains", response_model=list[InternalDomainResponse])
async def list_domains_for_identities(
    _claims: dict = Depends(domain_identities_caller),
    repo=Depends(get_domain_repository),
):
    """The domains the identity stack keeps a Databricks principal for."""
    return [
        InternalDomainResponse(id=str(d.id), slug=slugify(d.name))
        for d in await repo.list()
    ]


@router.put("/internal/domains/{domain_id}/identity", status_code=204)
async def report_domain_identity(
    domain_id: uuid.UUID,
    body: DomainIdentityModel,
    _claims: dict = Depends(domain_identities_caller),
    repo=Depends(get_domain_repository),
):
    """The identity workflow reports the client id of a domain's principal."""
    if not await repo.set_identity(domain_id, body.model_dump()):
        raise HTTPException(status_code=404, detail="Domain not found")
