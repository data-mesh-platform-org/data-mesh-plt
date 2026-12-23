"""One role per domain membership: the migration that converts them, and what keeps
a domain's roles right, on a throwaway Postgres (TEST_DATABASE_URL). Unless it says
otherwise, each test runs in a rolled-back transaction."""

import asyncio
import uuid
from unittest.mock import AsyncMock

import asyncpg
import httpx
import pytest
from fastapi import HTTPException

from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.infra.postgres import get_db_connection
from backend.infra.repositories.domain_repository import PostgresDomainRepository
from backend.infra.repositories.user_repository import PostgresUserRepository
from backend.interface.dependencies import get_github_client, get_reconcile_access
from backend.interface.security import get_current_user
from backend.main import app
from backend.use_cases.domain.remove_member import RemoveDomainMemberUseCase
from tests.integration.odps_schema import (
    DATABASE_URL,
    DOMAIN_ROLES_SQL,
    before_domain_roles,
    requires_database,
    run_access_requests,
    run_domain_roles,
    with_domains,
    with_people,
)

pytestmark = requires_database


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def _person(conn, name, role="DATA_CONSUMER"):
    return await conn.fetchval(
        "INSERT INTO iam.users (name, email, role) VALUES ($1, $2, $3) RETURNING id",
        name,
        f"{name}@example.com",
        role,
    )


# --- the migration ----------------------------------------------------------------

# (platform role, registered owner, member role before or None) -> role after or None
CASES = [
    ("DATA_CONSUMER", True, None, "owner"),
    ("DATA_STEWARD", True, "member", "owner"),
    ("PLATFORM_ADMIN", True, None, "owner"),
    ("DATA_OWNER", False, "member", "owner"),
    ("DATA_STEWARD", False, "maintainer", "steward"),
    ("DATA_CONSUMER", False, "maintainer", "member"),
    ("PLATFORM_ADMIN", False, "member", "member"),
    ("DATA_OWNER", False, None, None),
]


async def _before(conn):
    """One domain and one person per case. Returns each domain with its person."""
    await before_domain_roles(conn)
    made = []
    for i, (platform_role, registered, member_role, _) in enumerate(CASES):
        person = await _person(conn, f"p{i}", platform_role)
        domain = await conn.fetchval(
            "INSERT INTO catalog.domains (name, owner_id) VALUES ($1, $2) RETURNING id",
            f"d{i}",
            person if registered else None,
        )
        if member_role:
            await conn.execute(
                "INSERT INTO catalog.domain_members (domain_id, user_id, role)"
                " VALUES ($1, $2, $3)",
                domain,
                person,
                member_role,
            )
        made.append((domain, person))
    return made


async def _roles(conn):
    rows = await conn.fetch("SELECT domain_id, user_id, role FROM catalog.domain_members")
    return {(r["domain_id"], r["user_id"]): r["role"] for r in rows}


async def _untouched(conn):
    return (
        await conn.fetch("SELECT id, role FROM iam.users ORDER BY name"),
        await conn.fetch("SELECT id, owner_id FROM catalog.domains ORDER BY name"),
    )


# `admin` runs the migrations where it owns the tables.
@pytest.mark.parametrize("runs_as", ["postgres", "admin"])
async def test_each_membership_gets_its_role_in_the_domain(conn, runs_as):
    made = await _before(conn)
    before = await _untouched(conn)
    if runs_as == "admin":
        await conn.execute("""
            ALTER SCHEMA catalog OWNER TO admin;
            ALTER SCHEMA iam OWNER TO admin;
            ALTER TABLE iam.users OWNER TO admin;
            ALTER TABLE catalog.domains OWNER TO admin;
            ALTER TABLE catalog.domain_members OWNER TO admin;
            SET LOCAL ROLE admin;
        """)
    await run_domain_roles(conn)
    assert await _roles(conn) == {
        key: after for key, (*_, after) in zip(made, CASES, strict=True) if after
    }
    assert await _untouched(conn) == before


async def test_the_old_role_is_refused(conn):
    [(domain, _), *_] = await _before(conn)
    await run_domain_roles(conn)
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO catalog.domain_members (domain_id, user_id, role)"
            " VALUES ($1, $2, 'maintainer')",
            domain,
            await _person(conn, "new"),
        )


def _rollback_sql() -> str:
    """The rollback as the migration's own comment states it."""
    text = DOMAIN_ROLES_SQL.read_text(encoding="utf-8")
    comment = text.split("-- ROLLBACK (run manually if needed):\n", 1)[1]
    lines = comment.split("-- ====", 1)[0].splitlines()
    return "\n".join(line.removeprefix("-- ") for line in lines)


async def test_the_rollback_finds_the_old_roles_only(conn):
    made = await _before(conn)
    await run_domain_roles(conn)
    await conn.execute(_rollback_sql())
    assert await _roles(conn) == {
        key: "member" if after == "member" else "maintainer"
        for key, (*_, after) in zip(made, CASES, strict=True)
        if after
    }
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute("UPDATE catalog.domain_members SET role = 'owner'")


