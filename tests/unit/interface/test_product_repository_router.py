"""The product repository routes: preview and create (or apply) a scaffold."""

import dataclasses
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.domain.entities.data_product import DataProduct, Implementation, OutputPort
from backend.domain.entities.domain import Domain
from backend.domain.entities.user import User
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.databricks_client import DatabricksError, DatabricksNotFound
from backend.infra.github_client import (
    CustomPropertyUndefined,
    MissingRepositoryPermission,
    MissingWorkflowsPermission,
    RepoNameUnavailable,
    RepositoryArchived,
)
from backend.infra.postgres import get_db_connection
from backend.infra.scaffold_renderer import ScaffoldError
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
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.data_product.scaffold import ScaffoldSettings

NOW = datetime.now(tz=timezone.utc)
PRODUCT_ID = uuid.uuid4()
DOMAIN_ID = uuid.uuid4()
CLIENT_ID = "0b6c1d6e-domain-principal"
CONTRACT_ID = uuid.uuid4()
NAME = "dp-marketing-orders-product"
URL = f"https://github.com/acme/{NAME}"
PYTHON = {"language": "python", "engine": "pyspark", "template": "pipeline"}
BARE = ["README.md", "pipeline/.gitkeep", "tests/.gitkeep", "infrastructure/.gitkeep"]
RENDERED = {"README.md": b"# Orders", ".github/workflows/ci.yml": b"on: pull_request"}


def _product(**kw) -> DataProduct:
    fields = {
        "id": PRODUCT_ID,
        "name": "Orders Product",
        "domain_id": DOMAIN_ID,
        "domain": "Marketing",
        "status": "active",
        "output_ports": [OutputPort("orders", CONTRACT_ID, "1.0.0", id=uuid.uuid4())],
        "created_at": NOW,
        "updated_at": NOW,
    }
    return DataProduct(**{**fields, **kw})


@pytest.fixture
def env():
    """Every dependency of the routes, as mocks the test can read back."""
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid.uuid4(),
        name="Admin",
        email=Email("admin@example.com"),
        role=UserRole.PLATFORM_ADMIN,
    )
    app.dependency_overrides[get_db_connection] = lambda: AsyncMock()
    github = AsyncMock()
    github.create_product_repo.return_value = {
        "html_url": URL,
        "full_name": f"acme/{NAME}",
    }
    github.commit_files.return_value = "COMMIT"
    renderer = AsyncMock()
    renderer.ref = "v2.0.0"
    renderer.render.return_value = dict(RENDERED)
    products = AsyncMock()
    contracts = AsyncMock()
    contracts.get_version_yamls.return_value = {}
    contracts.list_by_ids.return_value = [SimpleNamespace(id=CONTRACT_ID, tier=2)]
    get = AsyncMock()
    get.execute.return_value = _product()
    domains = AsyncMock()
    domains.get_by_id.return_value = _domain(ready=True)
    for dependency, mock in (
        (get_domain_repository, domains),
        (get_github_client, github),
        (get_scaffold_renderer, renderer),
        (get_data_product_repository, products),
        (get_data_contract_repository, contracts),
        (get_get_data_product_use_case, get),
    ):
        # A closure, not a default argument: FastAPI would read a parameter as a
        # query value and deep-copy its default.
        app.dependency_overrides[dependency] = (lambda m: lambda: m)(mock)
    app.dependency_overrides[get_scaffold_settings] = lambda: ScaffoldSettings(
        "https://adb-1.azuredatabricks.net", "acme/dmplt-gh-workflows", "v2.0.0"
    )
    yield SimpleNamespace(
        client=TestClient(app),
        github=github,
        renderer=renderer,
        products=products,
        contracts=contracts,
        get=get,
        domains=domains,
    )
    app.dependency_overrides.clear()


def _domain(ready: bool) -> Domain:
    return Domain(
        id=DOMAIN_ID,
        name="Marketing",
        databricks_identity={"dev": {"client_id": CLIENT_ID}} if ready else None,
        identity_requested_at=NOW,
    )


def _create(env, body=None):
    return env.client.post(
        f"/api/v1/data-products/{PRODUCT_ID}/repository", json=body or PYTHON
    )


