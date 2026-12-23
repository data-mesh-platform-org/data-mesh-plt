import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.domain.entities.data_product import (
    EDITABLE_FIELDS,
    ContractRef,
    ContractSummary,
    DataProduct,
    DataProductRuleError,
    InputPort,
    ManagementPort,
    OutputPort,
    PortUsage,
    ProductRef,
)
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_create_data_product_use_case,
    get_data_contract_repository,
    get_data_product_repository,
    get_delete_data_product_use_case,
    get_domain_repository,
    get_get_data_product_use_case,
    get_github_client,
    get_list_contract_ports_use_case,
    get_list_data_products_use_case,
    get_update_data_product_use_case,
)
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.data_product.save import (
    SavedProduct,
    UpdateDataProductUseCase,
)

NOW = datetime.now(tz=timezone.utc)
PRODUCT_ID = uuid.uuid4()
DOMAIN_ID = uuid.uuid4()
CONTRACT_ID = uuid.uuid4()
PORT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


def _product(**kw) -> DataProduct:
    fields = {
        "id": PRODUCT_ID,
        "name": "Orders Product",
        "description": {"purpose": "desc", "usage": "", "limitations": ""},
        "domain_id": DOMAIN_ID,
        "domain": "Marketing",
        "status": "active",
        "output_ports": [
            OutputPort(
                "orders",
                CONTRACT_ID,
                "1.0.0",
                type="tables",
                id=PORT_ID,
                contract=ContractSummary("Orders", "active", "1.1.0", "Marketing"),
                consumed_by=(ProductRef(uuid.uuid4(), "Billing", "draft"),),
            )
        ],
        "created_at": NOW,
        "updated_at": NOW,
    }
    return DataProduct(**{**fields, **kw})


def _admin() -> User:
    return User(
        id=USER_ID,
        name="Admin",
        email=Email("admin@example.com"),
        role=UserRole.PLATFORM_ADMIN,
    )


BODY = {
    "name": "Orders Product",
    "description": {"purpose": "desc", "usage": "Daily"},
    "domain_id": str(DOMAIN_ID),
    "status": "active",
    "output_ports": [
        {
            "name": "orders",
            "type": "tables",
            "contract_id": str(CONTRACT_ID),
            "input_contracts": [{"contract_id": str(CONTRACT_ID), "version": "2.0.0"}],
        }
    ],
    "input_ports": [
        {"name": "cad", "contract_id": str(CONTRACT_ID), "version": "2.0.0"},
        {
            "name": "core",
            "authoritative_definitions": [
                {"type": "implementation", "url": "https://wiki/core"}
            ],
        },
    ],
}


@pytest.fixture
def admin_client():
    app.dependency_overrides[get_current_user] = lambda: _admin()
    app.dependency_overrides[get_db_connection] = lambda: AsyncMock()
    app.dependency_overrides[get_github_client] = lambda: None
    # An update reads the product first, to revoke the access of the ports it
    # loses; tests that care override it.
    previous = AsyncMock()
    previous.execute.return_value = None
    app.dependency_overrides[get_get_data_product_use_case] = lambda: previous
    yield TestClient(app)
    app.dependency_overrides.clear()


def _use(dependency, **returns) -> AsyncMock:
    mock = AsyncMock()
    for name, value in returns.items():
        setattr(mock, name, value)
    app.dependency_overrides[dependency] = lambda: mock
    return mock


def _github(full_name="acme/dp-marketing-orders-product") -> AsyncMock:
    github = AsyncMock()
    github.create_product_repo.return_value = {
        "html_url": f"https://github.com/{full_name}",
        "full_name": full_name,
    }
    app.dependency_overrides[get_github_client] = lambda: github
    return github


