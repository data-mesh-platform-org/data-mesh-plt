"""Where each port's tables live in Unity Catalog, per target."""

import uuid

import pytest

from backend.domain.entities.data_product import (
    DataProduct,
    InputPort,
    OutputPort,
    ProductRef,
)
from backend.use_cases.data_product.locations import (
    TableLocation,
    declared_platforms,
    input_tables,
    output_tables,
)

C1, C2, C3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _product(outputs=None, inputs=()) -> DataProduct:
    return DataProduct(
        id=uuid.uuid4(),
        name="Exposição Crédito",
        domain_id=uuid.uuid4(),
        # Renamed after its schemas were created: they keep the first name.
        domain="Riscos",
        domain_schema="risco",
        output_ports=outputs or [OutputPort("exposicao-credito", C1, "1.0.0")],
        input_ports=list(inputs),
    )


def test_two_outputs_colliding_on_a_table_name_get_their_own_tables():
    outputs = [OutputPort("a", C1, "1.0.0"), OutputPort("b", C3, "1.0.0")]
    same = {"schema": [{"name": "orders"}]}
    tables = output_tables(
        _product(outputs=outputs), {(C1, "1.0.0"): same, (C3, "1.0.0"): same}
    )
    assert tables == {
        "a": [
            TableLocation(
                port="a",
                key="a__orders",
                name="orders",
                columns=[],
                locations={
                    "dev": "dev.g_risco.orders",
                    "pre": "pre.g_risco.orders",
                    "pro": "pro.g_risco.orders",
                },
            )
        ],
        "b": [
            TableLocation(
                port="b",
                key="b__b_orders",
                name="b_orders",
                columns=[],
                locations={
                    "dev": "dev.g_risco.b_orders",
                    "pre": "pre.g_risco.b_orders",
                    "pro": "pro.g_risco.b_orders",
                },
            )
        ],
    }


def test_an_input_lives_in_the_gold_of_its_producers_domain():
    producer = ProductRef(
        uuid.uuid4(), "Cadastro PF", "active", "Clientes", domain_schema="cliente"
    )
    port = InputPort("cadastro", C2, "2.1.0", produced_by=(producer,))
    product = _product(inputs=[port])
    snapshots = {(C2, "2.1.0"): {"schema": [{"name": "clientes"}]}}
    tables = input_tables(product, snapshots, output_tables(product, snapshots))
    assert tables == {
        "cadastro": [
            TableLocation(
                port="cadastro",
                key="cadastro__clientes",
                name="clientes",
                columns=[],
                locations={
                    "dev": "dev.g_cliente.clientes",
                    "pre": "pre.g_cliente.clientes",
                    "pro": "pro.g_cliente.clientes",
                },
            )
        ]
    }


def test_a_port_without_a_contract_is_one_silver_table_named_after_it():
    product = _product(outputs=[OutputPort("free-port")])
    assert output_tables(product, {}) == {
        "free-port": [
            TableLocation(
                port="free-port",
                key="free_port__free_port",
                name="free_port",
                columns=[],
                locations={
                    "dev": "dev.s_risco.free_port",
                    "pre": "pre.s_risco.free_port",
                    "pro": "pro.s_risco.free_port",
                },
            )
        ]
    }


def test_a_contracts_server_places_the_table_in_its_environment_only():
    server = {
        "type": "databricks",
        "environment": "dev",
        "catalog": "dev",
        "schema": "legado",
    }
    contract = {"schema": [{"name": "orders"}], "servers": [server]}
    tables = output_tables(_product(), {(C1, "1.0.0"): contract})
    assert tables["exposicao-credito"][0].locations == {
        "dev": "dev.legado.orders",
        "pre": "pre.g_risco.orders",
        "pro": "pro.g_risco.orders",
    }


def test_an_input_nobody_produces_has_no_location():
    product = _product(inputs=[InputPort("cadastro", C2, "2.1.0")])
    found = input_tables(product, {(C2, "2.1.0"): {"schema": [{"name": "clientes"}]}})
    assert found["cadastro"][0].locations == {"dev": "", "pre": "", "pro": ""}


def test_an_input_without_a_contract_has_no_tables():
    product = _product(inputs=[InputPort("core-bancario")])
    assert input_tables(product, {}) == {"core-bancario": []}


@pytest.mark.parametrize(
    ("servers", "found"),
    [
        (["postgres"], ["postgres"]),
        # Once each, in the order the contract declares them.
        (["postgres", "databricks", "postgres"], ["postgres", "databricks"]),
        ([], []),
    ],
)
def test_the_platforms_a_contract_declares(servers, found):
    contract = {"servers": [{"server": "s", "type": t} for t in servers]}
    assert declared_platforms(contract) == found


def test_a_contract_without_servers_declares_no_platform():
    assert declared_platforms({}) == []
