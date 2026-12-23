# Domain Roles Implementation Plan

**Status:** In review, PR #87. What changed on the way is under [Changes during execution](#changes-during-execution).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** What a person may do in a domain depends only on their role in that domain: Owner, Steward or Member.

**Architecture:** One migration turns today's memberships, platform roles and registered owners into one role per membership. The rules stay in the domain layer (`contract_access.py`, `data_access.py`, and a new `domain_access.py`) and receive the domain role instead of the platform role. One helper reads the caller's roles. The page gets the same roles from `GET /users/{id}/domains`.

**Tech Stack:** FastAPI + Pydantic v2, asyncpg, Postgres 16.1, Atlas; React 18 + TypeScript, TanStack Query, Vitest.

**Spec:** [Domain Roles and Join Requests](../specs/2026-12-22-domain-roles-and-join-requests-design.md), Part B only. Parts C, D and E have their own plans, written when their turn comes.

## Global Constraints

- Domain roles, stored and in the API: `owner`, `steward`, `member`. Platform roles in the API: `PLATFORM_ADMIN`, `USER`. `USER` is stored as `DATA_CONSUMER`.
- The migration changes `iam.users.role` and `domains.owner_id` in no way, and the code stops reading `owner_id`.
- **Nobody loses a permission**, with one exception decided here: moving a contract to another domain needs the role in both domains (Task 2).
- A plain Member gains nothing yet: creating and editing arrive with Parts C and E.
- Messages, verbatim:
  - `409`: `This is the domain's only Owner. Name another one first.`
  - `403` members: `Only the domain's Owners or a platform admin can change its members`
  - `403` domain: `Only the domain's Owners or a platform admin can edit it`
  - `403` contract create: `Only Owners and Stewards of the domain can create contracts`
  - `403` contract edit: `Only Owners and Stewards of its domain can change this contract`
  - `403` contract delete: `Only an Owner of its domain or a platform admin can delete this contract`
  - `403` product: `Only Owners and Stewards of its domain can change a product`
  - `403` product delete: `Only an Owner of its domain or a platform admin can delete a product`
- No button that answers `403`. Each list costs a fixed number of queries (N+1 tests).
- Comments explain why, and never cite this plan or the spec. UI copy is in English.
- Branch `feat/domain-roles` from `develop`. Stage files by name. No attribution trailers. `git commit` needs `.venv/Scripts` on `PATH`.
- Backend tests: `uv run --all-extras python -m pytest <path> -q --no-cov`. The integration ones need `TEST_DATABASE_URL` on a throwaway `postgres:16.1`, or they are skipped, which is not a pass.
- Five `test_scaffold_renderer` cases fail on a Windows checkout (CRLF) before this plan. Report them, do not fix them here.
- Merge whatever is in `develop` before the last task.

## Review Focus

1. **Owner of one domain, Steward of another.** Each action follows the role in the domain it touches (Tasks 2 and 3).
2. **Moving a contract or product into a domain where the caller is only a Member.** Refused with `403`, nothing saved (Tasks 2 and 3).
3. **Two Owners stepping down at the same time.** One succeeds, the other gets `409` (Task 4).
4. **A domain with no Owner** (its only one was deleted, or the GitHub sync created it). Every page shows "No owner" and admins still manage it (Tasks 4 and 6).
5. **An admin gives the role `USER` to someone who was never an admin.** The stored `DATA_STEWARD` or `DATA_OWNER` stays, so going back to the previous version finds it (Task 5).

## Files

| File | Responsibility |
|---|---|
| `database/migrations/20261223000001_domain_roles.sql` | The conversion |
| `backend/domain/value_objects/domain_role.py` (new) | `DomainRole` |
| `backend/domain/domain_access.py` (new) | Who changes a domain, its members and its products |
| `backend/domain/contract_access.py`, `data_access.py` | Their rules, by domain role |
| `backend/interface/permissions.py` | The caller's role in one domain or in all of theirs |
| `tests/unit/test_role_conversion.py` (new) | Old rules against new ones, action by action |
| `frontend/src/lib/domains.ts` | The page's one reading of roles |

