"""The access request repository's SQL, on a throwaway Postgres (TEST_DATABASE_URL).

Each test runs in a rolled-back transaction, except the concurrency test: two
connections only see each other's rows once committed, so it builds its own
database and drops it afterwards.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from backend.domain.entities.access_request import GrantState, RunSummary
from backend.infra.repositories.access_request_repository import (
    LiveRequestExists,
    PostgresAccessRequestRepository,
)
from tests.integration.odps_schema import (
    DATABASE_URL,
    requires_database,
    with_access_requests,
)

pytestmark = requires_database

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


@pytest.fixture
async def db():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await with_access_requests(conn)
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


@pytest.fixture
def repo(db):
    return PostgresAccessRequestRepository(db)


class _World:
    """Risco produces Exposicao; ana and the domain Cobranca consume it."""

    def __init__(self, db):
        self.db = db

    async def build(self):
        db = self.db
        self.risco = await db.fetchval(
            "INSERT INTO catalog.domains (name) VALUES ('Risco') RETURNING id"
        )
        self.cobranca = await db.fetchval(
            "INSERT INTO catalog.domains (name) VALUES ('Cobranca') RETURNING id"
        )
        self.product = await db.fetchval(
            "INSERT INTO catalog.data_products (name, domain_id)"
            " VALUES ('Exposicao', $1) RETURNING id",
            self.risco,
        )
        self.ana = await self.user("ana")
        self.owner = await self.user("olga")
        self.contract = uuid.uuid4()
        return self

    async def user(self, name):
        return await self.db.fetchval(
            "INSERT INTO iam.users (name, email) VALUES ($1, $2) RETURNING id",
            name,
            f"{name}@x.io",
        )

    def fields(self, **kwargs):
        return {
            "product_id": self.product,
            "port_name": "exposicao",
            "contract_id": self.contract,
            "grantee_user_id": self.ana,
            "requested_by": self.ana,
            "reason": "reporting",
        } | kwargs


@pytest.fixture
async def world(db):
    return await _World(db).build()


async def test_create_then_get_with_its_labels(repo, world):
    created = await repo.create(**world.fields(terms_version="1.2.0"))
    assert (created.status, created.role, created.terms_version) == (
        "pending",
        "read",
        "1.2.0",
    )
    view = await repo.get(created.id)
    assert view.id == created.id
    assert (
        view.product_name,
        view.producing_domain_id,
        view.grantee_label,
        view.requested_by_name,
        view.decided_by_name,
    ) == ("Exposicao", world.risco, "ana", "ana", "")


async def test_a_domain_grantee_is_labelled_with_the_domains_name(repo, world):
    created = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    assert (await repo.get(created.id)).grantee_label == "Cobranca"


async def test_an_unknown_request_is_none(repo, world):
    assert await repo.get(uuid.uuid4()) is None


async def test_a_live_duplicate_is_refused(repo, world):
    await repo.create(**world.fields())
    with pytest.raises(LiveRequestExists):
        await repo.create(**world.fields())


async def test_approving_sets_the_decision(repo, world):
    created = await repo.create(**world.fields())
    until = NOW + timedelta(days=90)
    approved = await repo.transition(
        created.id, "pending", "approved", world.owner, expires_at=until
    )
    assert (approved.status, approved.decided_by, approved.expires_at) == (
        "approved",
        world.owner,
        until,
    )
    assert approved.decided_at is not None
    assert (await repo.get(created.id)).decided_by_name == "olga"


async def test_a_transition_from_another_status_changes_nothing(repo, world):
    created = await repo.create(**world.fields())
    assert await repo.transition(created.id, "approved", "revoked", world.owner) is None
    assert (await repo.get(created.id)).status == "pending"


async def test_rejecting_keeps_the_note(repo, world):
    created = await repo.create(**world.fields())
    rejected = await repo.transition(
        created.id, "pending", "rejected", world.owner, note="No business need"
    )
    assert (rejected.status, rejected.decision_note) == ("rejected", "No business need")


async def test_approving_a_renewal_expires_the_access_it_renews(repo, world):
    first = await repo.create(**world.fields())
    await repo.transition(first.id, "pending", "approved", world.owner)
    renewal = await repo.create(**world.fields(renews_id=first.id))
    await repo.transition(renewal.id, "pending", "approved", world.owner)
    assert (await repo.get(first.id)).status == "expired"
    assert (await repo.get(renewal.id)).status == "approved"


async def test_expire_due_returns_the_ports_it_expired(repo, world):
    due = await repo.create(**world.fields())
    await repo.transition(
        due.id, "pending", "approved", world.owner, expires_at=NOW - timedelta(hours=1)
    )
    later = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    await repo.transition(
        later.id, "pending", "approved", world.owner, expires_at=NOW + timedelta(days=1)
    )
    assert await repo.expire_due(NOW) == [(world.product, "exposicao")]
    assert (await repo.get(due.id)).status == "expired"
    assert (await repo.get(later.id)).status == "approved"


async def test_ended_is_what_was_approved_and_is_no_longer(repo, world):
    async def request(*statuses, **fields):
        made = await repo.create(**world.fields(**fields))
        for frm, to in zip(("pending", *statuses), statuses):
            await repo.transition(made.id, frm, to, world.owner)
        return made.id

    expired = await request("approved", "expired")
    revoked = await request("approved", "revoked", port_name="alerta")
    await request("rejected", port_name="limites")
    await request("cancelled", port_name="limites")
    await request("approved", grantee_user_id=None, grantee_domain_id=world.cobranca)
    assert {r.id for r in await repo.ended()} == {expired, revoked}
    # Asking again does not bring the access back.
    await request()
    assert {r.id for r in await repo.ended()} == {expired, revoked}


async def test_an_access_approved_again_has_not_ended(repo, world):
    """Its renewal, or a new request, of the same grantee for the same port."""
    first = await repo.create(**world.fields())
    await repo.transition(first.id, "pending", "approved", world.owner)
    renewal = await repo.create(**world.fields(renews_id=first.id))
    await repo.transition(renewal.id, "pending", "approved", world.owner)
    assert (await repo.get(first.id)).status == "expired"
    assert await repo.ended() == []


async def test_an_access_ended_for_a_domain_whatever_a_person_still_has(repo, world):
    domain = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    await repo.transition(domain.id, "pending", "approved", world.owner)
    await repo.transition(domain.id, "approved", "revoked", world.owner)
    person = await repo.create(**world.fields())
    await repo.transition(person.id, "pending", "approved", world.owner)
    assert [r.id for r in await repo.ended()] == [domain.id]


async def test_revoke_for_a_user_cancels_pending_and_revokes_approved(repo, world):
    approved = await repo.create(**world.fields())
    await repo.transition(approved.id, "pending", "approved", world.owner)
    pending = await repo.create(**world.fields(port_name="alerta"))
    other = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    pairs = await repo.revoke_for(user_id=world.ana, reason="User removed")
    assert sorted(pairs) == sorted(
        [(world.product, "exposicao"), (world.product, "alerta")]
    )
    revoked, cancelled = await repo.get(approved.id), await repo.get(pending.id)
    assert (revoked.status, revoked.decided_by, revoked.decision_note) == (
        "revoked",
        None,
        "User removed",
    )
    assert cancelled.status == "cancelled"
    assert (await repo.get(other.id)).status == "pending"


async def test_revoke_for_a_domain_and_for_a_port(repo, world):
    for_domain = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    on_alerta = await repo.create(**world.fields(port_name="alerta"))
    await repo.revoke_for(domain_id=world.cobranca, reason="Domain removed")
    await repo.revoke_for(product_port=(world.product, "alerta"), reason="Port removed")
    assert (await repo.get(for_domain.id)).status == "cancelled"
    assert (await repo.get(on_alerta.id)).status == "cancelled"


async def test_revoke_for_needs_exactly_one_basis(repo, world):
    with pytest.raises(ValueError):
        await repo.revoke_for(reason="nothing")
    with pytest.raises(ValueError):
        await repo.revoke_for(user_id=world.ana, domain_id=world.cobranca, reason="x")


async def test_the_lists(repo, world):
    mine = await repo.create(**world.fields())
    for_domain = await repo.create(
        **world.fields(
            grantee_user_id=None,
            grantee_domain_id=world.cobranca,
            requested_by=world.owner,
        )
    )
    await repo.transition(for_domain.id, "pending", "approved", world.owner)
    inbox = await repo.list_pending_for_domains([world.risco])
    assert [r.id for r in inbox] == [mine.id]
    assert await repo.list_pending_for_domains([world.cobranca]) == []
    assert await repo.list_pending_for_domains([]) == []
    assert {r.id for r in await repo.list_for_user(world.ana, [])} == {mine.id}
    assert {r.id for r in await repo.list_for_user(world.ana, [world.cobranca])} == {
        mine.id,
        for_domain.id,
    }
    assert {r.id for r in await repo.list_for_product(world.product)} == {
        mine.id,
        for_domain.id,
    }
    assert [r.id for r in await repo.approved()] == [for_domain.id]
    assert [r.id for r in await repo.approved([world.product])] == [for_domain.id]
    assert await repo.approved([uuid.uuid4()]) == []


async def test_access_summary(repo, world):
    approved = await repo.create(**world.fields())
    await repo.transition(approved.id, "pending", "approved", world.owner)
    await repo.create(
        **world.fields(
            port_name="alerta",
            grantee_user_id=None,
            grantee_domain_id=world.cobranca,
        )
    )
    await repo.create(**world.fields(port_name="outro", grantee_user_id=world.owner))
    summary = await repo.access_summary(world.ana, [world.cobranca], [world.product])
    assert summary == {
        (world.product, "exposicao"): "approved",
        (world.product, "alerta"): "pending",
    }
    assert await repo.access_summary(None, [world.cobranca], [world.product]) == {
        (world.product, "alerta"): "pending"
    }


async def test_approved_wins_over_pending_in_the_summary(repo, world):
    approved = await repo.create(**world.fields())
    await repo.transition(approved.id, "pending", "approved", world.owner)
    await repo.create(**world.fields(renews_id=approved.id))
    summary = await repo.access_summary(world.ana, [], [world.product])
    assert summary == {(world.product, "exposicao"): "approved"}


async def test_domain_access_is_per_domain(repo, world):
    approved = await repo.create(
        **world.fields(grantee_user_id=None, grantee_domain_id=world.cobranca)
    )
    await repo.transition(approved.id, "pending", "approved", world.owner)
    await repo.create(**world.fields(port_name="alerta"))
    found = await repo.domain_access([world.cobranca, world.risco], [world.product])
    assert found == {(world.cobranca, world.product, "exposicao"): "approved"}
    assert await repo.domain_access([], [world.product]) == {}


def _state(world, principal, result, securable="dev.risco_exposicao.t"):
    return GrantState(
        world.product, "exposicao", "dev", securable, principal, result, "", NOW
    )


async def test_record_states_upserts(repo, world):
    await repo.record_states([_state(world, "ana@x.io", "waiting_for_table")])
    await repo.record_states([_state(world, "ana@x.io", "applied")])
    states = await repo.states_for_product(world.product)
    assert [(s.principal, s.result) for s in states] == [("ana@x.io", "applied")]


async def test_record_states_replaces_the_ports_it_names(repo, world):
    await repo.record_states(
        [_state(world, "ana@x.io", "applied"), _state(world, "bob@x.io", "applied")]
    )
    await repo.record_states(
        [_state(world, "ana@x.io", "applied")], ports=[(world.product, "exposicao")]
    )
    states = await repo.states_for_product(world.product)
    assert [s.principal for s in states] == ["ana@x.io"]


async def test_a_run_round_trips(repo, world):
    assert await repo.latest_run() is None
    older = RunSummary(started_at=NOW - timedelta(hours=1), finished_at=NOW)
    await repo.record_run(older)
    summary = RunSummary(
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=3),
        dry_run=False,
        forced=True,
        stopped=False,
        added=2,
        removed=1,
        waiting=1,
        errors=0,
        unmanaged={
            str(world.product): [
                {"securable": "dev.s.t", "principal": "x", "privilege": "SELECT"}
            ]
        },
        changes=[{"action": "add"}],
    )
    await repo.record_run(summary)
    latest = await repo.latest_run()
    assert latest == RunSummary(**{**summary.__dict__, "changes": []})


# --- concurrency, on committed rows ----------------------------------------------


def _database_url(name: str) -> str:
    parts = urlsplit(DATABASE_URL)
    return urlunsplit(parts._replace(path=f"/{name}"))


@pytest.fixture
async def scratch_database():
    name = f"access_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(DATABASE_URL)
    await admin.execute(f'CREATE DATABASE "{name}"')
    try:
        setup = await asyncpg.connect(_database_url(name))
        await with_access_requests(setup)
        await setup.close()
        yield _database_url(name)
    finally:
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


async def test_two_deciders_approve_at_once_and_one_wins(scratch_database):
    one = await asyncpg.connect(scratch_database)
    two = await asyncpg.connect(scratch_database)
    try:
        world = await _World(one).build()
        created = await PostgresAccessRequestRepository(one).create(**world.fields())
        results = await asyncio.gather(
            PostgresAccessRequestRepository(one).transition(
                created.id, "pending", "approved", world.owner
            ),
            PostgresAccessRequestRepository(two).transition(
                created.id, "pending", "approved", world.owner
            ),
        )
        assert sum(r is not None for r in results) == 1
    finally:
        await one.close()
        await two.close()