async def test_the_conversion_runs_again_after_a_rollback(conn):
    await _before(conn)
    await run_domain_roles(conn)
    converted = await _roles(conn)
    await conn.execute(_rollback_sql())
    await run_domain_roles(conn)
    assert await _roles(conn) == converted


# --- a domain keeps its last Owner, through the API ----------------------------------

ONLY_OWNER = "This is the domain's only Owner. Name another one first."


class Api:
    """The real routes on this connection; the caller is an admin until `be`."""

    def __init__(self, conn, client):
        self.conn, self.client = conn, client
        self.caller = User(
            uuid.uuid4(), "root", Email("root@x.io"), role=UserRole.PLATFORM_ADMIN
        )

    def be(self, person):
        self.caller = User(person, "someone", Email("someone@x.io"))

    async def domain(self, **roles) -> str:
        """A domain whose members, by name, have these roles."""
        domain_id = (await self.post("/domains", {"name": "Risco"})).json()["id"]
        for name, role in roles.items():
            person = await _person(self.conn, name)
            setattr(self, name, person)
            await self.post(
                f"/domains/{domain_id}/members", {"user_id": str(person), "role": role}
            )
        return domain_id

    async def post(self, path, body):
        return await self.client.post(path, json=body)

    async def roles(self) -> dict[str, str]:
        """Each member's role in the only domain, as the list shows them."""
        [domain] = (await self.client.get("/domains")).json()
        return {m["username"]: m["role"] for m in domain["members"]}


@pytest.fixture
async def api(conn):
    await with_domains(conn)
    await run_access_requests(conn)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test/api/v1"
    ) as client:
        api = Api(conn, client)
        reconcile = AsyncMock()
        app.dependency_overrides |= {
            get_db_connection: lambda: conn,
            get_current_user: lambda: api.caller,
            get_github_client: lambda: None,
            get_reconcile_access: lambda: reconcile,
        }
        yield api
        app.dependency_overrides.clear()


async def _step_down(api, domain_id, person, role):
    member = f"/domains/{domain_id}/members/{person}"
    if role is None:
        return await api.client.delete(member)
    return await api.client.patch(member, json={"role": role})


@pytest.mark.parametrize("role", [None, "member", "steward"])
@pytest.mark.parametrize("as_owner", [True, False])
async def test_the_only_owner_stays(api, role, as_owner):
    domain_id = await api.domain(olga="owner", ana="steward")
    if as_owner:
        api.be(api.olga)
    response = await _step_down(api, domain_id, api.olga, role)
    assert (response.status_code, response.json()["detail"]) == (409, ONLY_OWNER)
    assert await api.roles() == {"olga": "owner", "ana": "steward"}


@pytest.mark.parametrize(("role", "status"), [(None, 204), ("member", 200)])
async def test_one_of_two_owners_leaves(api, role, status):
    domain_id = await api.domain(olga="owner", ana="owner")
    assert (await _step_down(api, domain_id, api.olga, role)).status_code == status
    left = {"olga": role} if role else {}
    assert await api.roles() == {"ana": "owner"} | left


async def test_removing_someone_who_is_not_a_member(api):
    domain_id = await api.domain(olga="owner")
    response = await _step_down(api, domain_id, uuid.uuid4(), None)
    assert response.status_code == 204
    assert await api.roles() == {"olga": "owner"}


async def test_the_owner_named_at_creation_is_a_member(api):
    olga = await _person(api.conn, "olga")
    response = await api.post("/domains", {"name": "Risco", "owner_id": str(olga)})
    assert response.status_code == 201
    assert await api.roles() == {"olga": "owner"}


async def test_a_domain_is_not_created_for_an_unknown_owner(api):
    response = await api.post(
        "/domains", {"name": "Risco", "owner_id": str(uuid.uuid4())}
    )
    assert (response.status_code, response.json()["detail"]) == (404, "User not found")
    assert (await api.client.get("/domains")).json() == []


async def test_editing_a_domain_names_no_owner(api):
    domain_id = await api.domain(olga="owner")
    ana = await _person(api.conn, "ana")
    response = await api.client.put(
        f"/domains/{domain_id}", json={"description": "Credit", "owner_id": str(ana)}
    )
    assert (response.status_code, response.json()["description"]) == (200, "Credit")
    assert await api.roles() == {"olga": "owner"}


async def test_the_only_owners_account_can_be_deleted(api):
    """The domain is left with no Owner; an admin still names one."""
    domain_id = await api.domain(olga="owner", ana="steward")
    assert (await api.client.delete(f"/users/{api.olga}")).status_code == 204
    assert await api.roles() == {"ana": "steward"}
    assert (await _step_down(api, domain_id, api.ana, "owner")).status_code == 200
    assert await api.roles() == {"ana": "owner"}


