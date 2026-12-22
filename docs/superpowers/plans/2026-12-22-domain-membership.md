# Domain Membership Implementation Plan

**Status:** In review — PR #78 (`fix/domain-members`), open against `develop`. What changed on the way is under [Changes during execution](#changes-during-execution).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A domain shows each member exactly once, and adding, changing or removing a member does what the screen says, for the people allowed to do it.

**Architecture:** The duplication is in one read query, so Task 1 fixes it there and nowhere else. Tasks 2 and 3 make the API answer clearly and give the API and the screen one permission rule. Task 4 moves the member list out of `DomainPanel` into its own component, with role change and a confirmation before removing.

**Tech Stack:** FastAPI + Pydantic v2, asyncpg, pytest; React 18 + TypeScript, TanStack Query, Vitest + Testing Library.

**Spec:** none separate; the findings and decisions below are the design.

## What is wrong today

Each line was reproduced on 2026-12-22, on a throwaway Postgres or in a throwaway component test.

| # | Finding | Evidence |
|---|---|---|
| 1 | Each member is returned once **per contract** of the domain | `_RICH_SELECT` joins `domain_members` and `data_contracts` in the same `GROUP BY`. 2 members: 1 contract → 2 rows, 2 → 4, 3 → 6. The contract count uses `COUNT(DISTINCT)`, which hid it |
| 2 | A removed member **stays on screen**, and members of one domain show up in the next one opened | The rows repeat their React key (`user_id`). After removing `ana`: "Members (2)" above `ana, bia, bia, bia`. Follows from 1 |
| 3 | Adding someone who is already a member silently changes their role | `ON CONFLICT DO UPDATE`: re-adding a maintainer as member demotes them, with a `201` |
| 4 | An unknown user or role answers `500` | Foreign key and `CHECK` errors reach the client |
| 5 | The screen and the API disagree on who manages members | The registered owner sees "Add" and gets `403`. A Data Owner member may add through the API and sees no button |
| 6 | The registered owner cannot be made a member | The picker hides them. Without the membership they do not read the domain's tables |
| 7 | Removing takes one click and hides failures; changing a role has no screen | `useUpdateDomainMember` exists and nothing calls it |

**Not affected:** the stored data (the primary key is `(domain_id, user_id)`) and the Unity Catalog grants (the reconcile keeps one need per principal and table). So there is **no migration and no cleanup**.

## Decisions

- **Fix the query, not the symptom.** Members and the contract count become subqueries of their own. `json_agg(DISTINCT ...)` would also pass, but keeps multiplying the rows inside the database and loses the order by name. Deduplicating in Python or React would leave the API wrong.
- **Adding an existing member answers `409`** and changes nothing. The role changes only through `PATCH`.
- **Who manages members:** a platform admin; the domain's registered owner; a Data Owner who is a member of the domain. This is what the screen and the API each promise today, joined.
- **Editing the domain's name and description** keeps its rule: admin or registered owner.
- **Out of scope:** adding several people at once, making the owner a member automatically, reconciling Unity Catalog in the background, emails in the domain's member list.

## Global Constraints

- "Member" means a row in `catalog.domain_members`. Roles: `maintainer`, `member`.
- Messages, verbatim:
  - `409`: `This person is already a member of this domain`
  - `404`: `User not found`, `Domain not found`
  - `403`: `Only the domain's owner, its Data Owner members or a platform admin can change its members`
- UI copy is in English, like the rest of the UI.
- Code comments explain the reason; they never cite this plan or its finding numbers.
- Branch `fix/domain-members` from `develop`, in the main checkout. The working tree has unrelated pending changes (`github_client.py`, its test, the domain identities spec, the Terraform README): stage files by name, never `git add -A`.
- PR #76 also edited `routers/domains.py` (create and update) and its test. The member endpoints do not overlap; check the merge with `origin/develop` before opening the PR.
- `git commit` needs `.venv\Scripts` on `PATH` (pre-commit). No attribution trailers.
- Integration tests need `TEST_DATABASE_URL` on a throwaway Postgres, never the compose `db`. Without it they are **skipped**, which is not a pass:
  ```bash
  docker run -d --rm --name dmplt-test-pg -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:55439:5432 postgres:16.1
  export TEST_DATABASE_URL=postgres://postgres@127.0.0.1:55439/postgres
  ```

