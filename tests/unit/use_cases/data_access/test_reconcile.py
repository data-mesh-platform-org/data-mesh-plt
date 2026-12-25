"""The reconcile pass, with in-memory repositories and a fake Unity Catalog."""

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import yaml

from backend.domain.entities.access_request import AccessRequest, GrantState
from backend.domain.entities.data_product import (
    ContractSummary,
    DataProduct,
    OutputPort,
)
from backend.domain.entities.domain import Domain, DomainMember
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.infra.databricks_client import DatabricksError
from backend.infra.unity_catalog_grants import UnknownPrincipal
from backend.use_cases.data_access.reconcile import ReconcileAccess, Scope
from backend.use_cases.data_access.reconcile_core import Securable

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
CONTRACT = uuid.uuid4()
DEV = "dev.g_risco"
REPO = "https://github.com/org/dp-risco-exposicao"


def _table(name, env="dev"):
    return Securable("table", f"{env}.g_risco.{name}")


def _schema(env="dev"):
    return Securable("schema", f"{env}.g_risco")


# --- fakes ---------------------------------------------------------------------


class FakeRequests:
    def __init__(self, requests=()):
        self.requests = list(requests)
        self.states: dict[tuple, GrantState] = {}
        self.runs = []
        self.expired_at = []

    async def approved(self, product_ids=None):
        return [
            r
            for r in self.requests
            if r.status == "approved"
            and (product_ids is None or r.product_id in product_ids)
        ]

    async def ended(self):
        def key(r):
            return (r.product_id, r.port_name, r.grantee_user_id, r.grantee_domain_id)

        live = {key(r) for r in self.requests if r.status == "approved"}
        return [
            r
            for r in self.requests
            if r.status in ("expired", "revoked") and key(r) not in live
        ]

    async def expire_due(self, now):
        self.expired_at.append(now)
        pairs = []
        for i, r in enumerate(self.requests):
            if r.status == "approved" and r.expires_at and r.expires_at <= now:
                self.requests[i] = dataclasses.replace(r, status="expired")
                pairs.append((r.product_id, r.port_name))
        return pairs

    async def record_states(self, rows, ports=()):
        for key in [k for k in self.states if (k[0], k[1]) in set(ports)]:
            del self.states[key]
        # One statement writes them all, and Postgres refuses a repeated key there.
        assert len({row[:5] for row in rows}) == len(rows)
        for row in rows:
            self.states[row[:5]] = row

    async def states_for_products(self, product_ids):
        return [s for s in self.states.values() if s.product_id in product_ids]

    async def record_run(self, summary):
        self.runs.append(summary)


class _Listing:
    def __init__(self, items):
        self.items = items

    async def list(self):
        return list(self.items)

    async def list_removed(self):
        return []


class FakeContracts:
    def __init__(self, versions, published=None):
        # (contract_id, version) -> ODCS document
        self.versions = versions
        # (contract_id, version) -> the contract's domain
        self.published = published or {}

    async def get_version_yamls(self, refs):
        return {r: yaml.safe_dump(self.versions[r]) for r in refs if r in self.versions}

    async def published_versions(self, refs):
        return {r: self.published[r] for r in refs if r in self.published}


class FakeGrants:
    """Unity Catalog: securable -> {(principal, privilege)}; absent = not created."""

    def __init__(self, existing):
        self.grants = {s: set(g) for s, g in existing.items()}
        self.failing: set[Securable] = set()
        self.unknown: set[str] = set()
        self.patches = []

    async def current(self, securable):
        if securable in self.failing:
            raise DatabricksError(500, "boom")
        if securable not in self.grants:
            return None
        return set(self.grants[securable])

    async def apply(self, securable, add, remove):
        if securable in self.failing:
            raise DatabricksError(500, "boom")
        if self.unknown & {p for p, privs in add.items() if privs}:
            raise UnknownPrincipal(400, "PRINCIPAL_DOES_NOT_EXIST")
        self.patches.append((securable, add, remove))
        for principal, privileges in add.items():
            self.grants[securable] |= {(principal, p) for p in privileges}
        for principal, privileges in remove.items():
            self.grants[securable] -= {(principal, p) for p in privileges}


