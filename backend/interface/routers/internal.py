"""Endpoints only the platform's own GitHub Actions workflows may call.

Each accepts a GitHub Actions OIDC token from one workflow file of data-mesh-plt
on main (backend/infra/github_oidc.py), never a user's token.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException

from backend.domain.naming import slugify
from backend.infra.github_oidc import require_workflow
from backend.interface.dependencies import get_domain_repository, get_reconcile_access
from backend.interface.schemas.access_request import RunSummaryModel
from backend.interface.schemas.domain import (
    DomainIdentityModel,
    DomainRemovalModel,
    InternalDomainResponse,
)
from backend.use_cases.data_access.reconcile import ReconcileAccess

router = APIRouter()

# Bound once, so tests and callers share the same dependency object.
domain_identities_caller = require_workflow("domain-identities.yml")
access_reconcile_caller = require_workflow("access-reconcile.yml")


@router.get("/internal/domains", response_model=list[InternalDomainResponse])
async def list_domains_for_identities(
    _claims: dict = Depends(domain_identities_caller),
    repo=Depends(get_domain_repository),
):
    """The domains the identity stack keeps a Databricks principal for, then the
    deleted ones whose principal is still to be removed: a domain merely missing
    from this list keeps its principal."""
    live, gone = await repo.list(), await repo.list_removed()
    return [
        InternalDomainResponse(id=str(d.id), slug=slugify(d.name), removed=removed)
        for domains, removed in ((live, False), (gone, True))
        for d in domains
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


@router.put("/internal/domains/{domain_id}/removal", status_code=204)
async def report_domain_removal(
    domain_id: uuid.UUID,
    body: DomainRemovalModel,
    _claims: dict = Depends(domain_identities_caller),
    repo=Depends(get_domain_repository),
):
    """The identity workflow reports that a deleted domain's principal is gone, or
    what it still owns."""
    if not await repo.record_removal(domain_id, body.cleared, body.holds):
        raise HTTPException(
            status_code=404, detail="No deletion of this domain is recorded"
        )


@router.post("/internal/access/reconcile", response_model=RunSummaryModel)
async def reconcile_access(
    dry_run: bool = False,
    _claims: dict = Depends(access_reconcile_caller),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
):
    """The daily full pass: expire what is due, then keep Unity Catalog in step.
    The Container App scales to zero, so the schedule lives in GitHub Actions."""
    return await reconcile.run(None, dry_run=dry_run, force=False)
