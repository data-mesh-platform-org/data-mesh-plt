"""The scaffold plan: the template context built from a product and its
contracts (ODPS ports, ODCS schema and servers), and the platform-owned files."""

import uuid

import pytest
import yaml

from backend.domain.entities.data_product import (
    DataProduct,
    Implementation,
    InputPort,
    OutputPort,
    ProductRef,
)
from backend.use_cases.data_product.scaffold import (
    ScaffoldSettings,
    build_scaffold_plan,
    platform_files,
    product_tier,
    repo_name,
)
from tests.fixtures.odps.validator import problems

C1, C2, C3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
PID = uuid.uuid4()
PY = Implementation("python", "pyspark", "pipeline", "v2.0.0")
SCALA = Implementation("scala", None, None, "v2.0.0")
SETTINGS = ScaffoldSettings(
    databricks_host="https://adb-1.azuredatabricks.net",
    ci_workflows_repo="data-mesh-platform-org/dmplt-gh-workflows",
    scaffolds_ref="v2.0.0",
)
EXPOSICAO = {
    "name": "exposicao",
    "properties": [
        {"name": "id", "logicalType": "string", "required": True},
        {"name": "valor", "logicalType": "number"},
    ],
}


def _product(outputs=None, inputs=(), **kw) -> DataProduct:
    fields = {
        "id": PID,
        "name": "Exposição Crédito",
        "domain_id": uuid.uuid4(),
        "domain": "Riscos",
        "description": {"purpose": "Exposure", "usage": "", "limitations": ""},
        "output_ports": outputs or [OutputPort("exposicao-credito", C1, "1.0.0")],
        "input_ports": list(inputs),
    }
    return DataProduct(**{**fields, **kw})


def _server(environment, catalog="dev", schema="risco_core"):
    return {
        "server": "d",
        "type": "databricks",
        "environment": environment,
        "catalog": catalog,
        "schema": schema,
    }


def test_location_comes_from_the_databricks_server_of_the_target():
    snapshot = {"servers": [_server("dev")], "schema": [EXPOSICAO]}
    plan = build_scaffold_plan(
        _product(), PY, {(C1, "1.0.0"): snapshot}, {C1: 2}, SETTINGS
    )
    table = plan.context["ports"]["outputs"][0]["tables"][0]
    assert table["locations"]["dev"] == "dev.risco_core.exposicao"
    assert table["locations"]["pre"] == "pre.riscos_exposicao_credito.exposicao"
    assert plan.conventions == ()


def test_output_without_a_dev_server_is_listed_with_its_convention_location():
    plan = build_scaffold_plan(
        _product(), PY, {(C1, "1.0.0"): {"schema": [EXPOSICAO]}}, {C1: 2}, SETTINGS
    )
    assert plan.conventions == (
        ("exposicao-credito", "dev.riscos_exposicao_credito.exposicao"),
    )


def test_columns_carry_the_odcs_logical_type_and_required():
    plan = build_scaffold_plan(
        _product(), PY, {(C1, "1.0.0"): {"schema": [EXPOSICAO]}}, {C1: 2}, SETTINGS
    )
    assert plan.context["ports"]["outputs"][0]["tables"][0]["columns"] == [
        {"name": "id", "logical_type": "string", "required": True},
        {"name": "valor", "logical_type": "number", "required": False},
    ]


def test_output_without_contract_is_one_table_named_after_the_port():
    product = _product(outputs=[OutputPort("alerta-limite", type="topic")])
    plan = build_scaffold_plan(product, PY, {}, {}, SETTINGS)
    assert plan.context["ports"]["outputs"] == [
        {
            "port": "alerta-limite",
            "contract_id": "",
            "version": "",
            "tables": [
                {
                    "key": "alerta_limite__alerta_limite",
                    "name": "alerta_limite",
                    "columns": [],
                    "locations": {
                        t: f"{t}.riscos_exposicao_credito.alerta_limite"
                        for t in ("dev", "pre", "pro")
                    },
                }
            ],
        }
    ]
    assert plan.conventions == ()


def test_missing_snapshot_falls_back_to_the_convention():
    plan = build_scaffold_plan(_product(), PY, {}, {C1: 3}, SETTINGS)
    table = plan.context["ports"]["outputs"][0]["tables"][0]
    assert (table["name"], table["columns"]) == ("exposicao_credito", [])
    assert table["locations"]["dev"] == "dev.riscos_exposicao_credito.exposicao_credito"


def test_input_convention_uses_the_producing_product():
    producer = ProductRef(uuid.uuid4(), "Cadastro PF", "active", "Clientes")
    port = InputPort("cadastro", C2, "2.1.0", produced_by=(producer,))
    snapshot = {"schema": [{"name": "clientes"}]}
    plan = build_scaffold_plan(
        _product(inputs=[port]), PY, {(C2, "2.1.0"): snapshot}, {}, SETTINGS
    )
    table = plan.context["ports"]["inputs"][0]["tables"][0]
    assert table["locations"]["dev"] == "dev.clientes_cadastro_pf.clientes"
    assert plan.context["ports"]["inputs"][0]["external"] is False


def test_input_without_server_or_producer_has_empty_locations():
    port = InputPort("cadastro", C2, "2.1.0")
    plan = build_scaffold_plan(_product(inputs=[port]), PY, {}, {}, SETTINGS)
    table = plan.context["ports"]["inputs"][0]["tables"][0]
    assert table["locations"] == {"dev": "", "pre": "", "pro": ""}


def test_external_input():
    plan = build_scaffold_plan(
        _product(inputs=[InputPort("core-bancario")]), PY, {}, {}, SETTINGS
    )
    assert plan.context["ports"]["inputs"] == [
        {
            "port": "core-bancario",
            "contract_id": "",
            "version": "",
            "external": True,
            "tables": [],
        }
    ]


