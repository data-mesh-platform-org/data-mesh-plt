# Data Access Plan 2: Access Requests Implementation Plan

**Status:** In review — PR #72 (`feat/access-requests`), open against `develop`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** People and domains request read access to an output port, the producing domain's Data Owner approves for a limited time, and the platform keeps Unity Catalog in step: granting, expiring, revoking. It never touches access it does not manage, and never revokes everyone by mistake.

**Architecture:**
- **Rules:** a pure rules module covering who may request, decide and transition, ODCS roles and terms, and validity.
- **Persistence:** a repository for requests, per-table state and pass summaries.
- **Reconciler:** a pure core (desired against actual, guards), an adapter over the Unity Catalog permissions REST API, and a use case that assembles both.
- **Triggers:** each decision reconciles its port; an hourly GitHub workflow runs the full pass over OIDC.

**Tech Stack:** FastAPI + asyncpg, httpx, azure-identity (managed identity), React + TanStack Query, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md` (Part B, Rollout 8–10)

**Depends on:** Plan 1, Tasks 2 (backend principal with `MANAGE`), 4 (OIDC verifier), 5 (domain identity) and 9 (`locations.py`, `DatabricksClient`). Entra ID sign-in (`2026-12-07-entra-id-sign-in-design.md`) only changes `databricks_principal`.

## Global Constraints

- **Statuses:** `pending`, `approved`, `rejected`, `cancelled`, `revoked`, `expired`. The last four are terminal.
- **Validity:** 30, 90 (default) or 180 days. `null` (no expiry) is for Platform Admins only. The renewal window is 14 days before `expires_at`.
- **Granted per request:** `USE_SCHEMA` on each schema and `SELECT` on each table of the port, in every environment where they exist.
  - The platform never writes a catalog grant (`account users` has `USE_CATALOG` from Terraform).
- **Requestable role:** an ODCS contract-level `roles[]` entry whose `access` is `read` (case-insensitive) or absent. Without roles, the implicit role `read`.
- **Terms:** ODCS `description.usage` and `description.limitations` at the port's pinned version. The request stores `terms_version`.
- **Deciders:** a `DATA_OWNER` member of the producing product's domain, or a `PLATFORM_ADMIN`. Never the requester on their own request, unless a Platform Admin.
- **Own-domain read:** every member of the producing domain, derived and never stored as a request.
- **Full-pass removal limit:** stop when removals > 20% of the managed grants found, or > 50. Both are settings: `ACCESS_MAX_REMOVAL_RATIO=0.2`, `ACCESS_MAX_REMOVALS=50`. Passes scoped to one port are exempt.
- **Managed principals:** platform users' `databricks_principal` and domain principals' client ids. Every other principal is reported, never changed.
- **Unity Catalog permissions API:**
  - `GET` and `PATCH /api/2.1/unity-catalog/permissions/{schema|table|catalog}/{full_name}`;
  - a `GET` answers `{"privilege_assignments": [{"principal": str, "privileges": [str]}]}`;
  - a `PATCH` sends `{"changes": [{"principal": str, "add": [...], "remove": [...]}]}`.
- **Copy:**
  - "Your domain already reads this port";
  - "A request for this port is already pending or approved";
  - "This product is retired";
  - "This contract offers no read access";
  - "Accept the contract's terms of use";
  - "The contract states no terms of use".
- **Repository rules:**
  - PRs target `develop`;
  - `git commit` needs `.venv\Scripts` on `PATH`;
  - `ruff check backend`;
  - SQL migrations with `atlas.sum` regenerated (`arigaio/atlas`);
  - no Claude attribution.

## Review Focus

- **A producer moves a port to a contract version that drops a table.** Grantees lose `SELECT` on the dropped table. They keep `USE_SCHEMA` while another table of that schema is still granted. Pinned in Tasks 5 and 7.
- **Two deciders approve the same request at once.** One gets `200`, the other `409`, and there is one grant. Pinned in Task 3.
- **Databricks unreachable during the hourly pass.** Errors are counted, nothing is removed, the pass is not "stopped", and requests are unchanged; the next pass applies. Pinned in Task 7.
- **A contract that declares roles, none of them read.** The request answers `422` "This contract offers no read access", and the UI offers no button but explains why. Pinned in Tasks 2 and 10.
- **A user deleted while holding approved access.** Their grants are removed in Unity Catalog before their row disappears. Pinned in Task 9.

---

### Task 1: Migration: requests, per-table state, pass summaries

**Files:**
- Create: `database/migrations/20261208000001_access_requests.sql`, `tests/integration/test_access_requests_migration.py`
- Modify: `database/migrations/atlas.sum`, `tests/integration/odps_schema.py`

**Interfaces:**
- **Produces** the tables:
  - `catalog.access_requests`, exactly as the spec's B3, including `terms_version`, `terms_accepted_at`, `expires_at`, `renews_id`, the grantee `CHECK` and the partial unique index `access_requests_live (product_id, port_name, status, COALESCE(grantee_user_id, grantee_domain_id)) WHERE status IN ('pending','approved')`;
  - `catalog.access_grant_state`:
    ```sql
    (product_id UUID NOT NULL REFERENCES catalog.data_products(id) ON DELETE CASCADE,
     port_name TEXT NOT NULL, environment TEXT NOT NULL, securable TEXT NOT NULL,
     principal TEXT NOT NULL,
     result TEXT NOT NULL CHECK (result IN ('applied','waiting_for_table','no_databricks_principal','error')),
     detail TEXT NOT NULL DEFAULT '', updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
     PRIMARY KEY (product_id, port_name, environment, securable, principal))
    ```
  - `catalog.access_reconcile_runs`:
    ```sql
    (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), started_at TIMESTAMPTZ NOT NULL,
     finished_at TIMESTAMPTZ, dry_run BOOLEAN NOT NULL, forced BOOLEAN NOT NULL,
     stopped BOOLEAN NOT NULL, stop_reason TEXT NOT NULL DEFAULT '',
     added INT NOT NULL, removed INT NOT NULL, waiting INT NOT NULL, errors INT NOT NULL,
     unmanaged JSONB NOT NULL DEFAULT '{}')
    ```
  - Grants to `app_user` (`SELECT`, `INSERT`, `UPDATE`, `DELETE`), the rollback in comments, and indexes on `access_requests (status)`, `(grantee_user_id)` and `(grantee_domain_id)`.
- **Call:** state is keyed by principal, not by request. One row tells whether that principal reads that table, whatever granted it.

- [ ] **Step 1: Failing test.**
  - The three tables exist.
  - A request with both grantees violates the `CHECK`.
  - A second pending request for the same grantee and port violates `access_requests_live`.
  - One pending and one approved for the same grantee and port both insert.
  - The rollback drops everything.

  Use the `migrated()` helper and `TEST_DATABASE_URL` (Docker Postgres on `127.0.0.1:55439`).
- [ ] **Step 2: Run** it. Expected: it fails.
- [ ] **Step 3: Write** the migration and regenerate `atlas.sum`. Add it to `migrated()`.
- [ ] **Step 4: Run** it. Expected: it passes.
- [ ] **Step 5: Commit** `feat(db): access requests, grant state and reconcile runs`.

---

### Task 2: Pure rules (`backend/domain/data_access.py`)

**Files:** Create `backend/domain/data_access.py`, `tests/unit/test_data_access_rules.py`

**Interfaces:**
- **Produces:** constants `VALIDITY_DAYS = (30, 90, 180)`, `DEFAULT_VALIDITY_DAYS = 90`, `RENEWAL_WINDOW = timedelta(days=14)`.
- **Produces:** `@dataclass(frozen=True) class Actor`, with `user_id: UUID`, `role: UserRole` and `member_of: frozenset[UUID]`.
- **Produces:** `@dataclass(frozen=True) class RoleOption`, with `name: str`, `access: str`, `requestable: bool` and `first_level_approvers: str`.
- **Produces:** `@dataclass(frozen=True) class Terms`, with `usage: str` and `limitations: str`.
- **Produces:** `@dataclass(frozen=True) class PortContext`, with `producing_domain_id: UUID`, `product_status: str`, `roles: list[RoleOption]`, `terms: Terms | None` and `contract_version: str`.
- **Produces:** `class AccessRefused(Exception)`, with `status: int` and `message: str`.
- **Produces:**
  - `def role_options(contract: dict) -> list[RoleOption]`. It returns `[RoleOption("read", "read", True, "")]` when there are no roles.
  - `def terms(contract: dict) -> Terms | None`. It returns `None` when both fields are empty.
  - `def check_request(actor: Actor, grantee_domain_id: UUID | None, port: PortContext, role: str, accepted_terms_version: str | None, has_live: bool) -> list[str]`. It returns warnings (`["This product is deprecated"]`) and raises `AccessRefused` with the copy and status:
    - own domain → 409;
    - live exists → 409;
    - retired → 409;
    - domain grantee by a non-Owner/Steward member, or a non-admin → 403;
    - an unknown role, or one that does not read → 422 (with "This contract offers no read access" when none reads);
    - terms required and `accepted_terms_version != port.contract_version` → 422.
  - `def can_decide(actor: Actor, producing_domain_id: UUID, requested_by: UUID | None) -> bool`.
  - `def next_status(status: str, action: Literal["approve", "reject", "cancel", "revoke", "expire"]) -> str`. It raises `AccessRefused(409, f"Cannot {action} a {status} request")` outside the spec's table.
  - `def expiry(now: datetime, valid_days: int | None, is_admin: bool) -> datetime | None`. It raises 422 for days outside `VALIDITY_DAYS`, and for `None` from a non-admin.
  - `def in_renewal_window(expires_at: datetime | None, now: datetime) -> bool`.

- [ ] **Step 1: Failing tests**, table-driven:
  - every `(status, action)` pair, allowed and refused;
  - `check_request` across role × membership × grantee kind × product status × live × terms;
  - `can_decide`: admin; owner member; owner non-member; steward member; requester-owner (`False`); requester-admin (`True`);
  - `role_options` with:
    - no roles;
    - `access: "Read"`;
    - `access` absent;
    - `access: "write"` only;
    - a mix;
  - `terms`: both, one, none;
  - `expiry`: 30, 90, 180, 45 (422), `None` as admin, `None` as owner (422);
  - `in_renewal_window` at 15, 14 and 0 days, and past.
- [ ] **Step 2: Run** `uv run pytest tests/unit/test_data_access_rules.py -q`. Expected: import error.
- [ ] **Step 3: Implement.** Pure, with no I/O and no `datetime.now()`.
- [ ] **Step 4: Run.** Expected: all pass. Then `uv run ruff check backend`.
- [ ] **Step 5: Commit** `feat(access): request, decision and validity rules`.

---

### Task 3: Repository for requests, state and runs

**Files:**
- Create:
  - `backend/domain/entities/access_request.py`;
  - `backend/domain/interfaces/access_request_repository.py`;
  - `backend/infra/repositories/access_request_repository.py`;
  - `tests/integration/test_access_request_repository.py`.
- Modify: `tests/unit/test_n1_detection.py`, `backend/interface/dependencies.py`

**Interfaces:**
- **Produces:** `@dataclass(frozen=True) class AccessRequest`, with one field per column of `catalog.access_requests`.
- **Produces:** `@dataclass(frozen=True) class AccessRequestView(AccessRequest)`, adding:
  - `product_name: str`;
  - `producing_domain_id: UUID`;
  - `grantee_label: str` (username or domain name);
  - `requested_by_name: str`;
  - `decided_by_name: str`.
- **Produces:** `class LiveRequestExists(Exception)`.
- **Produces,** in `backend/domain/entities/access_request.py`:
  - `class GrantState(NamedTuple)`, mirroring `access_grant_state`: `product_id`, `port_name`, `environment`, `securable`, `principal`, `result`, `detail`, `updated_at`;
  - `@dataclass class RunSummary`, with:
    - `started_at`, `finished_at`;
    - `dry_run: bool`, `forced: bool`, `stopped: bool`, `stop_reason: str`;
    - `added: int`, `removed: int`, `waiting: int`, `errors: int`;
    - `unmanaged: dict[str, list[dict]]` (product id → `[{securable, principal, privilege}]`);
    - `changes: list[dict]` (for dry runs: `{action, securable, principal, privilege}`; not persisted).
- **Produces:** `IAccessRequestRepository`, with `PostgresAccessRequestRepository(conn)` as its implementation:
  - `create(self, **fields) -> AccessRequest`. It raises `LiveRequestExists` on the unique index.
  - `get(self, id: UUID) -> AccessRequestView | None`.
  - `list_pending_for_domains(self, domain_ids: Collection[UUID]) -> list[AccessRequestView]`. Admins pass every domain id.
  - `list_for_user(self, user_id: UUID, domain_ids: Collection[UUID]) -> list[AccessRequestView]`. It returns what the user requested, plus what grants to them or their domains.
  - `list_for_product(self, product_id: UUID) -> list[AccessRequestView]`.
  - `approved(self, product_ids: Collection[UUID] | None = None) -> list[AccessRequest]`.
  - `transition(self, id: UUID, frm: str, to: str, actor_id: UUID | None, note: str = "", expires_at: datetime | None = None) -> AccessRequest | None`.
    - It runs `UPDATE … WHERE id = $1 AND status = $frm` and returns `None` when no row changed.
    - Approving a request with `renews_id` also sets that request to `expired`, in the same transaction.
  - `expire_due(self, now: datetime) -> list[tuple[UUID, str]]`. It returns the (product, port) pairs it expired.
  - `revoke_for(self, *, user_id: UUID | None = None, domain_id: UUID | None = None, product_port: tuple[UUID, str] | None = None, reason: str) -> list[tuple[UUID, str]]`. It moves `pending` to `cancelled` and `approved` to `revoked`, with `decided_by` NULL.
  - `access_summary(self, user_id: UUID, domain_ids: Collection[UUID], product_ids: Collection[UUID]) -> dict[tuple[UUID, str], str]`. Values are `"approved"` or `"pending"` for the user or their domains; it is one query.
  - `record_states(self, rows: Iterable[GrantState]) -> None`. It upserts.
  - `states_for_product(self, product_id: UUID) -> list[GrantState]`.
  - `record_run(self, summary: RunSummary) -> None` and `latest_run(self) -> RunSummary | None`.

- [ ] **Step 1: Failing integration tests**, on Docker Postgres:
  - create, then get with its labels;
  - a live duplicate → `LiveRequestExists`;
  - **concurrency:** `asyncio.gather` two `transition(id, "pending", "approved", …)` on two connections → exactly one non-`None`;
  - approving a renewal expires its predecessor;
  - `expire_due` returns the expired pair;
  - `revoke_for(user_id=…)` cancels the pending request and revokes the approved one;
  - `access_summary` for a user with one approved request and one pending request for their domain;
  - `record_states` upsert;
  - `record_run`/`latest_run` round trip.
- [ ] **Step 2: Failing N+1 tests** in `test_n1_detection.py`. `list_pending_for_domains`, `list_for_user`, `list_for_product` and `access_summary` each issue exactly one query.
- [ ] **Step 3: Run.** Expected: they fail.
- [ ] **Step 4: Implement**, plus `get_access_request_repository` in `dependencies.py`.
- [ ] **Step 5: Run** the integration tests, `uv run pytest tests/unit -q` and `ruff check backend`. Expected: all pass.
- [ ] **Step 6: Commit** `feat(access): persist requests, grant state and reconcile runs`.

---

### Task 4: The Databricks principal of a person or a domain

**Files:** Create `backend/use_cases/data_access/__init__.py`, `backend/use_cases/data_access/principals.py`, `tests/unit/use_cases/data_access/test_principals.py`

**Interfaces:**
- **Produces:** `def databricks_principal(user: User) -> str`. It returns `getattr(user, "entra_upn", None)` when set (from Entra ID sign-in), else `str(user.email)`. This is the only place that decides it.
- **Produces:** `def domain_principal(domain: Domain, environment: str) -> str | None`. It returns `domain.databricks_identity[environment]["client_id"]` when present.

- [ ] **Step 1: Failing tests:**
  - user without `entra_upn` → email;
  - with → UPN;
  - a domain with a `dev` identity → client id for `dev`, `None` for `pro`;
  - a domain without an identity → `None`.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass).
- [ ] **Step 3: Commit** `feat(access): name a person's and a domain's Databricks principal`.

---

### Task 5: Reconciler core (pure)

**Files:** Create `backend/use_cases/data_access/reconcile_core.py`, `tests/unit/use_cases/data_access/test_reconcile_core.py`

**Interfaces:**
- **Produces:** `class Securable(NamedTuple)`, with `kind: Literal["schema", "table", "catalog"]` and `full_name: str`.
- **Produces:** `class Grant(NamedTuple)`, with `securable: Securable`, `principal: str` and `privilege: str`.
- **Produces:** `@dataclass(frozen=True) class Changes`, with `add: frozenset[Grant]`, `remove: frozenset[Grant]` and `unmanaged: frozenset[Grant]`.
- **Produces:**
  - `def desired_grants(tables: Iterable[str], principals: Iterable[str]) -> set[Grant]`. It gives `SELECT` on each three-part table and `USE_SCHEMA` on each `catalog.schema`, for each principal.
  - `def diff(desired: set[Grant], actual: set[Grant], managed: set[str]) -> Changes`. It considers only `SELECT` on tables and `USE_SCHEMA` on schemas.
    - `add` = desired − actual.
    - `remove` = actual managed − desired.
    - `unmanaged` = actual whose principal ∉ `managed`.
  - `def stop_reason(changes: Changes, managed_found: int, max_ratio: float, max_count: int) -> str | None`. It returns `f"Would remove {n} of {m} managed grants"` when `n > max_count` or `n > max_ratio * m`.

- [ ] **Step 1: Failing tests:**
  - adding to an empty actual state;
  - removing a stale managed grant;
  - never removing an unmanaged one (it is reported instead);
  - a dropped table: its `SELECT` is removed, while `USE_SCHEMA` stays because a sibling table is still desired;
  - the last table of a schema dropped → `USE_SCHEMA` removed;
  - `stop_reason` at 20% exactly (`None`), just above (a reason), 51 removals of 1000 (a reason), 0 managed found with 0 removals (`None`).
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass). This module joins the mutation-tested set if `pyproject.toml`'s `[tool.mutmut] paths_to_mutate` covers `backend/use_cases/`, as it does today.
- [ ] **Step 3: Commit** `feat(access): reconciler core with removal limits`.

---

### Task 6: Unity Catalog permissions adapter

**Files:** Create `backend/infra/unity_catalog_grants.py`, `tests/unit/infra/test_unity_catalog_grants.py`

**Interfaces:**
- **Consumes:** `DatabricksClient`, `DatabricksNotFound` and `DatabricksError` (Plan 1, Task 9).
- **Produces:** `class UnityCatalogGrants`:
  - `__init__(self, client: DatabricksClient)`;
  - `async current(self, securable: Securable) -> set[tuple[str, str]] | None`. It returns pairs `(principal, privilege)`, or `None` when the securable does not exist.
  - `async apply(self, securable: Securable, add: dict[str, list[str]], remove: dict[str, list[str]]) -> None`. It sends one `PATCH` per securable.

- [ ] **Step 1: Failing tests** (`httpx.MockTransport`):
  - the `GET` path for a table `dev.risco_x.exposicao`;
  - parsing of `privilege_assignments`;
  - `404` → `None`;
  - the `PATCH` body groups add and remove per principal;
  - empty changes → no request;
  - `500` → `DatabricksError`.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass).
- [ ] **Step 3: Commit** `feat(access): read and change Unity Catalog permissions`.

---

### Task 7: The reconcile use case

**Files:** Create `backend/use_cases/data_access/reconcile.py`, `tests/unit/use_cases/data_access/test_reconcile.py`. Modify `backend/infra/config.py` (the two limit settings) and `backend/interface/dependencies.py`.

**Interfaces:**
- **Consumes:**
  - Tasks 3–6;
  - `output_tables` (Plan 1, Task 9);
  - `IDataContractRepository.get_version_yamls`;
  - the products, domains and users repositories;
  - `domain_principal` and `databricks_principal`.
- **Produces:** `@dataclass(frozen=True) class Scope`, with `product_id: UUID` and `port_name: str | None = None`.
- **Consumes:** `RunSummary` and `GrantState` from Task 3.
- **Produces:** `class ReconcileAccess`:
  - `__init__(self, requests, products, contracts, domains, users, grants: UnityCatalogGrants | None, now: Callable[[], datetime], max_ratio: float, max_count: int)`;
  - `async run(self, scope: Scope | None = None, *, dry_run: bool = False, force: bool = False) -> RunSummary`.
- **Produces:** `get_reconcile_access()` in `dependencies.py`. `grants` is `None` when `get_databricks_client()` is `None`.

The order of a pass, when the steps are not otherwise determined:
1. **Expire.** Full and not a dry run: `requests.expire_due(now)`.
2. **Desired state.** For each product in scope, each output port with a contract, and each environment in `TARGETS`:
   - **Tables:** the port's tables from `output_tables` and the snapshots.
   - **Principals:** the approved grantees of the port, each user via `databricks_principal` and each domain via `domain_principal(env)`, plus the members of the producing domain. A `None` principal gives state `no_databricks_principal`.
3. **Managed set:** every user's principal and every domain's client ids.
4. **Actual state.** `current()` for each table and each schema. `None` gives `waiting_for_table` for the desired grants of that table, and it is never a removal.
5. **Changes.** `diff`, then `stop_reason`, applied only on full passes without `force`.
6. **Apply, unless stopped or dry run.** Apply per securable. A `DatabricksError` gives state `error` and counts in `errors`; the pass continues.
7. **Record** the states, and the run (full passes and dry runs).

When `grants is None`, the run returns `stopped=True` with `stop_reason="Databricks is not configured"`, after recording nothing.

- [ ] **Step 1: Failing tests** with in-memory fakes for the repositories and a fake `UnityCatalogGrants`:
  - approved person → `SELECT` and `USE_SCHEMA` added;
  - own-domain member added without a request;
  - revoked request → removed;
  - a table missing in `dev` → `waiting_for_table`, no removal;
  - a domain with no `pro` principal → `no_databricks_principal` for `pro`;
  - **removal limit:** 60 stale grants of 100 → stopped, nothing applied, run recorded; `force=True` → applied;
  - a scoped pass with 60 removals → applied (exempt);
  - a dry run → `changes` listed, nothing applied, nothing expired;
  - **Databricks error** on one table → `errors == 1`, other tables applied, `stopped` false;
  - expiry first: a request past `expires_at` is expired and its grants removed in the same pass;
  - **dropped table** (Review Focus 1): the port's new version lacks a table → `SELECT` removed, `USE_SCHEMA` kept;
  - unmanaged grants reported per product;
  - `grants=None` → stopped, with the message.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass). Then the unit suite and `ruff check backend`.
- [ ] **Step 3: Commit** `feat(access): reconcile approved access into Unity Catalog`.

---

### Task 8: API: requests, decisions, product access, reconcile endpoints

**Files:**
- Create: `backend/interface/routers/access_requests.py`, `backend/interface/schemas/access_request.py`, `tests/unit/interface/test_access_requests_router.py`
- Modify: `backend/interface/routers/{__init__.py,data_product.py,internal.py}`, `backend/interface/schemas/data_product.py`, `tests/unit/interface/test_data_product_router.py`

**Interfaces:**
- **Produces** the endpoints of the spec's B4, with exactly its bodies.
  - `GET /access-requests` takes `inbox: bool` or `mine: bool`.
  - Decision endpoints answer:
    - `200` with the view;
    - `403` when `can_decide` is false;
    - `409` from `next_status`, or when `transition` returns `None` (a concurrent change).
  - **After a commit,** `approve`, `revoke` and `cancel` call `ReconcileAccess.run(Scope(product_id, port))`. A reconcile exception is logged and recorded as `error` state; the response is still `200`.
- **Produces:** `GET /data-products/{id}/output-ports/{port}/access-terms` → `{roles: [{name, access, requestable, first_level_approvers}], terms: {usage, limitations, version} | null}`.
- **Produces:** `GET /data-products/{id}/access` → `{grants: [AccessRequestView…], states: [GrantState…], outside_platform: [...]}`.
  - Members of the producing domain and admins see every grant.
  - Others see only their own and their domains', and no `outside_platform`.
- **Produces:** product responses (`OutputPortModel`, `InputPortModel` in responses) gain `access: Literal["own_domain", "approved", "pending", "none", "not_requestable"]`.
  - It is computed with one `access_summary` call per list or detail.
  - On input ports it is computed for the consuming product's domain.
- **Produces:**
  - `POST /internal/access/reconcile?dry_run=` behind `require_workflow("access-reconcile.yml")`;
  - `POST /admin/access/reconcile?dry_run=&force=` (Platform Admin);
  - `GET /admin/access/reconcile/latest`.

  All return `RunSummary`.

- [ ] **Step 1: Failing router tests** (closure overrides; fake repository and reconciler):
  - **create:** for me; for my domain; with terms accepted and not; a non-read role (422 copy); a live duplicate (409); retired (409); deprecated (201 plus `warnings`);
  - **terms endpoint:** with roles and terms; without;
  - **inbox:** visibility per role;
  - **mine:** visibility;
  - **approve:** with `valid_days` 90 → `expires_at` +90 days; by the requester-owner → 403; concurrent → 409; the reconcile is called with the scope;
  - **reconcile failure:** a reconcile raising → still 200;
  - **reject:** without a note → 422;
  - **revoke and cancel:** paths;
  - **product access:** member vs consumer view;
  - **`access` per port:** in product list and detail, with one summary call (spy);
  - **internal reconcile:** no token → 401;
  - **admin reconcile:** `force` only by an admin.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass). Then the unit suite and `ruff check backend`.
- [ ] **Step 3: Commit** `feat(access): request, decide and inspect access through the API`.

---

### Task 9: Automatic revocation and membership changes

**Files:** Modify:
- `backend/interface/routers/{users.py,data_product.py,domains.py}`;
- `tests/unit/interface/{test_routers.py,test_data_product_router.py,test_domains_router.py}`.

**Interfaces:**
- **Consumes:** `revoke_for` (Task 3), `ReconcileAccess.run` (Task 7).

Each hook runs in order: revoke, reconcile, then the original action.
- **Delete a user:**
  1. `revoke_for(user_id=…, reason="User removed")`;
  2. a reconcile of every affected `(product, port)`;
  3. the delete.
- **Update a product:** for each output port removed, or whose `contract_id` became `None` or changed, `revoke_for(product_port=…, reason="Port removed or its contract changed")`, then a scoped reconcile after the save.
- **Delete a domain:** `revoke_for(domain_id=…, reason="Domain removed")`, then a reconcile of the affected pairs, then the delete.
- **Add or remove a domain member:** a scoped reconcile of every output port of that domain's products, after the change.

- [ ] **Step 1: Failing tests**, one per hook:
  - the call order is asserted (revoke before reconcile before delete; Review Focus 5);
  - a reconcile failure does not block the original action (logged).
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass).
- [ ] **Step 3: Commit** `feat(access): revoke access when its basis goes away`.

---

### Task 10: UI: port access, request modal with terms

**Files:**
- Create: `frontend/src/hooks/useAccess.ts`, `frontend/src/pages/DataProducts/PortAccess.tsx`, `frontend/src/pages/DataProducts/RequestAccessModal.tsx`, and their `*.test.tsx`
- Modify: `frontend/src/types/index.ts`, `frontend/src/pages/DataProducts/DataProductDetail.tsx`

**Interfaces:**
- **Produces types:** `PortAccessState`, `AccessRequest`, `AccessTerms`, `RoleOption`, `GrantState`, `RunSummary`.
- **Produces hooks:**
  - `useAccessTerms(productId, port, enabled)`;
  - `useRequestAccess()`;
  - `useAccessRequests(kind: 'inbox' | 'mine')`;
  - `useDecideAccessRequest()` (`{id, action, valid_days?, note?}`);
  - `useProductAccess(productId)`;
  - `useLatestReconcile()`;
  - `useReconcile()`.

  Each invalidates the product, the request lists and the product access.

- [ ] **Step 1: Failing tests.**
  - **`PortAccess`** renders the spec's chips: "Approved · read", "Pending", "No access", "Your domain", and "No contract: cannot be requested". It shows "Expires in 9 days" plus **Renew** inside the window.
  - **`RequestAccessModal`:**
    - "Me" / "My domain" (the domain select lists only domains where the user is Owner or Steward);
    - the role select from `roles` (disabled options for non-read roles, with their access shown);
    - the approver line;
    - the terms block with a required checkbox. Request stays disabled until it is ticked; with no terms it shows "The contract states no terms of use";
    - the 409/422 messages shown in the alert;
    - a contract whose roles are all non-read shows "This contract offers no read access" and no Request button.
- [ ] **Step 2: Run** `npm test -- --run <files>`. Expected: they fail.
- [ ] **Step 3: Implement.** Follow `CreateRepositoryModal.tsx` (`Modal`, `Button`, `ROW_INPUT_CLASS`). The detail page renders `PortAccess` in each output and input port row.
- [ ] **Step 4: Run** `npm test -- --run`, `npm run lint`, `npm run build`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(frontend): request access to an output port`.