---

### Task 1: One role per membership, in the database

**Files:**
- Create: `database/migrations/20261223000001_domain_roles.sql`, `backend/domain/value_objects/domain_role.py`, `tests/integration/test_domain_roles.py`
- Modify: `database/migrations/atlas.sum`, `backend/interface/schemas/domain.py`, `backend/domain/entities/domain.py`, `backend/use_cases/domain/{add_member,update_member}.py`, `backend/infra/repositories/domain_repository.py`, `tests/integration/odps_schema.py`

**Interfaces:**
- Produces: `class DomainRole(str, Enum)` with `OWNER = "owner"`, `STEWARD = "steward"`, `MEMBER = "member"`; `DomainMember.role: DomainRole`; `run_domain_roles(conn)` in `odps_schema.py`, called last by `migrated`.

- [ ] **Step 1: Write the failing migration test.** On the schema before this migration, one domain per row, then run it:

```python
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
```

Assert the role after, that `iam.users.role` and `domains.owner_id` are unchanged, and that inserting `'maintainer'` raises `asyncpg.CheckViolationError`. Run it as `postgres` and as `admin` owning the tables, as `test_published_versions.py` does.

- [ ] **Step 2: Run it.** Expected: FAIL, the migration file does not exist.
- [ ] **Step 3: Write the migration.** Drop `chk_domain_member_role`; `UPDATE` with a `CASE` in the order registered owner, `DATA_OWNER`, `DATA_STEWARD`, else member; insert registered owners who are not members; add `chk_domain_member_role CHECK (role IN ('owner', 'steward', 'member'))`. Commented rollback: drop the check, `owner` and `steward` become `maintainer`, restore the old check. Regenerate `atlas.sum` with `arigaio/atlas:1.3.6 migrate hash`.
- [ ] **Step 4: Add a test that runs the rollback** and finds only `maintainer` and `member`. Read its SQL from the migration's comment, so the comment is what is tested.
- [ ] **Step 5: Use `DomainRole`** in the schemas (`MemberRole` goes away) and the entity. An unknown role answers `422` from the schema, so `UpdateDomainMemberUseCase` loses its own check.
- [ ] **Step 6: Replace `maintainer` in the backend tests**, run `tests/unit` and `tests/integration`, and commit: `feat(domains): keep one role per domain membership`.

---

### Task 2: Contracts follow the domain role

**Files:**
- Modify: `backend/interface/permissions.py`, `backend/domain/contract_access.py`, `backend/interface/routers/data_contract.py`
- Create: `tests/unit/test_role_conversion.py`
- Test: `tests/unit/test_contract_access.py`, `tests/unit/interface/test_permissions.py`, `tests/unit/interface/test_routers.py`

**Interfaces:**
- Consumes: `DomainRole`.
- Produces, in `permissions.py`:
  - `async def domain_roles(user_id: uuid.UUID, db) -> dict[uuid.UUID, DomainRole]`, one query
  - `async def domain_role(user_id: uuid.UUID, domain_id: uuid.UUID, db) -> DomainRole | None`
- Produces, in `contract_access.py`: `ContractActor(is_admin: bool, role: DomainRole | None, is_stakeholder: bool = False)`; `can_write(actor) -> bool` (admin, Owner, Steward), used for creating and for editing whatever the status.
- `is_domain_member` is removed. `member_domain_ids` stays for the callers to whom the role does not matter (`access_hooks.py`).

- [ ] **Step 1: Write `test_role_conversion.py`, the contract part.** It holds the old rules as a literal table and the conversion of Task 1 as a function, and asks the real functions for the new answer:

```python
# What each platform role could do as a member of the domain, before.
BEFORE = {
    "DATA_OWNER": {"create", "read_draft", "withdraw", "approve", "deprecate", "delete"},
    "DATA_STEWARD": {"create", "read_draft", "edit_draft", "edit_published", "submit",
                     "withdraw", "invite"},
    "DATA_CONSUMER": set(),
}
# The only differences allowed.
OWNERS_GAIN = {"edit_draft", "edit_published", "submit", "invite"}
```

For every platform role × member or not × registered owner or not: a member who was `DATA_OWNER` has `BEFORE | OWNERS_GAIN`; a registered owner has every action an Owner has; everyone else has exactly `BEFORE` when they are a member, and nothing when not.

- [ ] **Step 2: Run it.** Expected: FAIL, `ContractActor` takes no `is_admin`.
- [ ] **Step 3: Change `contract_access.py`.** Owners join Stewards in `("draft", "in_review")`, `can_edit` and `can_manage_stakeholders`. Update `test_contract_access.py` for the new actor: `("draft", OWNER, ["in_review"])`, and `OWNER` edits like `STEWARD`.
- [ ] **Step 4: Write the failing router tests:**

```python
def test_the_role_counts_only_in_its_own_domain(...)      # owner in A, steward in B: approves in A, 403 in B
def test_moving_a_contract_needs_the_role_in_both_domains(...)  # steward in A, member in B: PUT domain_id=B -> 403, nothing saved
def test_a_member_creates_no_contract_yet(...)            # 403, the exact message
def test_the_contract_list_reads_the_roles_once(...)      # n1: 20 drafts, one domain_roles query
```

- [ ] **Step 5: Change the router.** `require_roles` stays only for `_admin_only`. Create, edit and delete load the role and answer the messages above; the status refusals (`409`) stay in the use case. `_actor` and `_readable` build `ContractActor` from the domain role.
- [ ] **Step 6: Run `tests/unit`, commit:** `feat(contracts): decide by the role in the contract's domain`.

---

### Task 3: Products, port access and the domain itself follow it too

**Files:**
- Create: `backend/domain/domain_access.py`
- Modify: `backend/domain/data_access.py`, `backend/interface/permissions.py`, `backend/interface/routers/{access_requests,data_product,product_repository,domains}.py`
- Test: `tests/unit/test_role_conversion.py`, `tests/unit/test_data_access_rules.py`, and each router's tests

**Interfaces:**
- Consumes: `domain_roles`, `domain_role` (Task 2).
- Produces, in `domain_access.py`, each `(is_admin: bool, role: DomainRole | None) -> bool`: `can_change_products`, `can_delete_products`, `can_manage_members`, `can_edit_domain`.
- Produces: `Actor(user_id, is_admin: bool, roles: Mapping[uuid.UUID, DomainRole])` in `data_access.py`, with the property `member_of -> frozenset[uuid.UUID]`.
- `ensure_may_change_product(user, db, domain_ids, rule=can_change_products)`: the rule must hold in every domain of `domain_ids`. `PRODUCT_EDITORS`, `PRODUCT_DELETERS` and `may_manage_members` go away.

- [ ] **Step 1: Extend `test_role_conversion.py`** with the other actions:

```python
BEFORE_ELSEWHERE = {
    "DATA_OWNER": {"change_product", "delete_product", "create_repository", "request_for_domain",
                   "decide_port_access", "manage_members", "read_tables"},
    "DATA_STEWARD": {"change_product", "create_repository", "request_for_domain", "read_tables"},
    "DATA_CONSUMER": {"read_tables"},
}
REGISTERED_OWNER_BEFORE = {"manage_members", "edit_domain"}
OWNERS_GAIN_ELSEWHERE = {"edit_domain"}
```

- [ ] **Step 2: Run it.** Expected: FAIL, no module `domain_access`.
- [ ] **Step 3: Implement the rules and the new `Actor`.** `can_decide` keeps refusing one's own request. Update `test_data_access_rules.py`.
- [ ] **Step 4: Write the failing router tests:**