# --- the world -------------------------------------------------------------------


class World:
    """Risco produces Exposicao (port `exposicao`, tables exposicao and limites);
    olga is a member of Risco; ana and bob are other users; Cobranca is another
    domain, with a principal in dev only."""

    def __init__(self, tables=("exposicao", "limites"), max_ratio=0.2, max_count=50):
        self.olga = User(uuid.uuid4(), "olga", Email("olga@x.io"))
        self.ana = User(uuid.uuid4(), "ana", Email("ana@x.io"))
        self.bob = User(uuid.uuid4(), "bob", Email("bob@x.io"))
        self.risco = Domain(
            uuid.uuid4(),
            "Risco",
            schema_name="risco",
            members=[DomainMember(self.olga.id, "olga", DomainRole.MEMBER)],
            databricks_identity={"dev": {"client_id": "risco-app"}},
        )
        self.cobranca = Domain(
            uuid.uuid4(),
            "Cobranca",
            schema_name="cobranca",
            databricks_identity={"dev": {"client_id": "cob-app"}},
        )
        self.contracts = FakeContracts(
            {
                (CONTRACT, "1.0.0"): {"schema": [{"name": t} for t in tables]},
                (CONTRACT, "2.0.0"): {"schema": [{"name": tables[0]}]},
            }
        )
        self.contracts.published = dict.fromkeys(self.contracts.versions, self.risco.id)
        self.product = self._product("1.0.0")
        self.others = []
        self.requests = FakeRequests()
        self.uc = FakeGrants(
            {_table(t): set() for t in tables} | {_schema(): set()}
        )
        self.max_ratio, self.max_count = max_ratio, max_count

    def port(self, name, version="1.0.0", contract_id=CONTRACT):
        """An output port whose contract is Risco's."""
        summary = ContractSummary(name, "active", version, "Risco", self.risco.id)
        return OutputPort(name, contract_id, version, contract=summary)

    def _product(self, version, ports=("exposicao",)):
        return DataProduct(
            id=getattr(self, "product", None) and self.product.id or uuid.uuid4(),
            name="Exposicao",
            domain_id=self.risco.id,
            domain="Risco",
            domain_schema="risco",
            output_ports=[self.port(p, version) for p in ports],
            repo_url=REPO,
        )

    def write_to(self, schema, catalog="dev"):
        """The port's contract names `schema` in dev itself."""
        self.contracts.versions[(CONTRACT, "1.0.0")] = {
            "schema": [{"name": "salarios"}],
            "servers": [
                {
                    "server": "d",
                    "type": "databricks",
                    "environment": "dev",
                    "catalog": catalog,
                    "schema": schema,
                }
            ],
        }

    def produce(self, name, domain):
        """Another product, with its repository, in `domain`."""
        self.others.append(
            DataProduct(
                name=name,
                domain_id=domain.id,
                domain=domain.name,
                domain_schema=domain.schema_name,
                output_ports=[OutputPort("saida")],
                repo_url=f"https://github.com/org/dp-{domain.name.lower()}-{name.lower()}",
            )
        )

    def approve(self, *, user=None, domain=None, port="exposicao", **extra):
        request = AccessRequest(
            id=uuid.uuid4(),
            product_id=self.product.id,
            port_name=port,
            contract_id=CONTRACT,
            grantee_user_id=user.id if user else None,
            grantee_domain_id=domain.id if domain else None,
            **({"status": "approved"} | extra),
        )
        self.requests.requests.append(request)
        return request

    def reconciler(self, grants="default"):
        return ReconcileAccess(
            requests=self.requests,
            products=_Listing([self.product, *self.others]),
            contracts=self.contracts,
            domains=_Listing([self.risco, self.cobranca]),
            users=_Listing([self.olga, self.ana, self.bob]),
            grants=self.uc if grants == "default" else grants,
            now=lambda: NOW,
            max_ratio=self.max_ratio,
            max_count=self.max_count,
        )

    def state(self, table, principal, env="dev"):
        found = self.requests.states.get(
            (self.product.id, "exposicao", env, f"{env}.g_risco.{table}", principal)
        )
        return found.result if found else None


