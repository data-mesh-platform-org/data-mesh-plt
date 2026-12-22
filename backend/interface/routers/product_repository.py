"""A product's GitHub repository, created from the product page.

`POST /data-products/{id}/repository` renders the chosen dmplt-tech-scaffolds
template from the product and its contracts and pushes it as one commit, to a
new repository or to a platform repository that holds no code yet. Unlike the
automatic GitHub paths (contract push, archive, platform-file refresh), this is
an explicit action: its failures reach the user.
"""

import dataclasses
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import yaml
from fastapi import APIRouter, Depends, HTTPException

from backend.domain.domain_identity import dev_client_id, identity_status
from backend.domain.entities.data_product import (
    DataProduct,
    DataProductRuleError,
    Implementation,
)
from backend.domain.entities.domain import Domain
from backend.domain.entities.user import User
from backend.domain.interfaces.data_contract_repository import IDataContractRepository
from backend.domain.interfaces.data_product_repository import IDataProductRepository
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.value_objects.user_role import UserRole
from backend.infra.databricks_client import DatabricksClient, DatabricksNotFound
from backend.infra.github_client import (
    CustomPropertyUndefined,
    GitHubClient,
    MissingRepositoryPermission,
    MissingWorkflowsPermission,
    RepoNameUnavailable,
    RepositoryArchived,
)
from backend.infra.postgres import get_db_connection
from backend.infra.scaffold_renderer import ScaffoldError, ScaffoldRenderer
from backend.interface.dependencies import (
    get_data_contract_repository,
    get_data_product_repository,
    get_databricks_client,
    get_domain_repository,
    get_get_data_product_use_case,
    get_github_client,
    get_scaffold_renderer,
    get_scaffold_settings,
)
from backend.interface.permissions import ensure_may_change_product, require_roles
from backend.interface.schemas.data_product import (
    DataProductResponseModel,
    RepositoryPreviewModel,
    RepositoryRequestModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_access.reconcile_core import schema_of
from backend.use_cases.data_access.table_trust import TableTrust
from backend.use_cases.data_product.get import GetDataProductUseCase
from backend.use_cases.data_product.locations import (
    existing_repo,
    output_tables,
    snapshot,
)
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
_WAITING = "Waiting for the domain's Databricks identity"
# The custom property GitHub puts in the repository's OIDC subject: the domain
# principal's federation policy accepts only tokens that carry its domain's id.
DOMAIN_PROPERTY = "dmplt_domain"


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


def _identity_ready(domain: Domain | None) -> bool:
    return domain is not None and (
        identity_status(
            domain.databricks_identity,
            domain.identity_requested_at,
            datetime.now(UTC),
        )
        == "ready"
    )


@router.get(
    "/data-products/{product_id}/repository/preview",
    response_model=RepositoryPreviewModel,
)
async def preview_repository(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
    domains: IDomainRepository = Depends(get_domain_repository),
    settings: ScaffoldSettings = Depends(get_scaffold_settings),
    _: User = Depends(get_current_user),
):
    """What Create repository will make of this product: name, tier, ports, the
    outputs whose contract declares no Databricks server for dev, and whether
    the domain's principal is ready."""
    product = await _found(product_id, use_case)
    domain = await domains.get_by_id(product.domain_id)
    snapshots, tiers = await load_contract_state(product, contracts)
    # The language does not change names, tier or locations.
    plan = build_scaffold_plan(
        product,
        Implementation("scala", None, None, settings.scaffolds_ref),
        snapshots,
        tiers,
        settings,
        repo=existing_repo(product),
    )
    return RepositoryPreviewModel(
        repo_name=plan.repo_name,
        tier=plan.tier,
        outputs=len(product.output_ports),
        inputs=len(product.input_ports),
        conventions=[{"port": p, "location": loc} for p, loc in plan.conventions],
        identity_ready=_identity_ready(domain),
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
        return Implementation(body.language, body.engine, body.template, ref, "domain")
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
    except (MissingRepositoryPermission, CustomPropertyUndefined) as e:
        raise HTTPException(status_code=502, detail=str(e)) from None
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
    domains: IDomainRepository = Depends(get_domain_repository),
    github: GitHubClient | None = Depends(get_github_client),
    renderer: ScaffoldRenderer | None = Depends(get_scaffold_renderer),
    settings: ScaffoldSettings = Depends(get_scaffold_settings),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    """Render the chosen scaffold and push it as one commit. Rendering comes
    first, so a scaffold failure creates nothing on GitHub. The repository
    deploys as its domain's principal, so the domain's must be ready, and only
    those who change the product create it."""
    product = await _found(product_id, use_case)
    await ensure_may_change_product(user, db, {product.domain_id})
    if github is None or renderer is None:
        raise HTTPException(status_code=503, detail="The GitHub integration is off")
    implementation = _implementation(product, body, renderer.ref)
    domain = await domains.get_by_id(product.domain_id)
    if not _identity_ready(domain):
        raise HTTPException(status_code=409, detail=_WAITING)
    snapshots, tiers = await load_contract_state(product, contracts)

    def plan_for(name: str | None) -> ScaffoldPlan:
        return build_scaffold_plan(
            product, implementation, snapshots, tiers, settings, repo=name
        )

    plan = plan_for(existing_repo(product))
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

    # Before the first commit, so the first CI run already deploys as the domain.
    await _github(
        github.set_custom_property, full_name, DOMAIN_PROPERTY, str(product.domain_id)
    )
    await _github(github.opt_in_oidc_template, full_name)

    product.implementation = implementation
    client_id = dev_client_id(domain.databricks_identity)
    files = {**files, **platform_files(product, plan.tier, client_id)}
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


async def domain_client_id(
    product: DataProduct, domains: IDomainRepository
) -> str | None:
    """The client id a scaffolded repository deploys as, when it deploys as its
    domain; None for repositories still on the organization-wide principal."""
    if product.implementation is None or product.implementation.identity != "domain":
        return None
    domain = await domains.get_by_id(product.domain_id)
    return dev_client_id(domain.databricks_identity) if domain else None


async def refresh_platform_files(
    github: GitHubClient | None,
    contracts: IDataContractRepository,
    domains: IDomainRepository,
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
        client_id = await domain_client_id(product, domains)
        await github.commit_files(
            repo_full_name(product.repo_url),
            platform_files(product, product_tier(product, tiers), client_id),
            f"chore: refresh platform files from product {product.id}",
            replace=False,
        )
    except Exception:
        logger.warning(
            "Platform file refresh failed for product %s", product.id, exc_info=True
        )


# --- Move a repository from the organization-wide principal to its domain's ---

_UC = "/api/2.1/unity-catalog"


class _StepFailed(Exception):
    pass


class _Steps:
    """Runs the move's steps in order; a failure names the step and what was
    already done, so the admin knows where to pick up (every step repeats
    safely)."""

    def __init__(self) -> None:
        self.done: list[str] = []

    async def run(
        self, failure: str, done: str, call, *args: Any, **kwargs: Any
    ) -> Any:
        try:
            result = await call(*args, **kwargs)
        except Exception as e:
            already = ", ".join(self.done) or "nothing"
            raise _StepFailed(f"Could not {failure}: {e}. Already done: {already}.")
        self.done.append(done)
        return result


def _dev_schemas(
    product: DataProduct, snapshots, trust: TableTrust
) -> list[tuple[str, str]]:
    """(catalog, schema) of each distinct dev location of the product's outputs.
    409 for one its port may not open: it can be another domain's."""
    tables = output_tables(product, snapshots, existing_repo(product))
    found = {}
    for port in product.output_ports:
        for table in tables[port.name]:
            location = table.locations["dev"]
            if not location:
                continue
            contract = snapshot(port, snapshots)
            reason = trust.withheld(product, port, contract, "dev", location)
            if reason:
                raise HTTPException(
                    status_code=409, detail=f"{reason}: {schema_of(location)}"
                )
            found[tuple(location.split(".")[:2])] = None
    return list(found)


async def _transfer_schema(
    databricks: DatabricksClient, catalog: str, schema: str, owner: str
) -> list[str]:
    """Give the schema and its tables to `owner`; the full names of the tables.
    A schema the product never deployed does not exist: nothing to transfer."""
    try:
        await databricks.patch(f"{_UC}/schemas/{catalog}.{schema}", {"owner": owner})
    except DatabricksNotFound:
        return []
    names, token = [], None
    while True:
        params = {"catalog_name": catalog, "schema_name": schema}
        if token:
            params["page_token"] = token
        page = await databricks.get(f"{_UC}/tables", params)
        names += [t["full_name"] for t in page.get("tables") or []]
        token = page.get("next_page_token")
        if not token:
            return names


@router.post(
    "/data-products/{product_id}/repository/domain-identity",
    response_model=DataProductResponseModel,
)
async def move_to_domain_identity(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    products: IDataProductRepository = Depends(get_data_product_repository),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
    domains: IDomainRepository = Depends(get_domain_repository),
    github: GitHubClient | None = Depends(get_github_client),
    databricks: DatabricksClient | None = Depends(get_databricks_client),
    _: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)),
):
    """Make a repository scaffolded before domain identities deploy as its
    domain's principal: the domain in its OIDC subject, its dev schemas and
    tables owned by the domain principal (the next deploy overwrites them), and
    the client id in platform.yaml."""
    product = await _found(product_id, use_case)
    implementation = product.implementation
    if implementation is None or not product.repo_url:
        raise HTTPException(
            status_code=409, detail="This product has no scaffolded repository"
        )
    if implementation.identity == "domain":
        raise HTTPException(
            status_code=409, detail="This repository already deploys as its domain"
        )
    domain = await domains.get_by_id(product.domain_id)
    if not _identity_ready(domain):
        raise HTTPException(status_code=409, detail=_WAITING)
    if github is None or databricks is None:
        raise HTTPException(
            status_code=503, detail="The GitHub or Databricks integration is off"
        )
    client_id = dev_client_id(domain.databricks_identity)
    full_name = repo_full_name(product.repo_url)
    snapshots, tiers = await load_contract_state(product, contracts)
    trust = TableTrust(
        await products.list(), await contracts.published_versions(list(snapshots))
    )
    schemas = _dev_schemas(product, snapshots, trust)
    steps = _Steps()
    try:
        await steps.run(
            "set the repository's domain",
            "set the repository's domain",
            github.set_custom_property,
            full_name,
            DOMAIN_PROPERTY,
            str(product.domain_id),
        )
        await steps.run(
            "opt in to the domain's OIDC subject",
            "opted in to the domain's OIDC subject",
            github.opt_in_oidc_template,
            full_name,
        )
        for catalog, schema in schemas:
            tables = await steps.run(
                f"transfer ownership of {catalog}.{schema}",
                f"transferred {catalog}.{schema}",
                _transfer_schema,
                databricks,
                catalog,
                schema,
                client_id,
            )
            for table in tables:
                await steps.run(
                    f"transfer ownership of {table}",
                    f"transferred {table}",
                    databricks.patch,
                    f"{_UC}/tables/{table}",
                    {"owner": client_id},
                )
        moved = dataclasses.replace(implementation, identity="domain")
        product.implementation = moved
        await steps.run(
            "refresh the platform files",
            "refreshed the platform files",
            github.commit_files,
            full_name,
            platform_files(product, product_tier(product, tiers), client_id),
            f"chore: deploy {full_name.split('/')[1]} as its domain's principal",
            replace=False,
        )
    except _StepFailed as e:
        logger.warning("Move to domain identity of %s: %s", product.id, e)
        raise HTTPException(status_code=502, detail=str(e)) from None
    await products.set_implementation(product.id, moved)
    return DataProductResponseModel.model_validate(await _found(product_id, use_case))