```python
def test_an_owner_decides_only_on_the_domains_they_own(...)   # inbox: owner of A, steward of B -> only A's requests
def test_a_steward_of_another_domain_cannot_request_for_this_one(...)  # 403
def test_moving_a_product_into_a_domain_where_i_am_only_a_member(...)  # 403, nothing saved
def test_a_steward_does_not_manage_members(...)               # 403, the exact message
def test_any_owner_edits_the_domain(...)                      # PUT /domains/{id}: 200 for an Owner, 403 for a Steward
```

- [ ] **Step 5: Change the routers.** `_member_manager` and `update_domain` read the role from the loaded domain's members, with no extra query.
- [ ] **Step 6: Run `tests/unit` and commit:** `feat(domains): decide everything in a domain by the role in it`.

---

### Task 4: A domain keeps its last Owner

**Files:**
- Modify: `backend/domain/interfaces/domain_repository.py`, `backend/infra/repositories/domain_repository.py`, `backend/use_cases/domain/{create,update,update_member,remove_member}.py`, `backend/domain/entities/domain.py`, `backend/interface/schemas/domain.py`, `backend/interface/routers/domains.py`
- Test: `tests/integration/test_domain_roles.py`, `tests/unit/use_cases/domain/test_domain_crud.py`, `tests/unit/interface/test_domains_router.py`

**Interfaces:**
- Produces, in `IDomainRepository`:
  - `transaction() -> AbstractAsyncContextManager[Any]`
  - `async lock_roles(domain_id: uuid.UUID) -> dict[uuid.UUID, DomainRole] | None`: locks the domain's row (`FOR NO KEY UPDATE`), then reads its members' roles; `None` when there is no such domain
- `Domain`, `DomainWithMembersResponse` and `DomainUpdateModel` lose `owner_id`; the first two lose `owner_username`. `create(name, description, owner_id)` keeps its signature and adds that person as `owner` instead of writing the column.

- [ ] **Step 1: Write the failing use case tests.** Changing or removing the only Owner raises `409` with the exact message, for an Owner and for an admin alike. With two Owners both work. Setting the only Owner to `owner` again works. Removing someone who is not a member still answers `204`.
- [ ] **Step 2: Write the failing concurrency test.** In a database of its own (`CREATE DATABASE`, dropped at the end), with two connections and two Owners: the first removes itself and holds its transaction, the second starts removing itself and waits, the first commits. The second gets `409`, and one Owner remains.
- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.** The check lives in the two use cases, inside `transaction()`, after `lock_roles`. `repository.remove_member` stays without it, since deleting a user must work when they are the only Owner.
- [ ] **Step 5: Test and change the domain API.** `POST /domains` with an unknown `owner_id` answers `404` `User not found` and creates nothing. `PUT /domains/{id}` ignores `owner_id`. Deleting the only Owner's account answers `204`, and the domain is then listed with no `owner` among its members.
- [ ] **Step 6: Search for `owner_id` in `backend`.** Only `POST /domains` may still name it. Run both suites and commit: `feat(domains): owners are members, and a domain keeps its last one`.

---

### Task 5: The platform role is admin or user

**Files:**
- Modify: `backend/domain/value_objects/user_role.py`, `backend/domain/entities/user.py`, `backend/infra/repositories/{user_repository,stakeholder_repository}.py`, `backend/interface/routers/users.py`, `backend/interface/schemas/domain.py`
- Test: `tests/integration/test_domain_roles.py`, `tests/unit/use_cases/user/test_assign_role.py`, `tests/unit/interface/test_users_router.py`

**Interfaces:**
- Produces: `UserRole` with `PLATFORM_ADMIN` and `USER`, and `UserRole.from_stored(value: str) -> UserRole` (anything but `PLATFORM_ADMIN` is `USER`). `GET /users/{id}/domains` returns `id`, `name` and `role`.