---

### Task 11: UI: the Access requests page

**Files:**
- Create: `frontend/src/pages/AccessRequests/{index.tsx,DecideButtons.tsx}`, and their tests
- Modify: `frontend/src/App.tsx` (route `access-requests`), `frontend/src/components/Sidebar.tsx`, `frontend/src/components/BottomNav.tsx`, `frontend/src/components/Sidebar.test.tsx`

- [ ] **Step 1: Failing tests.**
  - **Inbox tab:** lists pending requests with product, port, grantee, reason, terms version, and requested-by.
  - **Approve** opens the validity choice: 30, 90 (selected) and 180, plus "No expiry" for admins only.
  - **Reject** requires a note.
  - **Mine tab:**
    - statuses;
    - per-table state lines (`waiting for table in dev`, `no Databricks account for …`);
    - Cancel on pending;
    - Relinquish on approved;
    - Renew in the window.
  - **Sidebar** shows "Access requests", with the inbox count badge for deciders.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass). Then lint and build.
- [ ] **Step 3: Commit** `feat(frontend): access requests inbox and history`.

---

### Task 12: UI: the product Access panel and the admin reconcile page

**Files:**
- Create: `frontend/src/pages/DataProducts/AccessPanel.tsx`, `frontend/src/pages/Admin/AccessReconcile.tsx`, and their tests
- Modify: `frontend/src/pages/DataProducts/DataProductDetail.tsx`, `frontend/src/App.tsx` (route `admin/access`), `frontend/src/components/Sidebar.tsx` (admins only)