def test_keys_are_unique_identifiers_even_for_equal_table_names():
    outputs = [OutputPort("a", C1, "1.0.0"), OutputPort("b", C3, "1.0.0")]
    same = {"schema": [{"name": "orders"}]}
    plan = build_scaffold_plan(
        _product(outputs=outputs),
        PY,
        {(C1, "1.0.0"): same, (C3, "1.0.0"): same},
        {},
        SETTINGS,
    )
    keys = [t["key"] for p in plan.context["ports"]["outputs"] for t in p["tables"]]
    # Same convention location: the second table is renamed after its port.
    assert keys == ["a__orders", "b__b_orders"]
    assert all(k.isidentifier() for k in keys)


def test_tier_is_the_strictest_output_contract_and_4_without_one():
    two = _product(outputs=[OutputPort("a", C1, "1.0.0"), OutputPort("b", C3, "1.0.0")])
    assert product_tier(two, {C1: 3, C3: 1}) == 1
    assert product_tier(_product(outputs=[OutputPort("free")]), {}) == 4


def test_python_context_keys_match_the_contract():
    plan = build_scaffold_plan(_product(), PY, {}, {C1: 2}, SETTINGS)
    assert set(plan.context) == {
        "product_name",
        "product_slug",
        "domain",
        "repo_name",
        "product_id",
        "description",
        "owner_email",
        "tier",
        "databricks_host",
        "ci_workflows_repo",
        "ports",
        "engine",
        "product_template",
        "python_version",
    }
    assert plan.template_dir == "python-data-product"
    assert (plan.context["tier"], plan.tier) == ("2", 2)
    assert plan.context["product_slug"] == "exposicao-credito"
    assert plan.context["domain"] == "riscos"
    assert plan.context["product_id"] == str(PID)
    assert plan.context["description"] == "Exposure"


def test_scala_context_has_no_engine_or_template():
    plan = build_scaffold_plan(_product(), SCALA, {}, {}, SETTINGS)
    assert plan.template_dir == "scala-data-product"
    assert not {"engine", "product_template", "python_version"} & set(plan.context)


def test_repo_name_is_the_platforms_or_the_existing_one():
    assert repo_name(_product()) == "dp-riscos-exposicao-credito"
    plan = build_scaffold_plan(
        _product(), PY, {}, {}, SETTINGS, repo="dp-riscos-x-1a2b3c4d"
    )
    assert (plan.repo_name, plan.context["repo_name"]) == ("dp-riscos-x-1a2b3c4d",) * 2


@pytest.mark.parametrize(
    ("members", "email"),
    [
        (
            [
                {"username": "dev@x.com", "role": "data engineer"},
                {"username": "jane@x.com", "role": "Owner"},
            ],
            "jane@x.com",
        ),
        ([{"username": "jane", "role": "owner"}], ""),
        ([{"username": 'Jane "J" <jane@x.com>', "role": "owner"}], ""),
        ([{"username": "jane@x.com" + chr(10) + "evil: 1", "role": "owner"}], ""),
        ([], ""),
    ],
)
def test_owner_email_is_the_first_owner_member_with_an_email(members, email):
    plan = build_scaffold_plan(
        _product(team={"members": members}), PY, {}, {}, SETTINGS
    )
    assert plan.context["owner_email"] == email


def test_platform_files_are_valid_odps_and_platform_yaml():
    product = _product(implementation=PY)
    files = platform_files(product, 2)
    odps = files["odps.yaml"].decode()
    assert odps.startswith(
        f"# Generated by the Data Mesh Platform from product {PID}. Do not edit:"
    )
    assert problems(yaml.safe_load(odps)) == []
    platform = files[".dmplt/platform.yaml"].decode()
    assert platform.startswith("# Generated by the Data Mesh Platform. Do not edit:")
    assert yaml.safe_load(platform) == {
        "product_id": str(PID),
        "tier": 2,
        "implementation": {
            "language": "python",
            "engine": "pyspark",
            "template": "pipeline",
            "scaffold_ref": "v2.0.0",
        },
    }


def test_platform_yaml_names_the_domain_principal_when_given_one():
    product = _product(implementation=PY)
    files = platform_files(product, 2, client_id="0b6c1d6e-app")
    platform = yaml.safe_load(files[".dmplt/platform.yaml"])
    assert platform["domain_id"] == str(product.domain_id)
    assert platform["databricks"] == {"dev": {"client_id": "0b6c1d6e-app"}}
    assert "identity" not in platform["implementation"]


def test_a_suffixed_repository_gets_its_own_convention_schema():
    """Two products with the same name share neither schema nor tables."""
    plan = build_scaffold_plan(
        _product(), PY, {}, {}, SETTINGS, repo="dp-riscos-exposicao-credito-1a2b3c4d"
    )
    table = plan.context["ports"]["outputs"][0]["tables"][0]
    assert table["locations"]["dev"] == (
        "dev.riscos_exposicao_credito_1a2b3c4d.exposicao_credito"
    )


def test_outputs_never_share_a_location():
    outputs = [OutputPort("eventos"), OutputPort("b", C1, "1.0.0")]
    snapshot = {"schema": [{"name": "eventos"}]}
    plan = build_scaffold_plan(
        _product(outputs=outputs), PY, {(C1, "1.0.0"): snapshot}, {}, SETTINGS
    )
    tables = [t for p in plan.context["ports"]["outputs"] for t in p["tables"]]
    assert [t["name"] for t in tables] == ["eventos", "b_eventos"]
    dev = [t["locations"]["dev"] for t in tables]
    assert len(set(dev)) == 2