def test_create_makes_the_repo_saves_the_url_commits_then_records(env):
    order = []
    env.products.update_repo_url.side_effect = lambda *a: order.append("url")
    env.github.commit_files.side_effect = lambda *a, **k: order.append("commit")
    env.products.set_implementation.side_effect = lambda *a: order.append("impl")
    impl = Implementation("python", "pyspark", "pipeline", "v2.0.0", "domain")
    env.get.execute.side_effect = [
        _product(),
        _product(repo_url=URL, implementation=impl),
    ]
    resp = _create(env)
    assert resp.status_code == 201
    assert resp.json()["implementation"]["engine"] == "pyspark"
    assert order == ["url", "commit", "impl"]
    env.github.create_product_repo.assert_awaited_once_with(NAME, "")
    env.products.update_repo_url.assert_awaited_once_with(PRODUCT_ID, URL)
    full_name, files, message = env.github.commit_files.await_args.args
    assert full_name == f"acme/{NAME}"
    assert set(files) == set(RENDERED) | {"odps.yaml", ".dmplt/platform.yaml"}
    assert message == f"chore: scaffold {NAME} from dmplt-tech-scaffolds v2.0.0"
    assert env.github.commit_files.await_args.kwargs == {"replace": True}
    env.products.set_implementation.assert_awaited_once_with(PRODUCT_ID, impl)
    template_dir, context = env.renderer.render.await_args.args
    assert (template_dir, context["tier"], context["engine"]) == (
        "python-data-product",
        "2",
        "pyspark",
    )


def _be(role, member_of=()):
    db = AsyncMock()
    db.fetch.return_value = [{"domain_id": d} for d in member_of]
    app.dependency_overrides[get_db_connection] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid.uuid4(), name="Ana", email=Email("ana@example.com"), role=role
    )


@pytest.mark.parametrize("role", [UserRole.DATA_OWNER, UserRole.DATA_STEWARD])
def test_who_edits_the_product_creates_its_repository(env, role):
    _be(role, [DOMAIN_ID])
    assert _create(env).status_code == 201


@pytest.mark.parametrize(
    ("role", "member_of", "detail"),
    [
        (UserRole.DATA_OWNER, [], "Not a member of this product's domain"),
        (UserRole.DATA_STEWARD, [], "Not a member of this product's domain"),
        (
            UserRole.DATA_CONSUMER,
            [DOMAIN_ID],
            "Only Data Owners and Data Stewards of its domain can change a product",
        ),
    ],
)
def test_no_one_else_creates_a_repository(env, role, member_of, detail):
    """It deploys as the domain's principal."""
    _be(role, member_of)
    resp = _create(env)
    assert (resp.status_code, resp.json()["detail"]) == (403, detail)
    env.renderer.render.assert_not_awaited()
    env.github.create_product_repo.assert_not_awaited()


def test_contract_state_costs_two_queries(env):
    resp = _create(env)
    assert resp.status_code == 201, resp.text
    env.contracts.get_version_yamls.assert_awaited_once_with([(CONTRACT_ID, "1.0.0")])
    env.contracts.list_by_ids.assert_awaited_once_with([CONTRACT_ID])


def test_a_taken_name_falls_back_and_renders_with_the_new_name(env):
    suffixed = f"{NAME}-{PRODUCT_ID.hex[:8]}"
    env.github.create_product_repo.side_effect = [
        RepoNameUnavailable("archived"),
        {
            "html_url": f"https://github.com/acme/{suffixed}",
            "full_name": f"acme/{suffixed}",
        },
    ]
    assert _create(env).status_code == 201
    contexts = [c.args[1] for c in env.renderer.render.await_args_list]
    assert [c["repo_name"] for c in contexts] == [NAME, suffixed]
    assert env.github.commit_files.await_args.args[0] == f"acme/{suffixed}"


def test_apply_scaffold_commits_on_top_of_a_bare_repository(env):
    env.get.execute.return_value = _product(repo_url=URL)
    env.github.tree_paths.return_value = BARE
    assert _create(env).status_code == 201
    env.github.create_product_repo.assert_not_awaited()
    env.github.tree_paths.assert_awaited_once_with(f"acme/{NAME}")
    assert env.github.commit_files.await_args.args[0] == f"acme/{NAME}"


def test_a_repository_with_code_is_409_and_untouched(env):
    env.get.execute.return_value = _product(repo_url=URL)
    env.github.tree_paths.return_value = [*BARE, "src/job.py"]
    resp = _create(env)
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "This repository already has code; the scaffold can only be applied by hand."
    )
    env.github.commit_files.assert_not_awaited()
    env.products.set_implementation.assert_not_awaited()


def test_an_archived_repository_is_409_naming_it(env):
    env.get.execute.return_value = _product(repo_url=URL)
    env.github.tree_paths.return_value = BARE
    env.github.commit_files.side_effect = RepositoryArchived(f"acme/{NAME} is archived")
    resp = _create(env)
    assert resp.status_code == 409
    assert f"acme/{NAME}" in resp.json()["detail"]
    env.products.set_implementation.assert_not_awaited()