- [ ] **Step 1: Failing tests.**
  - **`AccessPanel`** (producing domain and admins):
    - per port: grantee, since, approved by, until, Revoke, per-table state;
    - an "Outside the platform" section, read-only;
    - hidden for other users.
  - **`AccessReconcile`:**
    - the latest run summary (when, added, removed, waiting, errors, stopped plus reason);
    - **Dry run** lists the changes;
    - **Force** appears only when the latest run stopped, and asks for confirmation.
- [ ] **Step 2: Run** (fail), **implement**, **run** (pass). Then `npm test -- --run`, lint and build (coverage ≥ 80%).
- [ ] **Step 3: Commit** `feat(frontend): who reads a product, and the reconcile admin page`.

---

### Task 13: The hourly pass and Catalog Explorer's "Request access"

**Files:**
- Create: `.github/workflows/access-reconcile.yml`
- Modify: `infra/terraform/modules/unity_catalog/{main.tf,variables.tf}` (only if Plan 1, Task 1, Step 8 found support), `infra/terraform/README.md`

- [ ] **Step 1: The workflow.**
  - **Trigger and settings:** `schedule: "23 * * * *"` and `workflow_dispatch`; `permissions: {id-token: write, contents: read}`; `concurrency: access-reconcile`.
  - **Steps:**
    1. Fetch a GitHub OIDC token for `vars.PLATFORM_OIDC_AUDIENCE`, masked.
    2. `curl -fsS -X POST "$API/api/v1/internal/access/reconcile"`.
    3. Print the summary with `jq`.
    4. Exit 1 when `.stopped` is true, so the owner sees a red run.