def test_create_maps_the_body_to_ports(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.return_value = SavedProduct(_product(), [])
    assert admin_client.post("/api/v1/data-products", json=BODY).status_code == 201
    kwargs = uc.execute.await_args.kwargs
    assert (kwargs["name"], kwargs["domain_id"], kwargs["status"]) == (
        "Orders Product",
        DOMAIN_ID,
        "active",
    )
    assert kwargs["output_ports"] == [
        OutputPort(
            "orders",
            CONTRACT_ID,
            None,
            type="tables",
            input_contracts=(ContractRef(CONTRACT_ID, "2.0.0"),),
        )
    ]
    assert kwargs["input_ports"] == [
        InputPort("cad", CONTRACT_ID, "2.0.0"),
        InputPort(
            "core",
            authoritative_definitions=(
                {"type": "implementation", "url": "https://wiki/core"},
            ),
        ),
    ]


def test_create_returns_ports_lineage_and_warnings(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.return_value = SavedProduct(
        _product(), ["Contract Orders is deprecated"]
    )
    resp = admin_client.post("/api/v1/data-products", json=BODY)
    body = resp.json()
    assert body["warnings"] == ["Contract Orders is deprecated"]
    assert (body["domain"], body["status"], body["deprecated"]) == (
        "Marketing",
        "active",
        False,
    )
    [port] = body["output_ports"]
    assert port["id"] == str(PORT_ID)
    assert port["contract"] == {
        "title": "Orders",
        "status": "active",
        "version": "1.1.0",
        "domain": "Marketing",
    }
    assert [p["name"] for p in port["consumed_by"]] == ["Billing"]
    assert body["input_ports"] == []
    assert "data_contracts_id" not in body


def test_create_rule_error_is_422_with_one_msg_per_rule(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.side_effect = DataProductRuleError(["first", "second"])
    resp = admin_client.post("/api/v1/data-products", json=BODY)
    assert resp.status_code == 422
    assert resp.json()["detail"] == [{"msg": "first"}, {"msg": "second"}]


def test_create_without_outputs_reaches_the_aggregate(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.side_effect = DataProductRuleError(
        ["A data product needs at least one output"]
    )
    body = {k: v for k, v in BODY.items() if k != "output_ports"}
    resp = admin_client.post("/api/v1/data-products", json=body)
    assert resp.status_code == 422
    assert uc.execute.await_args.kwargs["output_ports"] == []


def test_new_products_default_to_draft(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.return_value = SavedProduct(_product(status="draft"), [])
    body = {k: v for k, v in BODY.items() if k != "status"}
    admin_client.post("/api/v1/data-products", json=body)
    assert uc.execute.await_args.kwargs["status"] == "draft"


def test_a_port_needs_a_name(admin_client):
    _use(get_create_data_product_use_case)
    body = {**BODY, "output_ports": [{"name": ""}]}
    assert admin_client.post("/api/v1/data-products", json=body).status_code == 422


def test_put_is_a_full_replace(admin_client):
    uc = _use(get_update_data_product_use_case)
    uc.execute.return_value = SavedProduct(_product(name="Updated"), [])
    resp = admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    assert resp.status_code == 200
    assert resp.json()["name"] == "Updated"
    args, kwargs = uc.execute.await_args
    assert args == (PRODUCT_ID,)
    assert set(kwargs) == set(EDITABLE_FIELDS)


def test_put_rule_error_is_422(admin_client):
    uc = _use(get_update_data_product_use_case)
    uc.execute.side_effect = DataProductRuleError(["nope"])
    resp = admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    assert resp.status_code == 422


def test_put_of_a_missing_product_is_404(admin_client):
    uc = _use(get_update_data_product_use_case)
    uc.execute.return_value = None
    resp = admin_client.put(f"/api/v1/data-products/{uuid.uuid4()}", json=BODY)
    assert resp.status_code == 404


def test_a_partial_put_is_refused(admin_client):
    _use(get_update_data_product_use_case)
    resp = admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json={"name": "X"})
    assert resp.status_code == 422


@pytest.mark.parametrize("status, deprecated", [("deprecated", True), ("draft", False)])
def test_deprecated_is_derived_in_the_response(admin_client, status, deprecated):
    uc = _use(get_get_data_product_use_case)
    uc.execute.return_value = _product(status=status)
    resp = admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}")
    assert resp.json()["deprecated"] is deprecated


def test_get_returns_input_lineage(admin_client):
    producer = ProductRef(uuid.uuid4(), "Cadastro PF", "active", "Clientes")
    uc = _use(get_get_data_product_use_case)
    uc.execute.return_value = _product(
        input_ports=[
            InputPort(
                "cad", CONTRACT_ID, "2.0.0", id=uuid.uuid4(), produced_by=(producer,)
            )
        ]
    )
    [port] = admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()[
        "input_ports"
    ]
    assert port["produced_by"] == [
        {
            "id": str(producer.id),
            "name": "Cadastro PF",
            "status": "active",
            "domain": "Clientes",
        }
    ]
    assert port["contract"] is None


def test_get_data_product_not_found(admin_client):
    uc = _use(get_get_data_product_use_case)
    uc.execute.return_value = None
    assert admin_client.get(f"/api/v1/data-products/{uuid.uuid4()}").status_code == 404


def test_list_data_products(admin_client):
    uc = _use(get_list_data_products_use_case)
    uc.execute.return_value = [_product(), _product(id=uuid.uuid4(), name="B")]
    resp = admin_client.get("/api/v1/data-products")
    assert [p["name"] for p in resp.json()] == ["Orders Product", "B"]
    assert all(p["warnings"] == [] for p in resp.json())


def test_list_data_products_does_not_provision(admin_client):
    uc = _use(get_list_data_products_use_case)
    uc.execute.return_value = [_product()]
    github = _github()
    admin_client.get("/api/v1/data-products")
    github.create_product_repo.assert_not_awaited()


def test_delete_data_product(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product()
    _use(get_delete_data_product_use_case).execute.return_value = True
    assert admin_client.delete(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 204


def test_delete_data_product_not_found(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = None
    _use(get_delete_data_product_use_case)
    assert (
        admin_client.delete(f"/api/v1/data-products/{uuid.uuid4()}").status_code == 404
    )


def test_contract_ports_lists_usage(admin_client):
    product_id = uuid.uuid4()
    uc = _use(get_list_contract_ports_use_case)
    uc.execute.return_value = [
        PortUsage(
            product_id, "Risk", "Risco", "active", "output", "exp", CONTRACT_ID, "1.0.0"
        )
    ]
    resp = admin_client.get(f"/api/v1/data-contracts/{CONTRACT_ID}/ports")
    assert resp.status_code == 200
    assert resp.json() == [
        {
            "product_id": str(product_id),
            "product_name": "Risk",
            "domain": "Risco",
            "status": "active",
            "role": "output",
            "port_name": "exp",
            "version": "1.0.0",
        }
    ]
    uc.execute.assert_awaited_once_with(CONTRACT_ID)


def test_contract_ports_404_for_unknown_contract(admin_client):
    _use(get_list_contract_ports_use_case).execute.return_value = None
    resp = admin_client.get(f"/api/v1/data-contracts/{uuid.uuid4()}/ports")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Data contract not found"


# ── Repositories: created only from the product page; refreshed on update ───


def test_create_never_creates_a_repository(admin_client):
    _use(get_create_data_product_use_case).execute.return_value = SavedProduct(
        _product(), []
    )
    github = _github()
    resp = admin_client.post("/api/v1/data-products", json=BODY)
    assert resp.status_code == 201
    assert resp.json()["repo_url"] is None
    github.create_product_repo.assert_not_awaited()


def test_get_never_creates_a_repository(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product()
    github = _github()
    assert admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 200
    github.create_product_repo.assert_not_awaited()


def test_update_never_creates_a_repository(admin_client):
    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        _product(), []
    )
    _use(get_data_contract_repository)
    github = _github()
    admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    github.create_product_repo.assert_not_awaited()
    github.commit_files.assert_not_awaited()


def _scaffolded(**kw):
    from backend.domain.entities.data_product import Implementation

    return _product(
        repo_url="https://github.com/acme/dp-marketing-orders-product",
        implementation=Implementation("python", "pyspark", "pipeline", "v2.0.0"),
        **kw,
    )


def test_update_refreshes_the_platform_files_of_a_scaffolded_product(admin_client):
    from types import SimpleNamespace

    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        _scaffolded(), []
    )
    contracts = _use(get_data_contract_repository)
    contracts.list_by_ids.return_value = [SimpleNamespace(id=CONTRACT_ID, tier=1)]
    github = _github()
    resp = admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    assert resp.status_code == 200
    full_name, files, message = github.commit_files.await_args.args
    assert full_name == "acme/dp-marketing-orders-product"
    assert set(files) == {"odps.yaml", ".dmplt/platform.yaml"}
    assert b"tier: 1" in files[".dmplt/platform.yaml"]
    assert message == f"chore: refresh platform files from product {PRODUCT_ID}"
    assert github.commit_files.await_args.kwargs == {"replace": False}


def test_update_refresh_names_the_domain_principal(admin_client):
    from types import SimpleNamespace

    from backend.domain.entities.data_product import Implementation
    from backend.domain.entities.domain import Domain

    product = _product(
        repo_url="https://github.com/acme/dp-marketing-orders-product",
        implementation=Implementation(
            "python", "pyspark", "pipeline", "v2.0.0", "domain"
        ),
    )
    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        product, []
    )
    contracts = _use(get_data_contract_repository)
    contracts.list_by_ids.return_value = [SimpleNamespace(id=CONTRACT_ID, tier=1)]
    domains = _use(get_domain_repository)
    domains.get_by_id.return_value = Domain(
        id=product.domain_id,
        name="Marketing",
        databricks_identity={"dev": {"client_id": "app-of-marketing"}},
    )
    github = _github()
    assert (
        admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY).status_code
        == 200
    )
    files = github.commit_files.await_args.args[1]
    assert b"client_id: app-of-marketing" in files[".dmplt/platform.yaml"]


def test_update_refresh_of_an_organization_product_reads_no_domain(admin_client):
    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        _scaffolded(), []
    )
    _use(get_data_contract_repository).list_by_ids.return_value = []
    domains = _use(get_domain_repository)
    github = _github()
    assert (
        admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY).status_code
        == 200
    )
    domains.get_by_id.assert_not_awaited()
    assert (
        b"client_id"
        not in github.commit_files.await_args.args[1][".dmplt/platform.yaml"]
    )


def test_update_survives_a_refresh_failure(admin_client):
    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        _scaffolded(), []
    )
    _use(get_data_contract_repository).list_by_ids.return_value = []
    _github().commit_files.side_effect = RuntimeError("protected branch")
    resp = admin_client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    assert resp.status_code == 200