- [ ] **Step 1: Write the failing tests.** Against Postgres: a stored `DATA_STEWARD` reads as `USER`; assigning `USER` to them leaves `DATA_STEWARD` stored; assigning `USER` to an admin stores `DATA_CONSUMER`; assigning `PLATFORM_ADMIN` stores it. In the router: `PATCH /users/{id}/role` with `DATA_OWNER` answers `400` `Invalid role: DATA_OWNER`; a stakeholder's `role` is `PLATFORM_ADMIN` or `USER`; `/users/{id}/domains` carries each role.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Only the two repositories know the stored values.
- [ ] **Step 4: Search for `DATA_OWNER|DATA_STEWARD|DATA_CONSUMER` in `backend`.** Only `DATA_CONSUMER` in `user_repository.py` may remain. Run both suites and commit: `feat(users): the platform role is admin or user`.

---

### Task 6: The page reads the role in each domain

**Files:**
- Modify: `frontend/src/types/index.ts`, `frontend/src/lib/{domains,products,access}.ts`, `frontend/src/hooks/{useProfile,useDomainMembers,useProductRights,useSelectableContracts}.ts`, `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/pages/Domains/{index,DomainCard,DomainPanel,DomainMembers,AddMemberModal}.tsx`, `pages/Profile.tsx`, `pages/Dashboard.tsx`, `pages/dashboard/overview.ts`, `pages/Users/index.tsx`, `pages/AccessRequests/index.tsx`, `components/Sidebar.tsx`, `pages/DataProducts/RequestAccessModal.tsx`, `pages/DataContracts/{index,DataContractForm,InviteStakeholdersModal,StakeholdersPanel}.tsx`
- Test: the `.test` file next to each

**Interfaces:**
- Produces, in `types`: `type DomainRole = 'owner' | 'steward' | 'member'`; `DomainAccess = 'admin' | DomainRole | 'none'`; `interface UserDomain { id: string; name: string; role: DomainRole }`; `User.role: 'PLATFORM_ADMIN' | 'USER'`. `Domain` loses `owner_id`, `DomainWithMembers` loses `owner_username`.
- Produces, in `lib/domains.ts`:
  - `getDomainAccess(domain: DomainWithMembers, user: Pick<User, 'id' | 'role'> | null): DomainAccess`
  - `ownersOf(domain: DomainWithMembers): DomainMember[]`
  - `writesIn(access: DomainAccess): boolean` (admin, owner, steward), `governs(access: DomainAccess): boolean` (admin, owner)
- `editsProduct` and `deletesProduct` take `(user, domains: UserDomain[], domainId: string)`, `createsProducts` and `decides` take `(user, domains: UserDomain[])`. `managesMembers` goes away: it is `governs`.

- [ ] **Step 1: Write the failing `lib` tests.** The table of `getDomainAccess` over admin, each role and outsider; `createsProducts` false for someone who is only a Member everywhere; `decides` true for an Owner of any domain; `selectableDomains` and `selectableContracts` offer only domains where `writesIn` holds, and still keep `keepId`.
- [ ] **Step 2: Implement `types`, `lib` and hooks** until `npx tsc --noEmit` lists only the screens.
- [ ] **Step 3: Domains screens, test first.** The role select offers Member, Steward, Owner. Badges and filters use those names, and "Maintainer" is gone. The panel lists every Owner, or `No owner`. Edit shows for `governs`. Removing the only Owner shows the API's `409` in the dialog and keeps them on the list.
- [ ] **Step 4: The other screens, test first:**
  - Overview: `without an owner`, `All with an owner`, `{name} has no owner`, `No owner`, detail `Only a platform admin can approve their contracts`. The admin count compares with `PLATFORM_ADMIN`: today it compares with `admin` and is always 0.
  - Profile: `Platform admin` or `User`, and each domain with its role. The admin's domain form asks for the owner only when creating; the domain table lists the Owners.
  - Users: badge `Admin` or `User`.
  - Contracts: "New contract" (list, overview, sidebar) shows only to someone with `writesIn` in some domain. The invite picker marks Owners and Stewards of the domain as already reading. A stakeholder's label is `Admin` or nothing.
  - Access: "request for a domain" offers the domains where the caller is Owner or Steward. The inbox shows for `decides`.
