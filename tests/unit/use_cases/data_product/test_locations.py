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
        domain="Riscos",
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
                    "dev": "dev.riscos_exposicao_credito.orders",
                    "pre": "pre.riscos_exposicao_credito.orders",
                    "pro": "pro.riscos_exposicao_credito.orders",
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
                    "dev": "dev.riscos_exposicao_credito.b_orders",
                    "pre": "pre.riscos_exposicao_credito.b_orders",
                    "pro": "pro.riscos_exposicao_credito.b_orders",
                },
            )
        ],
    }


def test_an_input_lives_where_its_producer_writes():
    producer = ProductRef(uuid.uuid4(), "Cadastro PF", "active", "Clientes")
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
                    "dev": "dev.clientes_cadastro_pf.clientes",
                    "pre": "pre.clientes_cadastro_pf.clientes",
                    "pro": "pro.clientes_cadastro_pf.clientes",
                },
            )
        ]
    }


def test_a_port_without_a_contract_is_one_table_named_after_it():
    product = _product(outputs=[OutputPort("free-port")])
    assert output_tables(product, {}, repo="dp-riscos-x") == {
        "free-port": [
            TableLocation(
                port="free-port",
                key="free_port__free_port",
                name="free_port",
                columns=[],
                locations={
                    "dev": "dev.riscos_x.free_port",
                    "pre": "pre.riscos_x.free_port",
                    "pro": "pro.riscos_x.free_port",
                },
            )
        ]
    }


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