async def test_a_contract_is_not_published_around_its_domains_owner(api):
    """Steward here and Owner there: approving it there does not bring it back
    published."""
    here = await api.domain(rui="steward")
    there = (await api.post("/domains", {"name": "Vendas"})).json()["id"]
    await api.post(
        f"/domains/{there}/members", {"user_id": str(api.rui), "role": "owner"}
    )
    api.be(api.rui)
    created = await api.post(
        "/data-contracts",
        {"title": "Limites", "owner": "rui", "domain_id": here, "tier": 4}
        | {"models": {"fields": []}, "servicelevels": {"properties": []}},
    )
    assert created.status_code == 201, created.text
    contract = f"/data-contracts/{created.json()['id']}"

    async def move(domain_id, version):
        body = {"domain_id": domain_id, "version": version}
        return (await api.client.put(contract, json=body)).status_code

    async def become(status):
        return (await api.post(f"{contract}/status", {"status": status})).status_code

    assert await become("in_review") == 200
    assert await become("active") == 403
    assert await become("draft") == 200
    assert await move(there, "1.0.0") == 200
    assert await become("in_review") == 200
    assert await become("active") == 200
    # A published contract changes only under a new version.
    assert await move(here, "2.0.0") == 403
    assert (await api.client.get(contract)).json()["domain"] == "Vendas"


async def test_a_persons_domains_carry_their_role_in_each(api):
    await api.domain(olga="owner", ana="steward")
    api.be(api.ana)
    [domain] = (await api.client.get(f"/users/{api.ana}/domains")).json()
    assert (domain["name"], domain["role"]) == ("Risco", "steward")


# --- the platform role -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "given", "left"),
    [
        # Going back to the version before domain roles finds what it stored.
        ("DATA_STEWARD", UserRole.USER, "DATA_STEWARD"),
        ("DATA_OWNER", UserRole.USER, "DATA_OWNER"),
        ("PLATFORM_ADMIN", UserRole.USER, "DATA_CONSUMER"),
        ("DATA_STEWARD", UserRole.PLATFORM_ADMIN, "PLATFORM_ADMIN"),
    ],
)
async def test_what_giving_a_platform_role_stores(conn, stored, given, left):
    await with_people(conn)
    ana = await _person(conn, "ana", stored)
    user = await PostgresUserRepository(conn).assign_role(ana, given)
    assert user.role is given
    role = await conn.fetchval("SELECT role FROM iam.users WHERE id = $1", ana)
    assert role == left


@pytest.mark.parametrize("stored", ["DATA_OWNER", "DATA_STEWARD", "DATA_CONSUMER"])
async def test_every_stored_role_but_admin_reads_as_user(conn, stored):
    await with_people(conn)
    ana = await _person(conn, "ana", stored)
    users = PostgresUserRepository(conn)
    read = [
        await users.get_by_id(ana),
        await users.get_by_email("ana@example.com"),
        *await users.list(),
        await users.update(ana, "Ana", None),
    ]
    assert [u.role for u in read] == [UserRole.USER] * 4


# --- two Owners at once ---------------------------------------------------------------


@pytest.fixture
async def connect():
    """Connections to a database of its own: one transaction sees another's rows only
    after a commit, and what is committed here is dropped with it."""
    name = f"domain_roles_{uuid.uuid4().hex}"
    server = await asyncpg.connect(DATABASE_URL)
    await server.execute(f"CREATE DATABASE {name}")
    opened = []

    async def connect():
        opened.append(await asyncpg.connect(DATABASE_URL, database=name))
        return opened[-1]

    try:
        yield connect
    finally:
        for conn in opened:
            await conn.close()
        await server.execute(f"DROP DATABASE {name} WITH (FORCE)")
        await server.close()


async def _waits_for_a_lock(watcher, conn):
    async with asyncio.timeout(10):
        while not await watcher.fetchval(
            "SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = $1",
            conn.get_server_pid(),
        ):
            await asyncio.sleep(0.01)


async def test_two_owners_leaving_at_once_leave_one(connect):
    first, second, watcher = [await connect() for _ in range(3)]
    await with_domains(watcher)
    domain = await PostgresDomainRepository(watcher).create("Risco", "", None)
    olga, ana = [await _person(watcher, name) for name in ("olga", "ana")]
    for person in (olga, ana):
        await PostgresDomainRepository(watcher).add_member(
            domain.id, person, DomainRole.OWNER
        )

    def leave(conn, person):
        use_case = RemoveDomainMemberUseCase(PostgresDomainRepository(conn))
        return use_case.execute(domain.id, person)

    held = first.transaction()
    await held.start()
    await leave(first, olga)
    leaving = asyncio.create_task(leave(second, ana))
    await _waits_for_a_lock(watcher, second)
    await held.commit()
    with pytest.raises(HTTPException) as refused:
        await leaving
    assert (refused.value.status_code, refused.value.detail) == (409, ONLY_OWNER)
    left = await PostgresDomainRepository(watcher).get_by_id(domain.id)
    assert [(m.user_id, m.role) for m in left.members] == [(ana, DomainRole.OWNER)]
