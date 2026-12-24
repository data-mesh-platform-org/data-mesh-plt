# Domain Layer Schemas, Delivery 1: Implementation Plan

**Status:** Implemented (#92) and live since v0.8.0 (2026-12-23). The first run created the schemas of the existing domains, and a second one changed nothing. A domain created later the same day got its nine schemas and its principal. Not verified yet: deleting a domain on the platform (see Rollout).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A domain is born with its bronze, silver and gold schemas in `dev`, `pre` and `pro`, together with its Databricks principal, and loses them on its own once it is deleted and they are empty.

**Architecture:** The platform fixes the domain's part of the schema names when the domain is created and lists it to the identity workflow. The stack `domain_identities` creates one `databricks_schema` per domain, catalog and layer. The guard and the ownership check learn that a deleted domain's empty layer schemas go with it.

**Tech Stack:** FastAPI, asyncpg, PostgreSQL 16 (Atlas migrations), Terraform 1.9.5 with `databricks ~> 1.146`, Python standard library for the stack's scripts, React with Vitest.

**Spec:** [`2026-12-23-domain-layer-schemas-design.md`](../specs/2026-12-23-domain-layer-schemas-design.md), Delivery 1.

## Global Constraints

- Schema names are `b_<name>`, `s_<name>` and `g_<name>`, in the catalogs `dev`, `pre` and `pro`. `<name>` is the domain's slug with `-` as `_`, and never changes.
- `force_destroy = false`. No `databricks_grants` on any schema.
- Owner: the domain's principal in `dev`; the default in `pre` and `pro`.
- Absence from the domain list is never a reason to remove. Every replace stays blocked.
- Not knowing is not empty: an API error fails the run.
- The Actions log is public: counts of what a schema holds, never names of tables.
- An older backend with the new stack, and an older stack with the new backend, both change nothing.
- The stack's scripts use the Python standard library only.
- Code comments explain the reason; they never cite this plan or its spec.
- Integration tests need `TEST_DATABASE_URL` on a throwaway Postgres. Skipped is not passed.
- No attribution trailers. `git commit` needs `.venv\Scripts` on `PATH`.

## Review Focus

1. **A domain deleted before this version and still holding its principal:** it never had layer schemas, so none are created for it, and a live domain of the same name is not refused because of it (Tasks 1, 2 and 3).
2. **A layer schema dropped by hand before its domain is deleted:** the check skips it instead of failing every run (Task 4).
3. **A table in `pre` or `pro`, where the principal owns nothing:** the domain is still held (Task 4).
4. **A domain renamed, then a new one created with the old name:** refused, naming the renamed domain (Task 2).
5. **A domain deleted and created again before the workflow runs:** refused with what to wait for, instead of an apply that fails for every domain (Task 2).

---

### Task 1: The Domain Keeps Its Schema Name

**Files:**
- Create: `database/migrations/20261223000002_domain_schema_names.sql`; modify `atlas.sum`
- Modify: `backend/domain/naming.py`, `backend/domain/entities/domain.py`, `backend/domain/interfaces/domain_repository.py`, `backend/infra/repositories/domain_repository.py`, `backend/use_cases/data_product/locations.py`
- Test: create `tests/integration/test_domain_schema_names.py`; modify `tests/integration/odps_schema.py`, `test_removed_domains.py`, `test_domain_repository_identity.py`, `test_domain_repository_members.py`, `test_domain_roles.py`

**Interfaces (produces):**
- `snake(text: str) -> str` in `backend/domain/naming.py`, moved from `locations.py`
- `Domain.schema_name: str`; `RemovedDomain(id, name, schema_name: str | None)`
- `IDomainRepository.create(name, description, owner_id)` unchanged: it stores `snake(name)`
- `run_domain_schemas(conn)` and `DOMAIN_SCHEMAS_SQL` in `tests/integration/odps_schema.py`

- [ ] **Step 1: Failing tests** in `test_domain_schema_names.py`:
  - `test_existing_domains_are_named_as_slugify_names_them`: insert `Riscos`, `Exposição de Crédito`, `  Cartões & Débito!  `, `ＡＢＣ`, `Ação №5` before the migration; afterwards each `schema_name == snake(name)`;
  - `test_two_domains_with_one_schema_name_stop_the_migration`: `Coração` and `Coracao` raise `UniqueViolationError`;
  - `test_a_domain_deleted_before_has_no_schema_name`: the row stays `NULL`;
  - `test_a_new_domain_gets_its_schema_name`: `create("Exposição de Crédito")` gives `exposicao_de_credito`, read back by `get_by_id` and `list`;
  - `test_renaming_a_domain_keeps_its_schema_name`;
  - `test_a_deleted_domain_keeps_its_schema_name`: `list_removed() == [RemovedDomain(id, name, "meu_coracao")]`;
  - `test_the_rollback_drops_the_columns`.
- [ ] **Step 2: Run** them. Expected: fail, no such migration.
- [ ] **Step 3: Migration.** On `catalog.domains`: `schema_name TEXT`, filled, then `NOT NULL`, `UNIQUE` and `CHECK (schema_name ~ '^[a-z0-9]+(_[a-z0-9]+)*$')`. On `catalog.removed_domains`: `schema_name TEXT`, nullable, not filled: a domain deleted before had no layer schemas. Commented rollback.
- [ ] **Step 4: Repository.** `create` inserts it, the rich select reads it, `delete` copies it in its one statement, `list_removed` returns it. `update` never touches it.
- [ ] **Step 5:** regenerate `atlas.sum`; run the integration suite. Expected: all pass, none skipped. Commit.

### Task 2: Refuse a Taken Name, Tell the Workflow and the Screen

**Files:**
- Modify: `backend/use_cases/domain/names.py`, `backend/interface/schemas/domain.py`, `backend/interface/routers/internal.py`, `backend/interface/routers/domains.py`
- Test: `tests/unit/use_cases/domain/test_create_domain.py`, `test_domain_crud.py`, `tests/unit/interface/test_internal_router.py`, `test_domains_router.py`

**Interfaces:**
- Consumes: `snake`, `Domain.schema_name`, `RemovedDomain.schema_name`
- Produces: `schema_name` in each item of `GET /internal/domains` (`null` for a domain deleted before Task 1's migration) and in every domain response; `check_domain_name(repository, name, domain_id=None)` with the same signature

- [ ] **Step 1: Failing tests:**
  - creating `Riscos` is refused with `DomainNameTaken` naming `Crédito` when that domain's `schema_name` is `riscos`;
  - creating `Riscos` is refused naming the deleted `Riscos` while `list_removed` lists it with `schema_name="riscos"`, and accepted when it lists it with `None`;
  - renaming a domain to `Riscos` never looks at schema names;
  - `GET /internal/domains` returns `schema_name` for live and removed domains, `null` included; `GET /domains` returns it.
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement.** The two new checks run only for a new domain (`domain_id is None`), after the slug check. Contracts synchronized from GitHub create domains through the same function.
- [ ] **Step 4:** run the unit suite. Expected: pass. Commit.

### Task 3: The Stack Creates the Schemas

**Files:**
- Modify: `infra/terraform/domain_identities/main.tf`, `providers.tf`

**Interfaces (produces):** `databricks_schema.domain["<domain id>/<catalog>/<layer>"]`, with `<layer>` one of `bronze`, `silver`, `gold`

- [ ] **Step 1: Provider** `databricks.workspace`: `host = local.platform.workspace_url`, `auth_type = "azure-cli"`, the same tenant.
- [ ] **Step 2: Resource**, with the owner, `force_destroy` and names of the Global Constraints, and a comment per layer that does not name the domain. A domain whose `schema_name` is missing or null gets none. `depends_on` the workspace assignment, so the principal is known to the workspace before it owns anything and outlives its schemas on the way out.
- [ ] **Step 3: Verify** in a scratch copy: `terraform fmt -check`, `terraform validate`, and a `terraform test` with mocked providers that asserts: nine schemas for a domain with a name; their names and catalogs; owner set only in `dev`; none for a missing or null `schema_name`; none for a removable domain. Expected: pass. Commit.

### Task 4: A Deleted Domain's Empty Schemas Go With It

**Files:**
- Modify: `infra/terraform/domain_identities/removable.py`, `plan_guard.py`
- Test: `tests/unit/infra/test_removable.py`, `test_plan_guard.py`

**Interfaces:**
- Consumes: Task 3's resource addresses, in the plan and in the state
- Produces: `layer_schemas(state) -> dict[str, str]`, full schema name to domain id; `holdings(owners: dict[str, str], layers: dict[str, str], get) -> dict[str, list[str]]`, keyed by domain id

- [ ] **Step 1: Failing guard tests:** a removable domain's four resources and nine schemas are `auto`; the same schemas without a record are `blocked`; a schema's replace is `blocked` even for a removable domain; `databricks_schema.domain["d1"]`, `databricks_schema.domain["d10/dev/gold"]` and `databricks_schema.other["d1/dev/gold"]` are `blocked` with `d1` removable.
- [ ] **Step 2: Failing `removable` tests:** nine empty layers are cleared; `schema dev.g_riscos (3 tables)`; one with only a volume; one of each kind, `(1 table, 1 view, 1 volume, 1 function, 1 model)`; a table in `pre.g_riscos` that the principal does not own; an old product schema still holds, empty or not; a layer schema missing from the workspace is skipped; a live domain's full layers hold nobody; every list read to its last page; an API error on a listing fails.
- [ ] **Step 3: Run** both. Expected: fail.
- [ ] **Step 4: Implement.** Layer schemas are found by name among the schemas each catalog lists, whoever owns them. Contents come from `tables`, `volumes`, `functions` and `models` under `/api/2.1/unity-catalog`, with `include_browse=true`.
- [ ] **Step 5:** run them. Expected: pass. Commit.

### Task 5: The Screen

**Files:**
- Create: `frontend/src/lib/layers.ts`, `frontend/src/lib/layers.test.ts`, `frontend/src/components/LayerSchemas.tsx`, `frontend/src/pages/Domains/DomainPanel.test.tsx`
- Modify: `frontend/src/types/index.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/pages/Profile.tsx`, `frontend/src/pages/Domains/DomainPanel.tsx`, `frontend/src/pages/Profile.test.tsx`

**Interfaces (produces):** `schemaNameFor(domainName: string): string`; `layerSchemas(schemaName: string): { layer: string; schema: string }[]`; `<LayerSchemas schemaName />`

- [ ] **Step 1: Failing tests:** `schemaNameFor('Exposição de Crédito') === 'exposicao_de_credito'`; the new domain form shows `b_risk`, `s_risk`, `g_risk` and "These names do not change later" once a name is typed, nothing while it is empty or has no letter or digit, and nothing when editing; the panel lists the domain's own `schema_name`, not one made from its present name.
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement**, then `npm test`, `npm run lint`, `npm run build`. Expected: pass. Commit.

### Task 6: Documentation

**Files:**
- Modify: `infra/terraform/README.md` (§5, §6), `.github/workflows/domain-identities.yml` (header), `docs/superpowers/README.md`, the spec's Status

- [ ] **Step 1:** §6 says what the stack creates, what holds a deleted domain, what to do when a schema already exists (import it), and records `schema_name` in the recovery `INSERT`; without it a held domain's schemas would be planned for deletion and block the run.
- [ ] **Step 2:** add the spec's row to the table. Commit.

## Rollout

1. Merge and release. The backend migrates before it serves. The migration stops if two live domains share a slug, which has been refused at creation since v0.6.1: check before releasing.
2. The push to `main` also starts the identity workflow, maybe before the new backend is up. It then plans no schema; the next run, daily or by hand, creates them.
3. **Live checks, with the owner:** the four items under "Verify First" that concern this delivery (1 to 3), then a throwaway domain created (nine schemas) and deleted (none left).

**Rolling back the backend:** creating a domain fails until it is forward again (`schema_name` is required), and identity runs are blocked, since the older list has no `schema_name`. Nothing is lost.