def test_an_already_scaffolded_product_is_409(env):
    env.get.execute.return_value = _product(
        repo_url=URL, implementation=Implementation("scala", None, None, "v2.0.0")
    )
    resp = _create(env)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "This product already has a scaffolded repository"
    env.renderer.render.assert_not_awaited()


@pytest.mark.parametrize("status", ["deprecated", "retired"])
def test_a_deprecated_or_retired_product_is_422(env, status):
    env.get.execute.return_value = _product(status=status)
    resp = _create(env)
    assert resp.status_code == 422
    env.renderer.render.assert_not_awaited()


def test_an_invalid_combination_is_422_with_the_aggregate_messages(env):
    resp = _create(env, {"language": "python"})
    assert resp.status_code == 422
    assert [d["msg"] for d in resp.json()["detail"]] == [
        "A Python product needs an engine: pyspark or polars",
        "A Python product needs a template: pipeline or ml-model",
    ]


def test_a_scaffold_error_is_502_and_nothing_is_created(env):
    env.renderer.render.side_effect = ScaffoldError(
        "Could not read the scaffold at v2.0.0"
    )
    resp = _create(env)
    assert resp.status_code == 502
    assert "v2.0.0" in resp.json()["detail"]
    env.github.create_product_repo.assert_not_awaited()


def test_missing_workflows_permission_is_502_and_keeps_the_url(env):
    env.github.commit_files.side_effect = MissingWorkflowsPermission("x")
    resp = _create(env)
    assert resp.status_code == 502
    assert resp.json()["detail"] == (
        "The GitHub App needs the Workflows permission to write .github/workflows"
    )
    env.products.update_repo_url.assert_awaited_once_with(PRODUCT_ID, URL)
    env.products.set_implementation.assert_not_awaited()


def test_a_github_failure_on_commit_is_502(env):
    env.github.commit_files.side_effect = RuntimeError("GitHub API 500: boom")
    resp = _create(env)
    assert resp.status_code == 502
    assert "boom" in resp.json()["detail"]


def test_without_github_it_is_503(env):
    app.dependency_overrides[get_github_client] = lambda: None
    app.dependency_overrides[get_scaffold_renderer] = lambda: None
    assert _create(env).status_code == 503


def test_an_unknown_product_is_404(env):
    env.get.execute.return_value = None
    assert _create(env).status_code == 404
    preview = env.client.get(f"/api/v1/data-products/{PRODUCT_ID}/repository/preview")
    assert preview.status_code == 404


def test_preview_shows_the_name_tier_ports_and_conventions(env):
    resp = env.client.get(f"/api/v1/data-products/{PRODUCT_ID}/repository/preview")
    assert resp.status_code == 200
    assert resp.json() == {
        "repo_name": NAME,
        "tier": 2,
        "outputs": 1,
        "inputs": 0,
        "conventions": [
            {"port": "orders", "location": "dev.marketing_orders_product.orders"}
        ],
        "identity_ready": True,
    }


def test_preview_of_a_bare_repository_keeps_its_name(env):
    env.get.execute.return_value = _product(repo_url=URL + "-1a2b3c4d")
    body = env.client.get(
        f"/api/v1/data-products/{PRODUCT_ID}/repository/preview"
    ).json()
    assert body["repo_name"] == f"{NAME}-1a2b3c4d"


def test_the_implementation_carries_the_renderers_ref(env):
    env.renderer.ref = "v2.1.0"
    _create(env)
    (_, impl), _ = env.products.set_implementation.await_args
    assert dataclasses.asdict(impl)["scaffold_ref"] == "v2.1.0"


# --- The repository carries its domain (OIDC subject and platform.yaml) ------


def test_create_refuses_pending_identity_409(env):
    env.domains.get_by_id.return_value = _domain(ready=False)
    resp = _create(env)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Waiting for the domain's Databricks identity"
    env.renderer.render.assert_not_awaited()
    env.github.create_product_repo.assert_not_awaited()
    env.github.commit_files.assert_not_awaited()


