"""Who may open a table through a port, now that a domain's products share schemas."""

import uuid

import pytest

from backend.domain.entities.data_product import (
    ContractSummary,
    DataProduct,
    OutputPort,
)
from backend.domain.entities.domain import Domain, RemovedDomain
from backend.use_cases.data_access.table_trust import (
    NO_REPOSITORY,
    NOT_APPROVED,
    OTHER_DOMAINS_CONTRACT,
    OTHER_DOMAINS_SCHEMA,
    WORKING_LAYER,
    TableTrust,
)

CONTRACT = uuid.uuid4()
RISCO = Domain(uuid.uuid4(), "Risco", schema_name="risco")
COBRANCA = Domain(uuid.uuid4(), "Cobranca", schema_name="cobranca")
GONE = RemovedDomain(uuid.uuid4(), "Folha", "folha")
GONE_BEFORE_SCHEMAS = RemovedDomain(uuid.uuid4(), "Antigo", None)


def _port(contract_domain=RISCO) -> OutputPort:
    summary = ContractSummary("Exposicao", "active", "1.0.0", "", contract_domain.id)
    return OutputPort("saida", CONTRACT, "1.0.0", contract=summary)


def _product(port, repo_url="https://github.com/org/dp-risco-exposicao") -> DataProduct:
    return DataProduct(
        id=uuid.uuid4(),
        name="Exposicao",
        domain_id=RISCO.id,
        domain="Risco",
        domain_schema="risco",
        output_ports=[port],
        repo_url=repo_url,
    )


def _names(location) -> dict:
    """A contract whose own server places its table at `location`."""
    catalog, schema, _ = location.split(".")
    server = {"type": "databricks", "environment": "dev", "catalog": catalog}
    return {"servers": [server | {"schema": schema}]}


def _withheld(location, *, port=None, product=None, contract=None, published=True):
    port = port or _port()
    product = product or _product(port)
    trust = TableTrust(
        [product],
        {(CONTRACT, "1.0.0"): port.contract.domain_id} if published else {},
        [RISCO, COBRANCA, GONE, GONE_BEFORE_SCHEMAS],
    )
    contract = _names(location) if contract is None else contract
    return trust.withheld(product, port, contract, "dev", location)


@pytest.mark.parametrize("contract", [{}, None], ids=["by convention", "by its server"])
def test_the_domains_gold_opens_for_a_contract_of_the_domain(contract):
    assert _withheld("dev.g_risco.exposicao", contract=contract) is None


def test_a_draft_opens_the_domains_gold_too():
    assert _withheld("dev.g_risco.exposicao", contract={}, published=False) is None


def test_the_domains_gold_stays_closed_to_a_contract_of_another_domain():
    found = _withheld("dev.g_risco.exposicao", port=_port(COBRANCA), contract={})
    assert found == OTHER_DOMAINS_CONTRACT


@pytest.mark.parametrize("contract", [{}, None], ids=["by convention", "by its server"])
def test_without_a_repository_the_domains_gold_is_not_the_products_yet(contract):
    port = _port()
    product = _product(port, repo_url=None)
    found = _withheld(
        "dev.g_risco.exposicao", port=port, product=product, contract=contract
    )
    assert found == NO_REPOSITORY


@pytest.mark.parametrize(
    "schema", ["b_risco", "s_risco", "b_cobranca", "s_cobranca", "s_folha"]
)
def test_bronze_and_silver_never_open(schema):
    assert _withheld(f"dev.{schema}.operacoes") == WORKING_LAYER


@pytest.mark.parametrize("schema", ["g_cobranca", "g_folha"])
def test_the_gold_of_another_domain_never_opens(schema):
    assert _withheld(f"dev.{schema}.salarios") == OTHER_DOMAINS_SCHEMA


@pytest.mark.parametrize(
    "location", ["DEV.g_cobranca.x", "dev.G_Cobranca.x", "dev.`g_cobranca`.x"]
)
def test_another_spelling_is_the_same_schema(location):
    assert _withheld(location) == OTHER_DOMAINS_SCHEMA


def test_a_schema_of_no_domain_needs_an_approved_contract():
    assert _withheld("dev.legado.saldo") is None
    assert _withheld("dev.legado.saldo", published=False) == NOT_APPROVED


def test_a_schema_that_only_looks_like_a_layer_is_judged_as_any_other():
    assert _withheld("dev.g_antigo.saldo") is None