## Review Focus

1. **Two people with the same name:** `iam.users.name` is not unique. Both are listed (Task 1), and the picker tells them apart by email (Task 4).
2. **A stale page:** someone else already added the person. The answer is `409`, the role is untouched (Task 2), and the list refreshes (Task 4).
3. **A domain with contracts and no members:** an empty list, not a null member (Task 1).
4. **The API is down while removing:** the dialog stays open with the error, and the person stays listed (Task 4).
5. **An error from the last attempt:** gone when the Add dialog opens again (Task 4).

---

### Task 1: Read each member once

Fixes findings 1 and 2, and can be released alone.

**Files:**
- Modify: `backend/infra/repositories/domain_repository.py` (`_RICH_SELECT`, `list`, `_get_rich`)
- Create: `tests/integration/test_domain_repository_members.py`

**Interfaces:**
- Produces: `IDomainRepository.get_by_id` and `.list` unchanged in signature. `Domain.members` holds one entry per person, ordered by name, then by id.

- [ ] **Step 1: Write the failing tests**

```python
"""Each member of a domain is read once, on a throwaway Postgres
(TEST_DATABASE_URL). Each test runs in a rolled-back transaction."""

import asyncpg
import pytest

from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import DATABASE_URL, requires_database, with_people

pytestmark = requires_database


@pytest.fixture
async def repo():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await with_people(conn)
        yield PostgresDomainRepository(conn)
    finally:
        await tx.rollback()
        await conn.close()


async def _person(repo, name, email):
    return await repo.db.fetchval(
        "INSERT INTO iam.users (name, email) VALUES ($1, $2) RETURNING id;", name, email
    )


async def _contracts(repo, domain_id, n):
    for i in range(n):
        await repo.db.execute(
            "INSERT INTO catalog.data_contracts (title, domain_id) VALUES ($1, $2);",
            f"c{i}",
            domain_id,
        )


# One contract hides the problem: it takes two to repeat a member.
@pytest.mark.parametrize("contracts", [0, 1, 3])
async def test_each_member_is_read_once_whatever_the_contracts(repo, contracts):
    domain = await repo.create("Risco", "", None)
    ana = await _person(repo, "ana", "ana@example.com")
    bia = await _person(repo, "bia", "bia@example.com")
    await repo.add_member(domain.id, ana, "maintainer")
    await repo.add_member(domain.id, bia, "member")
    await _contracts(repo, domain.id, contracts)
    for read in (await repo.get_by_id(domain.id), (await repo.list())[0]):
        assert [(m.user_id, m.role) for m in read.members] == [
            (ana, "maintainer"),
            (bia, "member"),
        ]
        assert read.contract_count == contracts


async def test_two_people_with_the_same_name_are_both_members(repo):
    domain = await repo.create("Risco", "", None)
    people = {await _person(repo, "ana", f"ana{i}@example.com") for i in (1, 2)}
    for person in people:
        await repo.add_member(domain.id, person, "member")
    await _contracts(repo, domain.id, 2)
    members = (await repo.get_by_id(domain.id)).members
    assert len(members) == 2
    assert {m.user_id for m in members} == people


async def test_a_domain_without_members_reads_an_empty_list(repo):
    domain = await repo.create("Risco", "", None)
    await _contracts(repo, domain.id, 2)
    assert (await repo.get_by_id(domain.id)).members == []
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `uv run pytest tests/integration/test_domain_repository_members.py -v`
Expected: `2 failed, 3 passed`. The failures are `[3]` and `same_name`, with repeated members. `5 skipped` means `TEST_DATABASE_URL` is missing.

- [ ] **Step 3: Replace the joins in `_RICH_SELECT`** (this query was run against the tests above: 5 passed)

```sql
SELECT
    d.id, d.name, d.description, d.owner_id,
    COALESCE(ou.name, '') AS owner_username,
    d.created_at, d.updated_at, d.databricks_identity, d.identity_requested_at,
    (
        SELECT COUNT(*)::int FROM catalog.data_contracts dc
        WHERE dc.domain_id = d.id
    ) AS contract_count,
    (
        SELECT COALESCE(
            json_agg(
                json_build_object(
                    'user_id', dm.user_id, 'username', mu.name, 'role', dm.role
                )
                ORDER BY mu.name, dm.user_id
            ),
            '[]'::json
        )
        FROM catalog.domain_members dm
        JOIN iam.users mu ON mu.id = dm.user_id
        WHERE dm.domain_id = d.id
    ) AS members