def test_create_sets_property_then_opts_in_then_commits(env):
    order = []
    env.products.update_repo_url.side_effect = lambda *a: order.append("url")
    env.github.set_custom_property.side_effect = lambda *a: order.append("property")
    env.github.opt_in_oidc_template.side_effect = lambda *a: order.append("opt-in")
    env.github.commit_files.side_effect = lambda *a, **k: order.append("commit")
    assert _create(env).status_code == 201
    assert order == ["url", "property", "opt-in", "commit"]
    env.github.set_custom_property.assert_awaited_once_with(
        f"acme/{NAME}", "dmplt_domain", str(DOMAIN_ID)
    )
    env.github.opt_in_oidc_template.assert_awaited_once_with(f"acme/{NAME}")


def test_apply_to_a_bare_repository_also_carries_the_domain(env):
    env.get.execute.return_value = _product(repo_url=URL)
    env.github.tree_paths.return_value = BARE
    assert _create(env).status_code == 201
    env.github.set_custom_property.assert_awaited_once_with(
        f"acme/{NAME}", "dmplt_domain", str(DOMAIN_ID)
    )
    env.github.opt_in_oidc_template.assert_awaited_once_with(f"acme/{NAME}")


def test_property_permission_missing_502_keeps_repo_url(env):
    env.github.set_custom_property.side_effect = MissingRepositoryPermission(
        "The GitHub App needs the Custom properties permission (write)"
    )
    resp = _create(env)
    assert resp.status_code == 502
    assert "Custom properties" in resp.json()["detail"]
    env.products.update_repo_url.assert_awaited_once_with(PRODUCT_ID, URL)
    env.github.commit_files.assert_not_awaited()
    env.products.set_implementation.assert_not_awaited()


def test_property_undefined_502_shows_the_remedy_not_github_json(env):
    message = (
        "The GitHub organization acme has no custom property dmplt_domain: "
        "a platform admin must apply the Terraform stack github_org, then try again"
    )
    env.github.set_custom_property.side_effect = CustomPropertyUndefined(message)
    resp = _create(env)
    assert resp.status_code == 502
    assert resp.json()["detail"] == message
    env.products.update_repo_url.assert_awaited_once_with(PRODUCT_ID, URL)
    env.github.commit_files.assert_not_awaited()


def test_platform_yaml_has_client_id(env):
    assert _create(env).status_code == 201
    files = env.github.commit_files.await_args.args[1]
    platform = yaml.safe_load(files[".dmplt/platform.yaml"])
    assert platform["domain_id"] == str(DOMAIN_ID)
    assert platform["databricks"] == {"dev": {"client_id": CLIENT_ID}}


def test_new_implementation_identity_is_domain(env):
    assert _create(env).status_code == 201
    implementation = env.products.set_implementation.await_args.args[1]
    assert implementation.identity == "domain"


def test_preview_reports_identity_ready(env):
    resp = env.client.get(f"/api/v1/data-products/{PRODUCT_ID}/repository/preview")
    assert resp.json()["identity_ready"] is True
    env.domains.get_by_id.assert_awaited_once_with(DOMAIN_ID)
    env.domains.get_by_id.return_value = _domain(ready=False)
    resp = env.client.get(f"/api/v1/data-products/{PRODUCT_ID}/repository/preview")
    assert resp.json()["identity_ready"] is False


# --- Move a repository from the organization's principal to its domain's ------

SCHEMA = "dev.marketing_orders_product"


class FakeDatabricks:
    """Records Unity Catalog calls in the shared order list."""

    def __init__(self, order, tables=("orders", "history")):
        self.order = order
        self.calls = []
        self.tables = tables
        self.fail_on = None
        self.missing = set()

    async def patch(self, path, body):
        self.calls.append(("PATCH", path, body))
        self.order.append(f"patch {path.rsplit('/', 1)[1]}")
        if self.fail_on and self.fail_on in path:
            raise DatabricksError(403, "PERMISSION_DENIED: User does not have MANAGE")
        if any(path.endswith(m) for m in self.missing):
            raise DatabricksNotFound(404, "SCHEMA_DOES_NOT_EXIST: no schema")
        return {"owner": body["owner"]}

    async def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        return {"tables": [{"full_name": f"{SCHEMA}.{t}"} for t in self.tables]}


def _organization_product(**kw):
    impl = Implementation("python", "pyspark", "pipeline", "v2.0.0")
    return _product(repo_url=URL, implementation=impl, **kw)


@pytest.fixture
def move(env):
    order = []
    databricks = FakeDatabricks(order)
    app.dependency_overrides[get_databricks_client] = lambda: databricks
    env.get.execute.return_value = _organization_product()
    env.products.list.return_value = [_organization_product()]
    env.contracts.published_versions.return_value = {}
    env.github.set_custom_property.side_effect = lambda *a: order.append("property")
    env.github.opt_in_oidc_template.side_effect = lambda *a: order.append("opt-in")
    env.github.commit_files.side_effect = lambda *a, **k: order.append("refresh")
    env.products.set_implementation.side_effect = lambda *a: order.append("record")
    env.order, env.databricks = order, databricks
    return env


