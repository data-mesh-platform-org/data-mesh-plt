"""A product's GitHub repository, created from the product page.

`POST /data-products/{id}/repository` renders the chosen dmplt-tech-scaffolds
template from the product and its contracts and pushes it as one commit, to a
new repository or to a platform repository that holds no code yet. Unlike the
automatic GitHub paths (contract push, archive, platform-file refresh), this is
an explicit action: its failures reach the user. See
docs/superpowers/specs/2026-12-05-product-scaffolds-design.md.
"""

import logging
import uuid
from typing import Any

import yaml
from fastapi import APIRouter, Depends, HTTPException

from backend.domain.entities.data_product import (
    DataProduct,
    DataProductRuleError,
    Implementation,
)
from backend.domain.entities.user import User
from backend.domain.interfaces.data_contract_repository import IDataContractRepository
from backend.domain.interfaces.data_product_repository import IDataProductRepository
from backend.infra.github_client import (
    GitHubClient,
    MissingWorkflowsPermission,
    RepoNameUnavailable,
    RepositoryArchived,
)
from backend.infra.scaffold_renderer import ScaffoldError, ScaffoldRenderer
from backend.interface.dependencies import (
    get_data_contract_repository,
    get_data_product_repository,
    get_get_data_product_use_case,
    get_github_client,
    get_scaffold_renderer,
    get_scaffold_settings,
)
from backend.interface.schemas.data_product import (
    DataProductResponseModel,
    RepositoryPreviewModel,
    RepositoryRequestModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_product.get import GetDataProductUseCase
from backend.use_cases.data_product.scaffold import (
    ScaffoldPlan,
    ScaffoldSettings,
    build_scaffold_plan,
    platform_files,
    product_tier,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# What the platform put in a product repository before scaffolds existed.
BARE_FILES = frozenset(
    {"README.md", "pipeline/.gitkeep", "tests/.gitkeep", "infrastructure/.gitkeep"}
)
_CLOSED_STATUSES = frozenset({"deprecated", "retired"})
_HAS_CODE = (
    "This repository already has code; the scaffold can only be applied by hand."
)
_WORKFLOWS = "The GitHub App needs the Workflows permission to write .github/workflows"


def repo_full_name(repo_url: str) -> str:
    """`owner/name` of a GitHub repository URL."""
    return "/".join(repo_url.rstrip("/").split("/")[-2:])


async def load_contract_state(
    product: DataProduct, contracts: IDataContractRepository
) -> tuple[dict[tuple[uuid.UUID, str], dict[str, Any]], dict[uuid.UUID, int]]:
    """The ODCS snapshot of every port's contract at its pinned version, and the
    tier of every output contract. Two queries, whatever the number of ports."""
    ports = [*product.input_ports, *product.output_ports]
    refs = list(
        dict.fromkeys(
            (p.contract_id, p.version)
            for p in ports
            if p.contract_id is not None and p.version
        )
    )
    yamls = await contracts.get_version_yamls(refs)
    snapshots = {ref: yaml.safe_load(text) or {} for ref, text in yamls.items()}
    output_ids = list(
        dict.fromkeys(p.contract_id for p in product.output_ports if p.contract_id)
    )
    tiers = {c.id: c.tier for c in await contracts.list_by_ids(output_ids)}
    return snapshots, tiers


async def _create_repo_with_fallback(
    github: GitHubClient, product: DataProduct, name: str
) -> dict:
    """Create the product repo, falling back to a product-unique name when the
    preferred one is held by a repo we must not touch (archived or foreign)."""
    purpose = product.description.get("purpose", "")
    try:
        return await github.create_product_repo(name, purpose)
    except RepoNameUnavailable:
        logger.info(
            "Repo name %s unavailable for product %s; using suffixed name",
            name,
            product.id,
        )
        return await github.create_product_repo(f"{name}-{product.id.hex[:8]}", purpose)


async def _found(product_id: uuid.UUID, use_case: GetDataProductUseCase) -> DataProduct:
    product = await use_case.execute(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    return product


def _existing_name(product: DataProduct) -> str | None:
    return repo_full_name(product.repo_url).split("/")[1] if product.repo_url else None


@router.get(
    "/data-products/{product_id}/repository/preview",
    response_model=RepositoryPreviewModel,
)
async def preview_repository(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
    settings: ScaffoldSettings = Depends(get_scaffold_settings),
    _: User = Depends(get_current_user),
):
    """What Create repository will make of this product: name, tier, ports and
    the outputs whose contract declares no Databricks server for dev."""
    product = await _found(product_id, use_case)
    snapshots, tiers = await load_contract_state(product, contracts)
    # The language does not change names, tier or locations.
    plan = build_scaffold_plan(
        product,
        Implementation("scala", None, None, settings.scaffolds_ref),
        snapshots,
        tiers,
        settings,
        repo=_existing_name(product),
    )
    return RepositoryPreviewModel(
        repo_name=plan.repo_name,
        tier=plan.tier,
        outputs=len(product.output_ports),
        inputs=len(product.input_ports),
        conventions=[{"port": p, "location": loc} for p, loc in plan.conventions],
    )


def _implementation(
    product: DataProduct, body: RepositoryRequestModel, ref: str
) -> Implementation:
    if product.status in _CLOSED_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="A deprecated or retired data product cannot get a repository",
        )
    if product.implementation is not None:
        raise HTTPException(
            status_code=409, detail="This product already has a scaffolded repository"
        )
    try:
        return Implementation(body.language, body.engine, body.template, ref)
    except DataProductRuleError as e:
        raise HTTPException(
            status_code=422, detail=[{"msg": m} for m in e.messages]
        ) from None


async def _render(renderer: ScaffoldRenderer, plan: ScaffoldPlan) -> dict[str, bytes]:
    try:
        return await renderer.render(plan.template_dir, plan.context)
    except ScaffoldError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


async def _github(call, *args: Any, **kwargs: Any) -> Any:
    """A GitHub call of the explicit action: refusals become HTTP errors."""
    try:
        return await call(*args, **kwargs)
    except MissingWorkflowsPermission:
        raise HTTPException(status_code=502, detail=_WORKFLOWS) from None
    except RepositoryArchived as e:
        raise HTTPException(
            status_code=409,
            detail=f"{e}: unarchive it on GitHub or apply the scaffold by hand",
        ) from None
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(
            "GitHub call %s failed", getattr(call, "__name__", call), exc_info=True
        )
        raise HTTPException(status_code=502, detail=f"GitHub refused: {e}") from None


@router.post(
    "/data-products/{product_id}/repository",
    response_model=DataProductResponseModel,
    status_code=201,
)
async def create_repository(
    product_id: uuid.UUID,
    body: RepositoryRequestModel,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    products: IDataProductRepository = Depends(get_data_product_repository),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
    github: GitHubClient | None = Depends(get_github_client),
    renderer: ScaffoldRenderer | None = Depends(get_scaffold_renderer),
    settings: ScaffoldSettings = Depends(get_scaffold_settings),
    _: User = Depends(get_current_user),
):
    """Render the chosen scaffold and push it as one commit. Rendering comes
    first, so a scaffold failure creates nothing on GitHub."""
    product = await _found(product_id, use_case)
    if github is None or renderer is None:
        raise HTTPException(status_code=503, detail="The GitHub integration is off")
    implementation = _implementation(product, body, renderer.ref)
    snapshots, tiers = await load_contract_state(product, contracts)

    def plan_for(name: str | None) -> ScaffoldPlan:
        return build_scaffold_plan(
            product, implementation, snapshots, tiers, settings, repo=name
        )

    plan = plan_for(_existing_name(product))
    files = await _render(renderer, plan)

    if product.repo_url:
        full_name = repo_full_name(product.repo_url)
        paths = await _github(github.tree_paths, full_name)
        if not set(paths) <= BARE_FILES:
            raise HTTPException(status_code=409, detail=_HAS_CODE)
    else:
        created = await _github(
            _create_repo_with_fallback, github, product, plan.repo_name
        )
        # Saved before the commit: a failed commit leaves a repository the
        # product points at, and Apply scaffold retries.
        await products.update_repo_url(product.id, created["html_url"])
        full_name = created["full_name"]
        if full_name.split("/")[1] != plan.repo_name:
            plan = plan_for(full_name.split("/")[1])
            files = await _render(renderer, plan)

    product.implementation = implementation
    files = {**files, **platform_files(product, plan.tier)}
    await _github(
        github.commit_files,
        full_name,
        files,
        f"chore: scaffold {plan.repo_name} from dmplt-tech-scaffolds {renderer.ref}",
        replace=True,
    )
    await products.set_implementation(product.id, implementation)
    saved = await _found(product_id, use_case)
    return DataProductResponseModel.model_validate(saved)


async def refresh_platform_files(
    github: GitHubClient | None,
    contracts: IDataContractRepository,
    product: DataProduct,
) -> None:
    """Rewrite odps.yaml and .dmplt/platform.yaml in a scaffolded product's
    repository. Warn-only, like the other automatic GitHub paths: a protected
    branch or a GitHub outage must not fail the product's save."""
    if github is None or not product.repo_url or product.implementation is None:
        return
    try:
        output_ids = [p.contract_id for p in product.output_ports if p.contract_id]
        tiers = {c.id: c.tier for c in await contracts.list_by_ids(output_ids)}
        await github.commit_files(
            repo_full_name(product.repo_url),
            platform_files(product, product_tier(product, tiers)),
            f"chore: refresh platform files from product {product.id}",
            replace=False,
        )
    except Exception:
        logger.warning(
            "Platform file refresh failed for product %s", product.id, exc_info=True
        )