FROM catalog.domains d
LEFT JOIN iam.users ou ON ou.id = d.owner_id
```

Delete the `GROUP BY` text from `list` (keep `ORDER BY d.name`) and from `_get_rich` (keep `WHERE d.id = $1`). Add a comment above the query saying why members and contracts are never joined together: each member would repeat once per contract.

- [ ] **Step 4: Run the tests to make sure they pass**

Run: `uv run pytest tests/integration/test_domain_repository_members.py tests/integration/test_domain_repository_identity.py tests/unit -q`
Expected: all pass, 0 skipped in the two integration files.

- [ ] **Step 5: Check it on the local app**

Run `docker compose up -d --build backend` and open Domains. The domain with 2 members and 2 contracts shows "Members (2)" (4 today).

- [ ] **Step 6: Commit** `fix(domains): list each member once, whatever the domain's contracts`

---

### Task 2: Answer clearly when adding a member

Fixes findings 3 and 4.

**Files:**
- Modify: `backend/domain/interfaces/domain_repository.py`, `backend/infra/repositories/domain_repository.py`, `backend/use_cases/domain/add_member.py`, `backend/interface/schemas/domain.py`
- Test: `tests/integration/test_domain_repository_members.py`, `tests/unit/use_cases/domain/test_domain_membership.py`, `tests/unit/interface/test_domains_router.py`

**Interfaces:**
- Produces, in `backend/domain/interfaces/domain_repository.py`: `class AlreadyMember(Exception)` and `class UnknownUser(Exception)`, next to the interface as `LiveRequestExists` is.
- Produces: `add_member(domain_id, user_id, role) -> DomainMember` keeps its signature. It raises `AlreadyMember` or `UnknownUser`, and never changes an existing row.
- Produces, in the schemas: `MemberRole = Literal["maintainer", "member"]`, used by `DomainAddMemberModel.role` (default `"member"`) and `DomainUpdateMemberModel.role`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/integration/test_domain_repository_members.py
async def test_adding_a_member_again_is_refused_and_keeps_the_role(repo):
    domain = await repo.create("Risco", "", None)
    ana = await _person(repo, "ana", "ana@example.com")
    await repo.add_member(domain.id, ana, "maintainer")
    with pytest.raises(AlreadyMember):
        await repo.add_member(domain.id, ana, "member")
    assert [m.role for m in (await repo.get_by_id(domain.id)).members] == ["maintainer"]


async def test_adding_an_unknown_user_is_refused(repo):
    domain = await repo.create("Risco", "", None)
    with pytest.raises(UnknownUser):
        await repo.add_member(domain.id, uuid.uuid4(), "member")


# tests/unit/use_cases/domain/test_domain_membership.py
@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (AlreadyMember(), 409, "This person is already a member of this domain"),
        (UnknownUser(), 404, "User not found"),
    ],
)
async def test_add_member_says_why_it_was_refused(error, status, detail):
    repo = AsyncMock()
    repo.get_by_id.return_value = object()
    repo.add_member.side_effect = error
    with pytest.raises(HTTPException) as exc:
        await AddDomainMemberUseCase(repo).execute(uuid.uuid4(), uuid.uuid4())
    assert (exc.value.status_code, exc.value.detail) == (status, detail)


# tests/unit/interface/test_domains_router.py
@pytest.mark.parametrize("verb", ["post", "patch"])
def test_an_unknown_member_role_is_422(admin_client, verb):
    path = f"/api/v1/domains/{DOMAIN_ID}/members"
    body = {"role": "boss"}
    if verb == "post":
        body["user_id"] = str(USER_ID)
    else:
        path += f"/{USER_ID}"
    assert getattr(admin_client, verb)(path, json=body).status_code == 422
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `uv run pytest tests/integration/test_domain_repository_members.py tests/unit/use_cases/domain tests/unit/interface/test_domains_router.py -q`
Expected: import errors for `AlreadyMember` and `UnknownUser`; the role test fails with another status.

- [ ] **Step 3: Implement**

- **Repository:** `INSERT ... ON CONFLICT (domain_id, user_id) DO NOTHING RETURNING role`. No row back raises `AlreadyMember`. `asyncpg.ForeignKeyViolationError` raises `UnknownUser` (the use case has already checked the domain).
- **Use case:** translate both into the `HTTPException`s of the test.