- [ ] **Step 5: Search for `maintainer|owner_id|owner_username|DATA_OWNER|DATA_STEWARD|DATA_CONSUMER` in `frontend/src`.** Only the create form's `owner_id` may remain.
- [ ] **Step 6: Run `npm run test:coverage && npm run lint && npm run build`** and commit: `feat(frontend): show and follow the role in each domain`.

---

### Task 7: Check it whole

- [ ] **Step 1: Merge `origin/develop`**, resolve, and run every suite, `uv run ruff check .`, `uv run ruff format --check .`, and `atlas migrate validate`.
- [ ] **Step 2: Apply every migration from scratch with Atlas** on a throwaway Postgres whose database is `data_mesh_plt`.
- [ ] **Step 3: Rehearse on a copy of the local database** (`pg_dump` into the throwaway one, never on the compose `db`). List each person's role before and after, and report who gains the Owner role and who starts reading a domain's tables.
- [ ] **Step 4: Run the app against that copy** and sign in as an Owner, a Steward, a Member and an admin. For each: the buttons shown on Domains, a contract, a product and Access requests, and that none answers `403`.
- [ ] **Step 5: Update the status** in the spec, this plan and `docs/superpowers/README.md`. Commit, then ask the owner before pushing.

---

## Changes during execution

The tasks above are as first written. The code differs in these points:

- **Moving a contract (Task 2):** into a domain where the caller cannot write, the answer is the create message. They are a Steward of the contract's own domain, so the edit message would be wrong.
- **Moving a published contract (decided with the owner on 2026-12-22):** it takes an Owner of the domain it goes to, or an admin, since it arrives approved. Otherwise `403`: `Only an Owner of that domain or a platform admin can bring a published contract into it`. The form offers only those domains. A change now lands only if the contract still has the status it was allowed for, so a draft approved meanwhile answers `409`.
- **Two more messages (Task 3):** requesting for a domain now says `Only an Owner or Steward of that domain can request for it`, and `Not a member of this product's domain` is gone: every refused product change answers the product message.
- **Tests of the API (Task 4):** they call the real routes on Postgres, in `tests/integration/test_domain_roles.py`, not mocked use cases.
- **More buttons follow the role (Task 6):** Delete on the contract list, Revoke on a product's access panel, Renew and Relinquish of a domain's access, and "Request access for" on an input port. All of them answered `403` to some of the people who saw them.
- **`?new=1` (Task 6):** the page waits for the caller's domains before it opens the product dialog. Creating now depends on that query, and a page loaded on that address dropped the parameter first.
- **Profile (Task 6):** one line per domain says what the role in it does, in place of the lists per platform role.

- **After the final review:** a change to the members also reads contracts, products and access requests again, since the API answers them by role. Where a domain has no Owner, the review bar and the access request name a platform admin instead.

## Rehearsal (Task 7)

- **From scratch:** the 19 migrations apply on an empty `data_mesh_plt`.
- **After merging `v0.6.3`:** the 20 migrations apply, and the roles migration alone on a `v0.6.3` database with people of every platform role. Each got the role the table expects, and deleting a domain still records it.
- **On a copy of the local database:** the four memberships, two of them `maintainer`, became `member`. No one there was a Data Owner, a Data Steward or a registered owner, so nobody gained the Owner role or started to read a domain's tables, and **both domains were left with no Owner.**
- **On the page,** signed in as an Owner, a Steward, a Member and an admin: each saw only what their role allows, and no call answered `403`.

**After the release, an admin names the Owner of every domain that shows "No owner"** on the Domains page. Until then only an admin approves its contracts and changes its members.

**Releasing again after a rollback** takes one more step, written at the end of the migration: its row leaves the revisions table first, or Atlas skips the conversion.