def _move(env):
    return env.client.post(
        f"/api/v1/data-products/{PRODUCT_ID}/repository/domain-identity"
    )


def test_move_sets_property_opts_in_transfers_and_refreshes(move):
    resp = _move(move)
    assert resp.status_code == 200, resp.text
    assert move.order == [
        "property",
        "opt-in",
        f"patch {SCHEMA}",
        f"patch {SCHEMA}.orders",
        f"patch {SCHEMA}.history",
        "refresh",
        "record",
    ]
    owner = {"owner": CLIENT_ID}
    assert move.databricks.calls == [
        ("PATCH", f"/api/2.1/unity-catalog/schemas/{SCHEMA}", owner),
        (
            "GET",
            "/api/2.1/unity-catalog/tables",
            {"catalog_name": "dev", "schema_name": "marketing_orders_product"},
        ),
        ("PATCH", f"/api/2.1/unity-catalog/tables/{SCHEMA}.orders", owner),
        ("PATCH", f"/api/2.1/unity-catalog/tables/{SCHEMA}.history", owner),
    ]
    move.github.set_custom_property.assert_awaited_once_with(
        f"acme/{NAME}", "dmplt_domain", str(DOMAIN_ID)
    )
    files = move.github.commit_files.await_args.args[1]
    assert yaml.safe_load(files[".dmplt/platform.yaml"])["databricks"] == {
        "dev": {"client_id": CLIENT_ID}
    }
    assert move.github.commit_files.await_args.kwargs == {"replace": False}
    recorded = move.products.set_implementation.await_args.args[1]
    assert recorded.identity == "domain"


def test_move_takes_no_schema_the_port_may_not_open(move):
    """The contract is a draft that names another domain's schema: moving would
    make this domain its owner."""
    move.contracts.get_version_yamls.return_value = {
        (CONTRACT_ID, "1.0.0"): yaml.safe_dump(
            {
                "servers": [
                    {
                        "server": "d",
                        "type": "databricks",
                        "environment": "dev",
                        "catalog": "dev",
                        "schema": "folha_salarios",
                    }
                ]
            }
        )
    }
    resp = _move(move)
    assert (resp.status_code, resp.json()["detail"]) == (
        409,
        "The port's contract version is not approved, so it gives no access:"
        " dev.folha_salarios",
    )
    assert (move.order, move.databricks.calls) == ([], [])


def test_move_skips_missing_schema(move):
    move.databricks.missing = {SCHEMA}
    resp = _move(move)
    assert resp.status_code == 200
    assert [c[0] for c in move.databricks.calls] == ["PATCH"]
    assert move.order[-2:] == ["refresh", "record"]


def test_move_requires_admin(move):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid.uuid4(),
        name="Owner",
        email=Email("owner@example.com"),
        role=UserRole.DATA_OWNER,
    )
    assert _move(move).status_code == 403
    assert move.order == []


def test_move_twice_409(move):
    impl = Implementation("python", "pyspark", "pipeline", "v2.0.0", "domain")
    move.get.execute.return_value = _product(repo_url=URL, implementation=impl)
    resp = _move(move)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "This repository already deploys as its domain"
    assert move.order == []


def test_move_without_implementation_409(move):
    move.get.execute.return_value = _product(repo_url=URL)
    assert _move(move).status_code == 409
    assert move.order == []


def test_move_waits_for_the_domain_identity_409(move):
    move.domains.get_by_id.return_value = _domain(ready=False)
    resp = _move(move)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Waiting for the domain's Databricks identity"
    assert move.order == []


def test_move_databricks_failure_502_names_step(move):
    move.databricks.fail_on = "tables/"
    resp = _move(move)
    assert resp.status_code == 502
    detail = resp.json()["detail"]
    assert detail.startswith(f"Could not transfer ownership of {SCHEMA}.orders:")
    assert "User does not have MANAGE" in detail
    assert detail.endswith(
        "Already done: set the repository's domain, opted in to the domain's OIDC"
        f" subject, transferred {SCHEMA}."
    )
    move.products.set_implementation.assert_not_awaited()


def test_move_without_databricks_503(move):
    app.dependency_overrides[get_databricks_client] = lambda: None
    assert _move(move).status_code == 503
    assert move.order == []