- [ ] **Step 4: Run the same command.** Expected: all pass, 0 skipped.

- [ ] **Step 5: Commit** `fix(domains): refuse adding a member twice or an unknown user`

---

### Task 3: One rule for who manages members

Fixes finding 5.

**Files:**
- Modify: `backend/interface/permissions.py`, `backend/interface/routers/domains.py` (the three member endpoints), `frontend/src/lib/domains.ts`, `frontend/src/pages/Domains/index.tsx`, `frontend/src/pages/Domains/DomainPanel.tsx`
- Test: `tests/unit/interface/test_permissions.py`, `tests/unit/interface/test_domains_router.py`, `frontend/src/lib/domains.test.ts`

**Interfaces:**
- Produces, in `permissions.py`: `def may_manage_members(user: User, domain: Domain) -> bool`, pure.
- Produces, in `routers/domains.py`: `async def _member_manager(domain_id, current_user, repo) -> User`, a dependency that replaces `_admin_or_owner` and the three repeated `is_domain_member` blocks. An admin passes without loading the domain. Otherwise: unknown domain `404`, refused `403`.
- Produces, in `lib/domains.ts`: `managesMembers(domain: DomainWithMembers, user: Pick<User, 'id' | 'role'> | null): boolean`, the same rule.
- Produces: `DomainPanel` gains the prop `canManageMembers: boolean`. It decides Add and Remove; `access` still decides "Edit Domain Info".

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/interface/test_permissions.py
@pytest.mark.parametrize(
    ("role", "owns", "member", "allowed"),
    [
        (UserRole.PLATFORM_ADMIN, False, False, True),
        (UserRole.DATA_CONSUMER, True, False, True),
        (UserRole.DATA_OWNER, False, True, True),
        (UserRole.DATA_OWNER, False, False, False),
        (UserRole.DATA_STEWARD, False, True, False),
        (UserRole.DATA_CONSUMER, False, True, False),
    ],
)
def test_who_may_manage_a_domains_members(role, owns, member, allowed):
    user = _make_user(role)
    domain = Domain(
        id=uuid.uuid4(),
        name="Risco",
        owner_id=user.id if owns else uuid.uuid4(),
        members=[DomainMember(user.id, "alice", "member")] if member else [],
    )
    assert may_manage_members(user, domain) is allowed
```

In `test_domains_router.py`, over `post`, `patch` and `delete`, as a `DATA_CONSUMER`:
- `test_only_managers_change_members`: neither owner nor member → `403` with the verbatim detail, and the use case is not awaited.
- `test_the_registered_owner_changes_members`: `owner_id` is the caller → `201`, `200`, `204`.
- `test_changing_members_of_an_unknown_domain_is_404`: the repository returns `None` → `404`, `Domain not found`.

In `domains.test.ts`, `describe('managesMembers')`: the same six rows, plus `null` user → `false`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `uv run pytest tests/unit/interface -q` and, in `frontend/`, `npx vitest run src/lib/domains.test.ts`
Expected: `may_manage_members` and `managesMembers` do not exist.

- [ ] **Step 3: Implement the interfaces above.** Remove the imports left unused in `routers/domains.py`. `is_domain_member` stays: contracts use it.

- [ ] **Step 4: Run both commands again**, plus `uv run ruff check backend`. Expected: all pass.

- [ ] **Step 5: Commit** `fix(domains): the owner and the domain's Data Owners manage its members`

---

### Task 4: The members panel

Fixes findings 6 and 7.

```
MEMBERS (2)                          + Add
(a) ana            [Maintainer v]       x
(b) bia            [Member     v]       x
```

**Files:**
- Create: `frontend/src/pages/Domains/DomainMembers.tsx`, `DomainMembers.test.tsx`, `AddMemberModal.test.tsx`
- Modify: `frontend/src/pages/Domains/DomainPanel.tsx`, `AddMemberModal.tsx`, `frontend/src/hooks/useDomainMembers.ts`

**Interfaces:**
- Consumes: `canManageMembers` (Task 3), `ConfirmDialog`, `useUpdateDomainMember`, `useRemoveDomainMember`.
- Produces: `DomainMembers({ domain, canManage }: { domain: DomainWithMembers; canManage: boolean })`. It takes the whole "Members" block of `DomainPanel`, with `AddMemberModal`. `DomainPanel` renders it when `access !== 'none' || canManageMembers`.