@pytest.fixture
def world():
    return World()


# --- tests -----------------------------------------------------------------------


async def test_an_approved_person_gets_select_and_use_schema(world):
    world.approve(user=world.ana)
    summary = await world.reconciler().run()
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("limites")]
    assert ("ana@x.io", "USE_SCHEMA") in world.uc.grants[_schema()]
    assert world.state("exposicao", "ana@x.io") == "applied"
    assert (summary.stopped, summary.errors) == (False, 0)


async def test_members_of_the_producing_domain_read_without_a_request(world):
    summary = await world.reconciler().run()
    assert ("olga@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert ("olga@x.io", "USE_SCHEMA") in world.uc.grants[_schema()]
    # Two tables and the schema.
    assert summary.added == 3


async def test_an_approved_domain_reads_through_its_principal(world):
    world.approve(domain=world.cobranca)
    await world.reconciler().run()
    assert ("cob-app", "SELECT") in world.uc.grants[_table("exposicao")]


async def test_a_revoked_request_loses_its_grants(world):
    world.uc.grants[_table("exposicao")] |= {("ana@x.io", "SELECT")}
    world.uc.grants[_schema()] |= {("ana@x.io", "USE_SCHEMA")}
    world.approve(user=world.ana, status="revoked")
    summary = await world.reconciler().run(force=True)
    assert ("ana@x.io", "SELECT") not in world.uc.grants[_table("exposicao")]
    assert ("ana@x.io", "USE_SCHEMA") not in world.uc.grants[_schema()]
    assert summary.removed == 2


async def test_a_table_not_yet_created_waits_and_is_never_a_removal(world):
    del world.uc.grants[_table("limites")]
    world.approve(user=world.ana)
    summary = await world.reconciler().run()
    assert world.state("limites", "ana@x.io") == "waiting_for_table"
    assert world.state("exposicao", "ana@x.io") == "applied"
    assert summary.removed == 0
    # pre and pro have no tables either: 2 tables x 2 principals x 3 environments,
    # minus the 2 applied in dev.
    assert summary.waiting == 10


async def test_a_domain_without_a_principal_in_an_environment(world):
    world.uc.grants[_table("exposicao", "pro")] = set()
    world.approve(domain=world.cobranca)
    await world.reconciler().run()
    assert world.state("exposicao", "Cobranca", env="pro") == "no_databricks_principal"
    assert world.state("exposicao", "cob-app") == "applied"


async def test_a_domain_without_a_principal_waits_where_there_is_no_table(world):
    """Nothing to read there yet, so the missing principal is not the problem."""
    world.approve(domain=world.cobranca)
    summary = await world.reconciler().run()
    for env in ("pre", "pro"):
        assert world.state("exposicao", "Cobranca", env=env) == "waiting_for_table"
    assert world.state("exposicao", "cob-app") == "applied"
    # 2 tables x (olga and Cobranca) x (pre and pro).
    assert summary.waiting == 8


async def test_a_person_databricks_does_not_know(world):
    world.approve(user=world.ana)
    world.uc.unknown = {"ana@x.io"}
    summary = await world.reconciler().run()
    assert world.state("exposicao", "ana@x.io") == "no_databricks_principal"
    assert world.state("exposicao", "olga@x.io") == "applied"
    assert ("olga@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert summary.errors == 0


def _stale(world, n):
    """`n` managed users with leftover grants on both tables and the schema."""
    users = [User(uuid.uuid4(), f"u{i}", Email(f"u{i}@x.io")) for i in range(n)]
    for u in users:
        world.uc.grants[_table("exposicao")].add((str(u.email), "SELECT"))
        world.uc.grants[_table("limites")].add((str(u.email), "SELECT"))
        world.uc.grants[_schema()].add((str(u.email), "USE_SCHEMA"))
    return users


def _with_users(world, users):
    reconciler = world.reconciler()
    reconciler._users = _Listing([world.olga, world.ana, world.bob, *users])
    return reconciler


async def test_a_full_pass_that_would_remove_too_much_stops(world):
    users = _stale(world, 2)
    # olga's three grants are in place, the two stale users have six.
    world.uc.grants[_table("exposicao")].add(("olga@x.io", "SELECT"))
    world.uc.grants[_table("limites")].add(("olga@x.io", "SELECT"))
    world.uc.grants[_schema()].add(("olga@x.io", "USE_SCHEMA"))
    summary = await _with_users(world, users).run()
    assert summary.stopped is True
    assert summary.stop_reason == "Would remove 6 of 9 managed grants"
    assert world.uc.patches == []
    assert world.requests.runs == [summary]
    assert world.requests.states == {}


async def test_force_applies_a_stopped_pass(world):
    users = _stale(world, 2)
    summary = await _with_users(world, users).run(force=True)
    assert (summary.stopped, summary.forced, summary.removed) == (False, True, 6)
    assert ("u0@x.io", "SELECT") not in world.uc.grants[_table("exposicao")]


async def test_the_count_limit_stops_a_pass_too():
    world = World(max_ratio=1.0, max_count=5)
    users = _stale(world, 2)
    summary = await _with_users(world, users).run()
    assert summary.stop_reason == "Would remove 6 of 6 managed grants"


async def test_a_pass_scoped_to_one_port_is_exempt_from_the_limit(world):
    users = _stale(world, 2)
    summary = await _with_users(world, users).run(Scope(world.product.id, "exposicao"))
    assert (summary.stopped, summary.removed) == (False, 6)
    assert world.requests.runs == []


def _move(world, request, **changes):
    """Changes a request behind the reconciler's back, as a decision does."""
    moved = dataclasses.replace(request, **changes)
    world.requests.requests[world.requests.requests.index(request)] = moved
    return moved


def _due(world, request):
    return _move(world, request, expires_at=NOW - timedelta(minutes=1))


def _add_alerta(world):
    """A second port, `alerta`, whose table is in the same schema."""
    world.contracts.versions[(CONTRACT, "1.0.0")] = {"schema": [{"name": "exposicao"}]}
    other = uuid.uuid4()
    world.contracts.versions[(other, "1.0.0")] = {"schema": [{"name": "alerta"}]}
    world.contracts.published[(other, "1.0.0")] = world.risco.id
    world.product = DataProduct(
        id=world.product.id,
        name="Exposicao",
        domain_id=world.risco.id,
        domain="Risco",
        domain_schema="risco",
        output_ports=[world.port("exposicao"), world.port("alerta", contract_id=other)],
        repo_url=REPO,
    )


async def test_an_expiry_goes_whatever_part_of_the_grants_it_is(world):
    """Half of the grants are ana's: no sign of a bug, her access was until now."""
    request = world.approve(user=world.ana, expires_at=NOW + timedelta(days=1))
    await world.reconciler().run()
    _due(world, request)
    summary = await world.reconciler().run()
    assert (summary.stopped, summary.removed) == (False, 3)
    assert not any(p == "ana@x.io" for g in world.uc.grants.values() for p, _ in g)
    assert ("olga@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert world.state("exposicao", "ana@x.io") is None


async def test_a_domains_expiry_goes_too(world):
    request = world.approve(domain=world.cobranca, expires_at=NOW + timedelta(days=1))
    await world.reconciler().run()
    _due(world, request)
    summary = await world.reconciler().run()
    assert (summary.stopped, summary.removed) == (False, 3)
    assert ("cob-app", "SELECT") not in world.uc.grants[_table("exposicao")]


@pytest.mark.parametrize("status", ["expired", "revoked"])
async def test_an_access_that_ended_before_goes_in_the_next_pass(world, status):
    """The pass that should have removed it stopped, or Databricks was down."""
    request = world.approve(user=world.ana)
    await world.reconciler().run()
    _move(world, request, status=status)
    summary = await world.reconciler().run()
    assert (summary.stopped, summary.removed) == (False, 3)
    assert ("ana@x.io", "SELECT") not in world.uc.grants[_table("exposicao")]


async def test_an_expiry_does_not_make_room_for_other_removals(world):
    request = world.approve(user=world.ana, expires_at=NOW + timedelta(days=1))
    await world.reconciler().run()
    users = _stale(world, 2)
    _due(world, request)
    summary = await _with_users(world, users).run()
    # Of the twelve, ana's three count neither as removed nor as found.
    assert summary.stop_reason == "Would remove 6 of 9 managed grants"
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("exposicao")]


async def test_an_expiry_explains_no_removal_on_another_port(world):
    """Ana's request for `alerta` vanished: that one does look like a bug."""
    _add_alerta(world)
    world.uc.grants[_table("alerta")] = set()
    request = world.approve(user=world.ana, expires_at=NOW + timedelta(days=1))
    lost = world.approve(user=world.ana, port="alerta")
    await world.reconciler().run()
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("alerta")]
    _due(world, request)
    world.requests.requests.remove(lost)
    summary = await world.reconciler().run()
    # Her SELECT on alerta, among it and olga's three.
    assert summary.stop_reason == "Would remove 1 of 4 managed grants"


async def test_a_dry_run_lists_changes_and_applies_nothing(world):
    world.approve(user=world.ana, expires_at=NOW - timedelta(days=1))
    world.approve(user=world.bob)
    summary = await world.reconciler().run(dry_run=True)
    assert world.uc.patches == []
    assert world.requests.expired_at == []
    assert world.requests.states == {}
    assert summary.dry_run is True
    assert {
        "action": "add",
        "securable": f"{DEV}.exposicao",
        "principal": "bob@x.io",
        "privilege": "SELECT",
    } in summary.changes
    assert summary.added == len([c for c in summary.changes if c["action"] == "add"])
    assert world.requests.runs == [summary]


async def test_a_dry_run_reports_that_it_would_stop(world):
    users = _stale(world, 2)
    summary = await _with_users(world, users).run(dry_run=True)
    assert summary.stopped is True
    assert world.uc.patches == []


async def test_a_databricks_error_on_one_table_does_not_stop_the_pass(world):
    world.uc.failing = {_table("limites")}
    world.approve(user=world.ana)
    summary = await world.reconciler().run()
    assert (summary.errors, summary.stopped) == (1, False)
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert world.state("limites", "ana@x.io") == "error"
    assert world.state("exposicao", "ana@x.io") == "applied"


async def test_databricks_unreachable_removes_nothing(world):
    world.uc.grants[_table("exposicao")].add(("bob@x.io", "SELECT"))
    world.uc.failing = {_table("exposicao"), _table("limites"), _schema()}
    summary = await world.reconciler().run()
    assert (summary.stopped, summary.removed, summary.added) == (False, 0, 0)
    assert summary.errors == 3
    assert ("bob@x.io", "SELECT") in world.uc.grants[_table("exposicao")]


async def test_expiry_comes_first_and_its_grants_go_in_the_same_pass(world):
    world.uc.grants[_table("exposicao")].add(("ana@x.io", "SELECT"))
    world.approve(user=world.ana, expires_at=NOW - timedelta(minutes=1))
    await world.reconciler().run(force=True)
    assert world.requests.requests[0].status == "expired"
    assert ("ana@x.io", "SELECT") not in world.uc.grants[_table("exposicao")]


async def test_a_scoped_pass_expires_nothing(world):
    world.approve(user=world.ana, expires_at=NOW - timedelta(minutes=1))
    await world.reconciler().run(Scope(world.product.id, "exposicao"))
    assert world.requests.expired_at == []


async def test_a_table_dropped_by_a_new_contract_version(world):
    """The port moves to 2.0.0, which keeps exposicao and drops limites."""
    world.approve(user=world.ana)
    await world.reconciler().run()
    world.product = world._product("2.0.0")
    await world.reconciler().run(Scope(world.product.id, "exposicao"))
    assert ("ana@x.io", "SELECT") not in world.uc.grants[_table("limites")]
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert ("ana@x.io", "USE_SCHEMA") in world.uc.grants[_schema()]
    assert world.state("limites", "ana@x.io") is None


async def test_a_scoped_pass_keeps_the_schema_another_port_needs(world):
    """Both ports write to the domain's gold; ana reads only `alerta`."""
    _add_alerta(world)
    world.uc.grants[_table("alerta")] = {("ana@x.io", "SELECT")}
    world.uc.grants[_schema()] = {("ana@x.io", "USE_SCHEMA")}
    world.approve(user=world.ana, port="alerta")
    await world.reconciler().run(Scope(world.product.id, "exposicao"))
    assert ("ana@x.io", "USE_SCHEMA") in world.uc.grants[_schema()]


async def test_a_port_without_a_contract_grants_nothing(world):
    world.product = DataProduct(
        id=world.product.id,
        name="Exposicao",
        domain_id=world.risco.id,
        domain="Risco",
        output_ports=[OutputPort("exposicao")],
    )
    summary = await world.reconciler().run()
    assert (summary.added, world.uc.patches) == (0, [])


async def test_grants_outside_the_platform_are_reported_per_product(world):
    world.uc.grants[_table("exposicao")].add(("manual-group", "SELECT"))
    world.uc.grants[Securable("catalog", "dev")] = {("account users", "USE_CATALOG")}
    summary = await world.reconciler().run()
    unmanaged = summary.unmanaged[str(world.product.id)]
    assert {
        "securable": f"{DEV}.exposicao",
        "principal": "manual-group",
        "privilege": "SELECT",
    } in unmanaged
    assert {
        "securable": "dev",
        "principal": "account users",
        "privilege": "USE_CATALOG",
    } in unmanaged
    assert ("manual-group", "SELECT") in world.uc.grants[_table("exposicao")]


async def test_a_full_pass_records_its_summary_and_a_scoped_one_does_not(world):
    full = await world.reconciler().run()
    await world.reconciler().run(Scope(world.product.id))
    assert world.requests.runs == [full]
    assert (full.started_at, full.finished_at) == (NOW, NOW)


async def test_without_databricks_nothing_happens(world):
    world.approve(user=world.ana, expires_at=NOW - timedelta(minutes=1))
    summary = await world.reconciler(grants=None).run()
    assert (summary.stopped, summary.stop_reason) == (
        True,
        "Databricks is not configured",
    )
    assert world.requests.runs == []
    assert world.requests.expired_at == []


def test_the_dependency_changes_no_grants_without_databricks():
    from backend.infra.unity_catalog_grants import UnityCatalogGrants
    from backend.interface.dependencies import get_reconcile_access

    repos = [object()] * 5
    assert get_reconcile_access(*repos, databricks=None)._grants is None
    with_client = get_reconcile_access(*repos, databricks=object())
    assert isinstance(with_client._grants, UnityCatalogGrants)


async def test_a_recorded_failure_without_a_table_is_not_read_as_one(world):
    """A reconcile that failed after a decision records an error with no table."""
    world.requests.states[(world.product.id, "exposicao", "", "", "ana@x.io")] = GrantState(
        world.product.id, "exposicao", "", "", "ana@x.io", "error", "Not applied yet"
    )
    read = []
    current = world.uc.current

    async def spy(securable):
        read.append(securable)
        return await current(securable)

    world.uc.current = spy
    summary = await world.reconciler().run(Scope(world.product.id, "exposicao"))
    assert all(s.full_name for s in read)
    assert summary.errors == 0
    # The pass replaced it with what it found per table.
    assert not [k for k in world.requests.states if k[3] == ""]


async def test_a_product_being_deleted_loses_every_grant_on_its_tables(world):
    world.approve(user=world.ana)
    await world.reconciler().run()
    assert ("olga@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    summary = await world.reconciler().run(Scope(world.product.id, gone=True))
    for table in ("exposicao", "limites"):
        assert not {p for p, _ in world.uc.grants[_table(table)]} & {"olga@x.io", "ana@x.io"}
    assert not {p for p, _ in world.uc.grants[_schema()]} & {"olga@x.io", "ana@x.io"}
    assert (summary.stopped, summary.removed) == (False, 6)


async def test_a_retired_principal_loses_its_grants_to_the_new_one(world):
    # ana's email changed from ana.old@x.io: Unity Catalog still holds the old one.
    for table in ("exposicao", "limites"):
        world.uc.grants[_table(table)] |= {("ana.old@x.io", "SELECT")}
    world.uc.grants[_schema()] |= {("ana.old@x.io", "USE_SCHEMA")}
    world.approve(user=world.ana)
    await world.reconciler().run(Scope(world.product.id), retired={"ana.old@x.io"})
    assert not any(p == "ana.old@x.io" for g in world.uc.grants.values() for p, _ in g)
    assert ("ana@x.io", "SELECT") in world.uc.grants[_table("exposicao")]


async def test_without_being_told_the_old_principal_is_left_alone(world):
    world.uc.grants[_table("exposicao")] |= {("ana.old@x.io", "SELECT")}
    world.approve(user=world.ana)
    summary = await world.reconciler().run(Scope(world.product.id))
    assert ("ana.old@x.io", "SELECT") in world.uc.grants[_table("exposicao")]
    assert summary.unmanaged


# --- tables a port names without the right to open them ------------------------------

SALARIES = Securable("table", "dev.folha_salarios.salarios")
SALARIES_SCHEMA = Securable("schema", "dev.folha_salarios")


def _salaries(world):
    """The port's contract names a table that Unity Catalog has; olga is a member
    of the port's domain, ana has an approved request."""
    world.write_to("folha_salarios")
    world.uc.grants |= {SALARIES: set(), SALARIES_SCHEMA: set()}
    world.approve(user=world.ana)


def _outcome(world, principal, env=""):
    row = world.requests.states.get(
        (world.product.id, "exposicao", env, "", principal)
    )
    return row and (row.result, row.detail)


def _unapproved(world):
    world.contracts.published = {}


def _another_domains_contract(world):
    world.contracts.published[(CONTRACT, "1.0.0")] = world.cobranca.id


def _contract_without_a_domain(world):
    world.contracts.published[(CONTRACT, "1.0.0")] = None


def _another_domains_product(world):
    world.product = world._product("1.0.0")
    world.write_to("cobranca_salarios")
    world.produce("Salarios", world.cobranca)
    world.uc.grants |= {
        Securable("table", "dev.cobranca_salarios.salarios"): set(),
        Securable("schema", "dev.cobranca_salarios"): set(),
    }


@pytest.mark.parametrize(
    ("given", "detail"),
    [
        (_unapproved, "The port's contract version is not approved, so it gives no access"),
        (
            _another_domains_contract,
            "The port's contract belongs to another domain, so it gives no access",
        ),
        (
            _contract_without_a_domain,
            "The port's contract belongs to another domain, so it gives no access",
        ),
        (
            _another_domains_product,
            "The port's contract names another domain's schema, so it gives no access",
        ),
    ],
)
async def test_a_contract_that_may_not_open_its_table_gives_no_one_access(
    world, given, detail
):
    _salaries(world)
    given(world)
    summary = await world.reconciler().run()
    assert (summary.added, world.uc.patches) == (0, [])
    for principal in ("olga@x.io", "ana@x.io"):
        assert _outcome(world, principal) == ("error", detail)


async def test_one_reason_per_person_when_environments_differ(world):
    _salaries(world)
    _unapproved(world)
    world.produce("Salarios", world.cobranca)
    servers = world.contracts.versions[(CONTRACT, "1.0.0")]["servers"]
    servers.append(servers[0] | {"environment": "pre", "schema": "cobranca_salarios"})
    await world.reconciler().run()
    assert _outcome(world, "ana@x.io")[0] == "error"


async def test_a_table_that_gives_no_access_is_not_read_nor_reported(world):
    _salaries(world)
    _unapproved(world)
    world.uc.grants[SALARIES] = {("folha-group", "SELECT")}
    summary = await world.reconciler().run()
    assert summary.unmanaged == {}
    assert not [s for s in world.requests.states.values() if "folha" in s.securable]


@pytest.mark.parametrize(
    ("catalog", "schema"),
    [("dev", "Cobranca_Salarios"), ("DEV", "cobranca_salarios"), ("dev", "`cobranca_salarios`")],
)
async def test_another_spelling_of_a_schema_is_the_same_schema(world, catalog, schema):
    world.produce("Salarios", world.cobranca)
    world.write_to(schema, catalog)
    table = f"{catalog}.{schema}.salarios"
    world.uc.grants |= {
        Securable("table", table): set(),
        Securable("schema", f"{catalog}.{schema}"): set(),
    }
    await world.reconciler().run()
    assert world.uc.patches == []


async def test_an_approved_contract_of_the_domain_opens_the_table_it_names(world):
    _salaries(world)
    await world.reconciler().run()
    assert world.uc.grants[SALARIES] == {("olga@x.io", "SELECT"), ("ana@x.io", "SELECT")}


async def test_an_approved_contract_opens_a_sibling_products_schema(world):
    _salaries(world)
    world.write_to("risco_limites")
    world.produce("Limites", world.risco)
    table = Securable("table", "dev.risco_limites.salarios")
    world.uc.grants |= {table: set(), Securable("schema", "dev.risco_limites"): set()}
    await world.reconciler().run()
    assert ("olga@x.io", "SELECT") in world.uc.grants[table]


@pytest.mark.parametrize("names_it", [True, False])
async def test_a_product_opens_what_it_writes_before_the_approval(world, names_it):
    """What the product's own repository writes is the domain's, whatever the
    state of the contract: in the domain's gold, or in the schema the product had to
    itself before domains had theirs."""
    table = _table("exposicao")
    if names_it:
        world.write_to("risco_exposicao")
        table = Securable("table", "dev.risco_exposicao.salarios")
        world.uc.grants |= {table: set(), Securable("schema", "dev.risco_exposicao"): set()}
    _unapproved(world)
    await world.reconciler().run()
    assert ("olga@x.io", "SELECT") in world.uc.grants[table]


async def test_without_a_repository_no_schema_is_the_products_own(world):
    """The names of the domain and the product alone could be another's too."""
    world.product.repo_url = None
    world.approve(user=world.ana)
    summary = await world.reconciler().run()
    assert (summary.added, world.uc.patches) == (0, [])
    for env in ("dev", "pre", "pro"):
        assert _outcome(world, "ana@x.io", env) == (
            "waiting_for_table",
            "The product has no repository yet",
        )


async def test_access_given_before_goes_when_the_contract_no_longer_opens_it(world):
    _salaries(world)
    await world.reconciler().run()
    _another_domains_contract(world)
    await world.reconciler().run(force=True)
    assert world.uc.grants[SALARIES] == set()
    assert world.uc.grants[SALARIES_SCHEMA] == set()


async def test_a_removal_that_failed_is_tried_again(world):
    """The table is no longer the port's: without its row no pass would read it."""
    _salaries(world)
    await world.reconciler().run()
    _another_domains_contract(world)
    world.uc.failing = {SALARIES}
    await world.reconciler().run(force=True)
    assert ("olga@x.io", "SELECT") in world.uc.grants[SALARIES]
    world.uc.failing = set()
    await world.reconciler().run(force=True)
    assert world.uc.grants[SALARIES] == set()
    assert not [s for s in world.requests.states.values() if s.securable == SALARIES.full_name]