def test_delete_archives_the_repo(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product(
        repo_url="https://github.com/acme/dp-marketing-orders-product"
    )
    _use(get_delete_data_product_use_case).execute.return_value = True
    github = _github()
    assert admin_client.delete(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 204
    github.archive_repo.assert_awaited_once_with("acme/dp-marketing-orders-product")


def test_delete_without_repo_does_not_archive(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product()
    _use(get_delete_data_product_use_case).execute.return_value = True
    github = _github()
    admin_client.delete(f"/api/v1/data-products/{PRODUCT_ID}")
    github.archive_repo.assert_not_awaited()


# ── Every other ODPS field ───────────────────────────────────────────────────

SECTIONS_BODY = {
    "version": "${VERSION:-1.0.0}",
    "type": "consumerAligned",
    "tenant": "acme",
    "tags": ["risk"],
    "synonyms": [{"synonym": "credit exposure", "status": "approved"}],
    "context": {
        "instructions": "Credit risk only",
        "constraints": [{"constraint": "No PII joins"}],
        "verified_statements": [{"question": "Total exposure?"}],
    },
    "team": {
        "name": "Risk",
        "members": [{"username": "ana", "role": "owner", "date_in": "2026-01-01"}],
    },
    "support": [{"channel": "#risk", "url": "${SUPPORT_URL}", "tool": "slack"}],
    "custom_properties": [{"property": "cost_center", "value": 42}],
    "authoritative_definitions": [
        {"type": "businessDefinition", "url": "https://wiki"}
    ],
    "management_ports": [
        {"name": "metrics", "content": "observability", "url": "https://m"}
    ],
}
STORED_SECTIONS = {
    "version": "${VERSION:-1.0.0}",
    "type": "consumerAligned",
    "tenant": "acme",
    "tags": ["risk"],
    "synonyms": [{"synonym": "credit exposure", "status": "approved"}],
    "context": {
        "instructions": "Credit risk only",
        "constraints": [{"constraint": "No PII joins"}],
        "verified_statements": [{"question": "Total exposure?"}],
    },
    "team": {
        "name": "Risk",
        "members": [{"username": "ana", "role": "owner", "date_in": "2026-01-01"}],
    },
    "support": [{"channel": "#risk", "url": "${SUPPORT_URL}", "tool": "slack"}],
    "custom_properties": [{"property": "cost_center", "value": 42}],
    "authoritative_definitions": [
        {"type": "businessDefinition", "url": "https://wiki"}
    ],
}


def test_create_passes_every_section_compacted_to_the_use_case(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.return_value = SavedProduct(_product(), [])
    resp = admin_client.post("/api/v1/data-products", json={**BODY, **SECTIONS_BODY})
    assert resp.status_code == 201, resp.text
    kwargs = uc.execute.await_args.kwargs
    assert {k: kwargs[k] for k in STORED_SECTIONS} == STORED_SECTIONS
    assert kwargs["description"] == {
        "purpose": "desc",
        "usage": "Daily",
        "limitations": "",
    }
    assert kwargs["management_ports"] == [
        ManagementPort("metrics", "observability", url="https://m")
    ]


def test_port_extras_reach_the_use_case(admin_client):
    uc = _use(get_create_data_product_use_case)
    uc.execute.return_value = SavedProduct(_product(), [])
    body = {
        **BODY,
        "output_ports": [
            {
                "name": "o",
                "tags": ["gold"],
                "synonyms": [{"synonym": "exp"}],
                "context": {"instructions": "daily"},
                "sbom": [{"type": "external", "url": "https://sbom"}],
                "custom_properties": [{"property": "sla", "value": "daily"}],
            }
        ],
        "input_ports": [{"name": "i", "tags": ["raw"]}],
    }
    admin_client.post("/api/v1/data-products", json=body)
    kwargs = uc.execute.await_args.kwargs
    assert kwargs["output_ports"] == [
        OutputPort(
            "o",
            tags=("gold",),
            synonyms=({"synonym": "exp"},),
            context={"instructions": "daily"},
            sbom=({"type": "external", "url": "https://sbom"},),
            custom_properties=({"property": "sla", "value": "daily"},),
        )
    ]
    assert kwargs["input_ports"] == [InputPort("i", tags=("raw",))]


def test_an_input_port_with_synonyms_is_422(admin_client):
    _use(get_create_data_product_use_case)
    body = {**BODY, "input_ports": [{"name": "i", "synonyms": [{"synonym": "s"}]}]}
    assert admin_client.post("/api/v1/data-products", json=body).status_code == 422


def test_response_echoes_sections_and_management_ports(admin_client):
    uc = _use(get_get_data_product_use_case)
    metrics = ManagementPort("metrics", "observability", type="topic", id=uuid.uuid4())
    uc.execute.return_value = _product(
        description={"purpose": "p", "usage": "u", "limitations": "l"},
        management_ports=[metrics],
        **STORED_SECTIONS,
    )
    body = admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()
    assert body["description"]["usage"] == "u"
    assert (body["version"], body["tenant"], body["tags"]) == (
        "${VERSION:-1.0.0}",
        "acme",
        ["risk"],
    )
    assert body["team"]["members"][0]["date_in"] == "2026-01-01"
    assert body["support"][0]["url"] == "${SUPPORT_URL}"
    assert body["context"]["constraints"] == [
        {
            "constraint": "No PII joins",
            "id": None,
            "tags": [],
            "custom_properties": [],
            "authoritative_definitions": [],
        }
    ]
    assert body["management_ports"][0]["id"] == str(metrics.id)
    assert body["management_ports"][0]["type"] == "topic"


# ── ODPS export ──────────────────────────────────────────────────────────────


def test_odps_export_is_yaml_of_to_odps(admin_client):
    import yaml

    from backend.use_cases.data_product.odps import to_odps
    from tests.fixtures.odps.sample_product import full_product

    product = full_product()
    _use(get_get_data_product_use_case).execute.return_value = product
    resp = admin_client.get(f"/api/v1/data-products/{product.id}/odps")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert yaml.safe_load(resp.text) == to_odps(product)


def test_odps_export_404_for_unknown_product(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = None
    resp = admin_client.get(f"/api/v1/data-products/{uuid.uuid4()}/odps")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Data product not found"


def test_yaml_keeps_accents(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product(
        name="Exposição de Crédito"
    )
    text = admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}/odps").text
    assert "name: Exposição de Crédito" in text


def test_odps_export_does_not_provision_a_repository(admin_client):
    _use(get_get_data_product_use_case).execute.return_value = _product()
    github = _github()
    admin_client.get(f"/api/v1/data-products/{PRODUCT_ID}/odps")
    github.create_product_repo.assert_not_awaited()


# ── Access per port: one summary for the whole list ─────────────────────────


def _access_client(
    member_of=(), summary=None, domain_access=None, usage=(), drafts=(), servers=None
):
    """`drafts`: the contract versions no one approved. `servers`: the server types
    of each contract version, by version."""
    from backend.interface.dependencies import get_access_request_repository

    user = User(
        id=USER_ID,
        name="Ana",
        email=Email("ana@example.com"),
    )
    db = AsyncMock()
    db.fetch.side_effect = lambda *args: [
        {"domain_id": d, "role": "member"} for d in member_of
    ]
    requests = AsyncMock()
    requests.access_summary.return_value = summary or {}
    requests.domain_access.return_value = domain_access or {}
    products = AsyncMock()
    products.list_port_usage.return_value = list(usage)
    contracts = _use(get_data_contract_repository)
    contracts.published_versions.side_effect = lambda refs: {
        r: DOMAIN_ID for r in refs if r[1] not in drafts
    }
    contracts.get_version_yamls.side_effect = lambda refs: {
        ref: yaml.safe_dump({"servers": [{"type": t} for t in servers[ref[1]]]})
        for ref in refs
        if servers and ref[1] in servers
    }
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db_connection] = lambda: db
    app.dependency_overrides[get_github_client] = lambda: None
    app.dependency_overrides[get_access_request_repository] = lambda: requests
    app.dependency_overrides[get_data_product_repository] = lambda: products
    return TestClient(app), requests


@pytest.fixture
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _with_ports(product_id, domain_id, outputs, inputs=(), domain="Marketing"):
    return _product(
        id=product_id,
        domain_id=domain_id,
        domain=domain,
        output_ports=outputs,
        input_ports=list(inputs),
    )


def test_each_output_port_carries_the_callers_access(clear_overrides):
    other, mine = uuid.uuid4(), uuid.uuid4()
    products = [
        _with_ports(
            PRODUCT_ID,
            DOMAIN_ID,
            [
                OutputPort("approved", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
                OutputPort("pending", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
                OutputPort("none", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
                OutputPort("bare", id=uuid.uuid4()),
            ],
        ),
        _with_ports(
            other,
            mine,
            [OutputPort("own", CONTRACT_ID, "1.0.0", id=uuid.uuid4())],
            domain="Risco",
        ),
    ]
    client, requests = _access_client(
        member_of=[mine],
        summary={
            (PRODUCT_ID, "approved"): "approved",
            (PRODUCT_ID, "pending"): "pending",
        },
    )
    _use(get_list_data_products_use_case).execute.return_value = products
    body = client.get("/api/v1/data-products").json()
    access = {p["name"]: p["access"] for b in body for p in b["output_ports"]}
    assert access == {
        "approved": "approved",
        "pending": "pending",
        "none": "none",
        "bare": "not_requestable",
        "own": "own_domain",
    }
    requests.access_summary.assert_awaited_once()
    user_id, domain_ids, product_ids = requests.access_summary.await_args.args
    assert (user_id, set(domain_ids), set(product_ids)) == (
        USER_ID,
        {mine},
        {PRODUCT_ID, other},
    )


def test_a_port_whose_contract_is_not_approved_offers_no_request(clear_overrides):
    outputs = [
        OutputPort(name, CONTRACT_ID, "2.0.0", id=uuid.uuid4())
        for name in ("new", "approved", "pending")
    ]
    inputs = [
        InputPort("cad", CONTRACT_ID, "2.0.0", id=uuid.uuid4()),
        InputPort("read", CONTRACT_ID, "3.0.0", id=uuid.uuid4()),
    ]
    mine, producer = uuid.uuid4(), uuid.uuid4()
    products = [
        _with_ports(PRODUCT_ID, DOMAIN_ID, outputs, inputs),
        _with_ports(
            uuid.uuid4(), mine, [OutputPort("own", CONTRACT_ID, "2.0.0", id=uuid.uuid4())]
        ),
    ]
    client, _ = _access_client(
        member_of=[mine],
        summary={
            (PRODUCT_ID, "approved"): "approved",
            (PRODUCT_ID, "pending"): "pending",
        },
        domain_access={(DOMAIN_ID, producer, "v3"): "approved"},
        usage=[
            PortUsage(producer, "Exposicao", "Risco", "active", "output", port,
                      CONTRACT_ID, version)
            for port, version in (("v2", "2.0.0"), ("v3", "3.0.0"))
        ],
        drafts=("2.0.0", "3.0.0"),
    )
    _use(get_list_data_products_use_case).execute.return_value = products
    body = client.get("/api/v1/data-products").json()
    access = {p["name"]: p["access"] for b in body for p in b["output_ports"]}
    assert access == {
        "new": "not_requestable",
        "approved": "approved",
        "pending": "pending",
        "own": "own_domain",
    }
    [cad, read] = body[0]["input_ports"]
    assert (cad["access"], cad["access_target"]) == ("not_requestable", None)
    assert read["access"] == "approved"


def test_which_versions_are_approved_is_one_query_for_the_whole_list(clear_overrides):
    client, _ = _access_client()
    contracts = app.dependency_overrides[get_data_contract_repository]()
    _use(get_list_data_products_use_case).execute.return_value = [
        _with_ports(
            uuid.uuid4(),
            DOMAIN_ID,
            [OutputPort("o", CONTRACT_ID, f"{i}.0.0", id=uuid.uuid4())],
            [InputPort("i", CONTRACT_ID, f"{i}.1.0", id=uuid.uuid4())],
        )
        for i in range(5)
    ]
    assert client.get("/api/v1/data-products").status_code == 200
    contracts.published_versions.assert_awaited_once()


def test_the_detail_costs_one_summary_too(clear_overrides):
    client, requests = _access_client(summary={(PRODUCT_ID, "orders"): "approved"})
    _use(get_get_data_product_use_case).execute.return_value = _product()
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()
    assert body["output_ports"][0]["access"] == "approved"
    requests.access_summary.assert_awaited_once()


def test_an_input_port_carries_its_domains_access_to_the_producer(clear_overrides):
    producer = uuid.uuid4()
    usage = [
        PortUsage(producer, "Exposicao", "Risco", "active", "output", "exposicao",
                  CONTRACT_ID, "2.0.0"),
        PortUsage(PRODUCT_ID, "Orders Product", "Marketing", "active", "input", "cad",
                  CONTRACT_ID, "2.0.0"),
    ]
    product = _product(
        input_ports=[
            InputPort("cad", CONTRACT_ID, "2.0.0", id=uuid.uuid4()),
            InputPort("old", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
            InputPort("core", id=uuid.uuid4()),
        ]
    )
    client, requests = _access_client(
        usage=usage, domain_access={(DOMAIN_ID, producer, "exposicao"): "pending"}
    )
    _use(get_get_data_product_use_case).execute.return_value = product
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()
    inputs = {p["name"]: p for p in body["input_ports"]}
    assert inputs["cad"]["access"] == "pending"
    assert inputs["cad"]["access_target"] == {
        "product_id": str(producer),
        "port_name": "exposicao",
    }
    assert (inputs["old"]["access"], inputs["old"]["access_target"]) == ("none", None)
    assert inputs["core"]["access"] == "not_requestable"
    domain_ids, product_ids = requests.domain_access.await_args.args
    assert (list(domain_ids), list(product_ids)) == ([DOMAIN_ID], [producer])


def test_an_input_port_read_from_its_own_domain(clear_overrides):
    producer = uuid.uuid4()
    usage = [
        PortUsage(producer, "Other", "Marketing", "active", "output", "o",
                  CONTRACT_ID, "2.0.0"),
    ]
    product = _product(input_ports=[InputPort("cad", CONTRACT_ID, "2.0.0", id=uuid.uuid4())])
    client, _ = _access_client(usage=usage)
    _use(get_get_data_product_use_case).execute.return_value = product
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()
    assert body["input_ports"][0]["access"] == "own_domain"


def _detail(client, **kw):
    _use(get_get_data_product_use_case).execute.return_value = _product(**kw)
    body = client.get(f"/api/v1/data-products/{PRODUCT_ID}").json()
    return {
        p["name"]: (p["platforms"], p["access"])
        for p in body["output_ports"] + body["input_ports"]
    }


def test_an_output_port_says_which_platforms_its_contract_declares(clear_overrides):
    """At the port's pinned version. The platform grants in Databricks only, so a
    port elsewhere cannot be requested, not even by who produces it."""
    outputs = [
        OutputPort("analytic", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
        OutputPort("online", CONTRACT_ID, "2.0.0", id=uuid.uuid4()),
        OutputPort("both", CONTRACT_ID, "3.0.0", id=uuid.uuid4()),
        OutputPort("silent", CONTRACT_ID, "4.0.0", id=uuid.uuid4()),
        OutputPort("bare", id=uuid.uuid4()),
    ]
    servers = {
        "1.0.0": ["databricks"],
        "2.0.0": ["postgres"],
        "3.0.0": ["postgres", "databricks"],
        "4.0.0": [],
    }
    client, _ = _access_client(servers=servers)
    assert _detail(client, output_ports=outputs) == {
        "analytic": (["databricks"], "none"),
        "online": (["postgres"], "not_requestable"),
        "both": (["postgres", "databricks"], "none"),
        # The convention places its tables in Databricks.
        "silent": (["databricks"], "none"),
        "bare": ([], "not_requestable"),
    }
    client, _ = _access_client(member_of=[DOMAIN_ID], servers=servers)
    found = _detail(client, output_ports=outputs)
    assert (found["analytic"][1], found["online"][1]) == (
        "own_domain",
        "not_requestable",
    )


def test_an_input_port_says_which_platforms_its_contract_declares(clear_overrides):
    producer = ProductRef(uuid.uuid4(), "Exposicao", "active", "Risco")
    usage = [
        PortUsage(producer.id, "Exposicao", "Risco", "active", "output", "exposicao",
                  CONTRACT_ID, version)
        for version in ("1.0.0", "2.0.0")
    ]
    inputs = [
        InputPort("online", CONTRACT_ID, "1.0.0", id=uuid.uuid4(), produced_by=(producer,)),
        InputPort("silent", CONTRACT_ID, "2.0.0", id=uuid.uuid4(), produced_by=(producer,)),
        InputPort("orphan", CONTRACT_ID, "3.0.0", id=uuid.uuid4()),
        InputPort("orphan-online", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
        InputPort("core", id=uuid.uuid4()),
    ]
    client, _ = _access_client(
        usage=usage, servers={"1.0.0": ["postgres"], "2.0.0": [], "3.0.0": []}
    )
    found = _detail(client, input_ports=inputs)
    assert {p.name: found[p.name] for p in inputs} == {
        "online": (["postgres"], "not_requestable"),
        "silent": (["databricks"], "none"),
        # No product writes it and its contract does not say where it is.
        "orphan": ([], "none"),
        "orphan-online": (["postgres"], "not_requestable"),
        "core": ([], "not_requestable"),
    }


# ── Access follows the product's ports ─────────────────────────────────────


def _update_with(spies, before, after):
    _use(get_get_data_product_use_case).execute.return_value = before
    update = _use(get_update_data_product_use_case)
    update.execute.side_effect = spies.record("save", SavedProduct(after, []))


def _ports(*ports):
    return _product(output_ports=list(ports))


def _put(client):
    return client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)


@pytest.mark.parametrize(
    "after_ports",
    [
        [OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID)],
        [
            OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID),
            OutputPort("old", None, None, id=uuid.uuid4()),
        ],
        [
            OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID),
            OutputPort("old", uuid.uuid4(), "1.0.0", id=uuid.uuid4()),
        ],
    ],
    ids=["removed", "contract-dropped", "contract-changed"],
)
def test_a_port_that_lost_its_basis_is_revoked_after_the_save(
    admin_client, after_ports
):
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    before = _ports(
        OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID),
        OutputPort("old", CONTRACT_ID, "1.0.0", id=uuid.uuid4()),
    )
    _update_with(spies, before, _ports(*after_ports))
    assert _put(admin_client).status_code == 200
    assert spies.names() == ["save", "revoke", "reconcile"]
    assert spies.calls[1][1] == {
        "product_port": (PRODUCT_ID, "old"),
        "reason": "Port removed or its contract changed",
    }
    assert spies.calls[2][1] == Scope(PRODUCT_ID)


def test_a_new_contract_version_reconciles_without_revoking(admin_client):
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    _update_with(
        spies,
        _ports(OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID)),
        _ports(OutputPort("orders", CONTRACT_ID, "2.0.0", id=PORT_ID)),
    )
    assert _put(admin_client).status_code == 200
    assert spies.names() == ["save", "reconcile"]
    assert spies.calls[1][1] == Scope(PRODUCT_ID)


def test_an_update_that_keeps_the_ports_reconciles_nothing(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    same = _ports(OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID))
    _update_with(spies, same, same)
    assert _put(admin_client).status_code == 200
    assert spies.names() == ["save"]


def test_a_failed_reconcile_does_not_block_the_update(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies(reconcile_error=RuntimeError("down")).install()
    _update_with(
        spies,
        _ports(OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID)),
        _ports(OutputPort("orders", CONTRACT_ID, "2.0.0", id=PORT_ID)),
    )
    assert _put(admin_client).status_code == 200


# ── Deleting a product ends the access to its tables first ─────────────────


def _deleting(spies, product):
    _use(get_get_data_product_use_case).execute.return_value = product
    delete = _use(get_delete_data_product_use_case)
    delete.execute.side_effect = spies.record("delete", True)


def test_deleting_a_product_revokes_and_reconciles_before_the_delete(admin_client):
    from backend.use_cases.data_access.reconcile import Scope
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    _deleting(
        spies,
        _ports(
            OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID),
            OutputPort("old", None, None, id=uuid.uuid4()),
        ),
    )
    assert admin_client.delete(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 204
    assert spies.names() == ["revoke", "revoke", "reconcile", "delete"]
    assert {c[1]["product_port"] for c in spies.calls[:2]} == {
        (PRODUCT_ID, "orders"),
        (PRODUCT_ID, "old"),
    }
    assert spies.calls[2][1] == Scope(PRODUCT_ID, gone=True)


def test_a_failed_reconcile_does_not_block_deleting_a_product(admin_client):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies(reconcile_error=RuntimeError("down")).install()
    _deleting(spies, _ports(OutputPort("orders", CONTRACT_ID, "1.0.0", id=PORT_ID)))
    assert admin_client.delete(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 204
    assert spies.names() == ["revoke", "reconcile", "delete"]


# ── Who changes a product: its domain's owners and stewards, or an admin ────

OTHER_DOMAIN_ID = uuid.uuid4()
OWNER, STEWARD, MEMBER = DomainRole.OWNER, DomainRole.STEWARD, DomainRole.MEMBER
_CANNOT_CHANGE = "Only Owners and Stewards of its domain can change a product"
_CANNOT_DELETE = (
    "Only an Owner of its domain or a platform admin can delete a product"
)


def _caller(roles=None):
    """Someone with these domain roles, about the product of DOMAIN_ID."""
    user = User(id=USER_ID, name="Ana", email=Email("ana@example.com"))
    db = AsyncMock()
    db.fetch.side_effect = lambda *args: [
        {"domain_id": d, "role": r.value} for d, r in (roles or {}).items()
    ]
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db_connection] = lambda: db
    app.dependency_overrides[get_github_client] = lambda: None
    _use(get_get_data_product_use_case).execute.return_value = _product()
    return TestClient(app)


def _create(client, body=BODY):
    _use(get_create_data_product_use_case).execute.return_value = SavedProduct(
        _product(), []
    )
    return client.post("/api/v1/data-products", json=body)


def _update(client, body=BODY):
    _use(get_update_data_product_use_case).execute.return_value = SavedProduct(
        _product(), []
    )
    return client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=body)


def _delete(client):
    _use(get_delete_data_product_use_case).execute.return_value = True
    return client.delete(f"/api/v1/data-products/{PRODUCT_ID}")


@pytest.mark.parametrize(
    "roles",
    [
        {},
        {DOMAIN_ID: MEMBER},
        {OTHER_DOMAIN_ID: OWNER},
        {OTHER_DOMAIN_ID: OWNER, DOMAIN_ID: MEMBER},
    ],
    ids=["outside", "member", "another domain's owner", "member, owner elsewhere"],
)
@pytest.mark.parametrize(
    ("change", "detail"),
    [
        (_create, _CANNOT_CHANGE),
        (_update, _CANNOT_CHANGE),
        (_delete, _CANNOT_DELETE),
    ],
)
def test_no_one_else_changes_a_product(change, detail, roles, clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    resp = change(_caller(roles))
    assert (resp.status_code, resp.json()["detail"]) == (403, detail)


@pytest.mark.parametrize("role", [OWNER, STEWARD])
def test_owners_and_stewards_create_and_edit_in_their_domain(role, clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    client = _caller({DOMAIN_ID: role})
    assert _create(client).status_code == 201
    assert _update(client).status_code == 200


def test_moving_a_product_needs_both_domains(clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    moved = {**BODY, "domain_id": str(OTHER_DOMAIN_ID)}
    client = _caller({DOMAIN_ID: STEWARD})
    resp = _update(client, moved)
    assert (resp.status_code, resp.json()["detail"]) == (403, _CANNOT_CHANGE)
    client = _caller({DOMAIN_ID: STEWARD, OTHER_DOMAIN_ID: OWNER})
    assert _update(client, moved).status_code == 200


def test_not_even_an_admin_moves_a_product_with_a_repository(admin_client):
    stored = _product(repo_url="https://github.com/acme/dp-marketing-orders")
    products, contracts = AsyncMock(), AsyncMock()
    products.transaction = MagicMock()
    products.get_by_id.return_value = stored
    contracts.list_by_ids.return_value = []
    update = UpdateDataProductUseCase(products, contracts)
    app.dependency_overrides[get_update_data_product_use_case] = lambda: update
    github = _github()
    resp = admin_client.put(
        f"/api/v1/data-products/{PRODUCT_ID}",
        json={**BODY, "domain_id": str(OTHER_DOMAIN_ID)},
    )
    assert resp.status_code == 422
    (error,) = resp.json()["detail"]
    assert error["msg"].startswith(
        "The domain can't change once the product has a repository."
    )
    products.replace.assert_not_awaited()
    github.commit_files.assert_not_awaited()


def test_moving_a_product_into_a_domain_where_i_am_only_a_member(clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    client = _caller({DOMAIN_ID: OWNER, OTHER_DOMAIN_ID: MEMBER})
    resp = _update(client, {**BODY, "domain_id": str(OTHER_DOMAIN_ID)})
    assert (resp.status_code, resp.json()["detail"]) == (403, _CANNOT_CHANGE)
    _use(get_update_data_product_use_case).execute.assert_not_awaited()


def test_only_the_domains_owner_deletes_a_product(clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    resp = _delete(_caller({DOMAIN_ID: STEWARD}))
    assert (resp.status_code, resp.json()["detail"]) == (403, _CANNOT_DELETE)
    assert _delete(_caller({DOMAIN_ID: OWNER})).status_code == 204


def test_a_refused_delete_ends_no_access_and_deletes_nothing(clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    spies = AccessSpies().install()
    client = _caller({DOMAIN_ID: MEMBER})
    delete = _use(get_delete_data_product_use_case)
    delete.execute.side_effect = spies.record("delete", True)
    assert client.delete(f"/api/v1/data-products/{PRODUCT_ID}").status_code == 403
    assert spies.names() == []


def test_a_refused_create_or_update_saves_nothing(clear_overrides):
    from tests.unit.interface.access_spies import AccessSpies

    AccessSpies().install()
    client = _caller()
    create = _use(get_create_data_product_use_case)
    update = _use(get_update_data_product_use_case)
    client.post("/api/v1/data-products", json=BODY)
    client.put(f"/api/v1/data-products/{PRODUCT_ID}", json=BODY)
    create.execute.assert_not_awaited()
    update.execute.assert_not_awaited()