**Behavior:**
- **Role:** a `<select aria-label="Role of ana">` for managers; the badge for everyone else. While it saves, it is disabled. A failure shows below the list with `role="alert"`.
- **Remove:** opens `ConfirmDialog`, titled `Remove member`, button `Remove`, text: `ana will no longer be a member of Risco, nor read its products' tables through it. Access requests already approved for them stay.`
- **Picker:** each person shows name and email, and the search matches both. Only current members are left out; the registered owner appears with an `Owner` badge.
- **Picker state:** closing clears the last error (`addMember.reset()`). "Add Member" is enabled only while the picked person is in the list.
- **`useAddDomainMember`:** invalidates on `onSettled` instead of `onSuccess`, so a `409` refreshes the stale list.

- [ ] **Step 1: Write the failing tests** (hooks mocked with `vi.mock('../../hooks/...')`, as in `AccessPanel.test.tsx`; data from `makeDomain` and `makeUser`)

`DomainMembers.test.tsx`:
- `lists each member once with their role`
- `offers no add, role or remove control to a reader`
- `changes a role`: selecting `Maintainer` calls `mutate` with `{ userId: 'u2', role: 'maintainer' }`.
- `shows why a role change failed`: `getByRole('alert')` has the error's message.
- `asks before removing`: the row's button alone does not call the hook; `Remove` in the dialog calls it with `u2`.
- `keeps the dialog open when removing fails`: the dialog and the message are visible, and `bob` is still listed.

`AddMemberModal.test.tsx`:
- `tells two people with the same name apart by email`
- `finds a person by email`
- `offers the registered owner but not a current member`
- `sends the picked person and role`: `mutateAsync` receives `{ user_id: 'u3', role: 'maintainer' }`, then `onClose` is called.
- `stays open with the reason when refused`: the `409` message is in `getByRole('alert')`, and `onClose` is not called.
- `clears the last error when closed`: `reset` is called.

- [ ] **Step 2: Run them to make sure they fail**

Run, in `frontend/`: `npx vitest run src/pages/Domains`
Expected: `DomainMembers` does not exist; the picker tests fail on email and owner.

- [ ] **Step 3: Implement the behavior above.**

- [ ] **Step 4: Run the frontend checks**

Run, in `frontend/`: `npm run test:coverage && npm run lint && npm run build`
Expected: all pass. The 80% gate counts only files that a test imports, so the new tests must cover the files they bring in.

- [ ] **Step 5: Check it on the local app**, as an admin, in the domain with 2 contracts:
  1. Add a person: the count goes up by one, and they show once.
  2. Change their role and reload: the role stays.
  3. Remove them: they leave the list at once.
  4. Open another domain: no name from the first one appears.

- [ ] **Step 6: Commit** `feat(frontend): change a member's role, and ask before removing one`

---

## Changes during execution

The tasks above are as first written. The code differs in these points:

- **Refreshing after a refusal:** the three member hooks refresh on success and on error, not `onSettled`. On error they do not wait for the list, which would delay the message by the query's retries.
- **The page's own error:** that refresh can fail too, and the Domains page then replaced everything, dialog included, with "Failed to load domains". It now does so only when it has nothing to show (`isLoadingError`).
- **Changing a role:** every role select is disabled while one is being saved, not only that row's. One mutation serves the list, so a second change would hide a failure of the first.
- **Keys in `DomainPanel`:** `DomainMembers` and `EditDomainModal` are siblings, so their keys carry a prefix. With the same key, members of the previous domain stayed on screen.
- **Who sees the list:** `access !== 'none'` alone, since everyone who manages members is an admin, the owner or a member.
- **Tests:** they mock `lib/api` and run the real hooks. `index.test.tsx` covers the page, which the plan left out.

---

## Rollout

1. PR `fix/domain-members` → `develop`. CI runs the integration tests on Postgres 16.1.
2. Release as usual (`develop` → `main`, squash, then the tag). No migration, Terraform, variable or data cleanup.
3. After the deploy, open a domain with two or more contracts: the member count matches its people.

**To roll back:** redeploy the previous version. The stored data has the same shape before and after.
