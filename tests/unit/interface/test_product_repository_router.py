"""The product repository routes: preview and create (or apply) a scaffold."""

import dataclasses
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from backend.domain.entities.data_product import DataProduct, Implementation, OutputPort
from backend.domain.entities.user import User
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.github_client import (
    MissingWorkflowsPermission,
    RepoNameUnavailable,
    RepositoryArchived,
)
from backend.infra.postgres import get_db_connection
from backend.infra.scaffold_renderer import ScaffoldError
from backend.interface.dependencies import (
    get_data_contract_repository,
    get_data_product_repository,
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
        "domain_id": uuid.uuid4(),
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
    for dependency, mock in (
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
    )
    app.dependency_overrides.clear()


def _create(env, body=None):
    return env.client.post(
        f"/api/v1/data-products/{PRODUCT_ID}/repository", json=body or PYTHON
    )


def test_create_makes_the_repo_saves_the_url_commits_then_records(env):
    order = []
    env.products.update_repo_url.side_effect = lambda *a: order.append("url")
    env.github.commit_files.side_effect = lambda *a, **k: order.append("commit")
    env.products.set_implementation.side_effect = lambda *a: order.append("impl")
    impl = Implementation("python", "pyspark", "pipeline", "v2.0.0")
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