- [ ] **Step 2: Verify** with `actionlint` (docker `rhysd/actionlint`).
- [ ] **Step 3: Catalog Explorer.**
  - **Supported:** add the access-request destination with the redirect URL `${var.platform_url}/data-products` on each catalog, then `terraform plan` (creates or updates only; the owner applies).
  - **Not supported:** record "B6 skipped: no Terraform support" in the spec's Verified Facts.
- [ ] **Step 4: Commit** `feat(access): hourly reconcile from GitHub Actions`.

---

### Task 14: Rollout, live validation and retiring `dmplt-readers`

**Files:** Modify:
- the spec (Verified Facts);
- `infra/terraform/data_plane/{main.tf,variables.tf}`;
- `infra/terraform/modules/unity_catalog/{main.tf,variables.tf}`;
- `infra/terraform/README.md`.

- [ ] **Step 1: Release.**
  1. Open the PR to `develop` with Tasks 1–13.
  2. Release `develop` → `main` (squash), with a version tag. Give the owner the `gh` merge command.
  3. Run `access-reconcile.yml` by hand: it should not stop, and it adds the own-domain grants.
- [ ] **Step 2: Live checks** (record each).
  1. A consumer requests a port of `risco` and accepts the terms. The `risco` owner approves for 30 days. The consumer runs `SELECT * FROM dev.<schema>.<table> LIMIT 1` in Databricks SQL: it succeeds.
  2. The owner revokes; the same query fails within the response time.
  3. A domain request: the consuming domain's product job reads the port (run it from `workflow_dispatch`).
  4. Set a request's `expires_at` to the past in the database. The next pass expires it and removes the grant.
  5. A manual `GRANT SELECT` to another principal shows under "Outside the platform" and survives a pass.
  6. A dry run with a temporary bug (an empty desired set, by pointing the scope at an empty product filter) shows the stop. Do this only on a dry run.
- [ ] **Step 3: Retire `dmplt-readers`.**
  1. For every name in the local `reader_user_names`, check their `access_grant_state` rows are `applied` (own domain, or approved requests).
  2. Remove `databricks_group.readers`, its member resources and `reader_user_names` from `data_plane`, and the readers grant and `readers_group` from `unity_catalog`.
  3. `plan`: expected destroys of the group, its memberships and the readers grant entry (in-place on `databricks_grants`), nothing else. The owner applies.
  4. Delete the value from the local `terraform.tfvars`.
- [ ] **Step 4: Commit** `docs: record access request live results; retire dmplt-readers`.
