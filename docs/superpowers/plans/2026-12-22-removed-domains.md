# Removed Domains Implementation Plan

**Status:** In review — PR #85 (`feat/removed-domains`), open against `develop`. Not verified until the release: the run as `dmplt-admin`, and a domain created and deleted live.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deleting a domain in the platform removes its Databricks service principal on its own, or keeps it and says why, and never blocks the other domains.

**Architecture:** The platform records each deletion and lists it, marked `removed`, to the identity workflow. Before planning, the workflow checks what each removed domain's principal owns. Terraform drops only those that own nothing, and the guard accepts a delete only for them.

**Tech Stack:** FastAPI, asyncpg, PostgreSQL (Atlas migrations), Terraform 1.9.5, GitHub Actions, Python standard library for the stack's scripts.

**Spec:** [`2026-12-22-databricks-drift-design.md`](../specs/2026-12-22-databricks-drift-design.md), Delivery 1.

## Global Constraints

- Absence from the domain list is never a reason to remove. Only a recorded deletion is.
- The backend gains no Databricks right.
- No personal data in the Actions log.
- The stack's scripts use the Python standard library only: the runner installs nothing.
- An older backend with the new stack, and an older stack with the new backend, both change nothing.
- Code comments explain the reason; they never cite this plan or its spec.
- `atlas.sum` is regenerated with Atlas 1.3.6, the version CI validates with.
- Integration tests need `TEST_DATABASE_URL` on a throwaway Postgres. Skipped is not passed.
- No attribution trailers. `git commit` needs `.venv\Scripts` on `PATH`.

## Review Focus

1. **A domain deleted before its principal existed:** cleared, with no call to Databricks (Task 3).
2. **The principal went but the report was lost:** the next run reports again instead of recreating it (Tasks 3 and 4).
3. **Two domains deleted, one still owns a schema:** only the other principal goes (Tasks 3 and 4).
4. **The schema that matters is on the second page of the listing:** still found (Task 3).
5. **A domain deleted and created again with the same name:** a new principal is created and the old one goes, in the same run (Task 4).

---

### Task 1: Record the Deletion

**Files:**
- Create: `database/migrations/20261222000002_removed_domains.sql`; modify `atlas.sum`
- Modify: `backend/domain/entities/domain.py`, `backend/domain/interfaces/domain_repository.py`, `backend/infra/repositories/domain_repository.py`, `backend/use_cases/domain/delete.py`
- Test: `tests/integration/test_removed_domains.py`, `tests/integration/odps_schema.py`, `tests/unit/use_cases/domain/test_domain_crud.py`

**Interfaces (produces):**
- `RemovedDomain(id: uuid.UUID, name: str)`, a dataclass
- `IDomainRepository.delete(domain_id, removed_by: uuid.UUID) -> bool`
- `IDomainRepository.list_removed() -> list[RemovedDomain]`: not cleared yet, oldest first
- `IDomainRepository.record_removal(domain_id, cleared: bool, holds: list[str]) -> bool`: False when no such deletion is recorded
- `DeleteDomainUseCase.execute(domain_id, removed_by) -> bool`

- [ ] **Step 1: Failing integration tests:**
  - `test_deleting_a_domain_records_it`: `delete` returns True, the domain is gone, `list_removed` returns its id and name, and `removed_by` is stored;
  - `test_deleting_an_unknown_domain_records_nothing`;
  - `test_a_domain_still_in_use_is_neither_deleted_nor_recorded`: `ValueError`, the domain still there, `list_removed() == []`;
  - `test_a_held_domain_stays_listed_with_what_it_holds`;
  - `test_a_cleared_domain_is_no_longer_listed`, and reporting it twice still returns True;
  - `test_recording_an_unknown_removal_is_false`;
  - `test_the_record_outlives_the_person`: deleting the user sets `removed_by` to NULL;
  - `test_the_rollback_drops_the_table`.
- [ ] **Step 2: Run** `pytest tests/integration/test_removed_domains.py -q`. Expected: fails, no such migration.
- [ ] **Step 3: Migration.** `catalog.removed_domains`: `id UUID PRIMARY KEY` (no foreign key: the row it named is gone), `name TEXT NOT NULL`, `removed_by UUID REFERENCES iam.users(id) ON DELETE SET NULL`, `removed_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `holds JSONB NOT NULL DEFAULT '[]'`, `cleared_at TIMESTAMPTZ`. Grant `SELECT, INSERT, UPDATE` to `app_user`. Commented rollback.
- [ ] **Step 4: Repository.** `delete` is one statement, `WITH gone AS (DELETE … RETURNING id, name) INSERT INTO catalog.removed_domains … SELECT … FROM gone`, so neither half happens alone.
- [ ] **Step 5:** regenerate `atlas.sum`, run the tests. Expected: all pass, none skipped. Commit.

### Task 2: Tell the Workflow

**Files:**
- Modify: `backend/interface/routers/internal.py`, `backend/interface/routers/domains.py`, `backend/interface/schemas/domain.py`
- Test: `tests/unit/interface/test_internal_router.py`, `tests/unit/interface/test_domains_router.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `GET /internal/domains` → `[{"id", "slug", "removed": bool}]`, live domains first.
- Produces: `PUT /internal/domains/{id}/removal` with `{"cleared": bool, "holds": [str]}` → 204; 404 when no deletion is recorded; 422 when `cleared` comes with holds.

- [ ] **Step 1: Failing tests:** the list marks removed domains; the removal is stored as sent; 404; 422; 401 without a token. For `DELETE /domains/{id}`: it passes the caller's id, dispatches `domain-identities.yml` after the delete, does not dispatch on 404 or 409, and answers 204 with a logged warning when the dispatch fails.
- [ ] **Step 2: Run** both files. Expected: the new tests fail.
- [ ] **Step 3: Implement,** then run again. Expected: pass. Commit.

### Task 3: What a Removed Domain Still Owns

**Files:**
- Create: `infra/terraform/domain_identities/removable.py`, `tests/unit/infra/test_removable.py`

**Interfaces (produces):**
- `principals(state: dict) -> dict[str, str]`: domain id to client id, from `terraform show -json`
- `holdings(clients: set[str], get: Callable[[str, dict], dict]) -> dict[str, list[str]]`: client id to lines such as `schema dev.risco_x` and `job 12 dp-risco-x`
- `removals(domains: list[dict], state: dict, get) -> dict[str, dict]`: removed domain id to `{"cleared": bool, "holds": [str]}`, the body Task 2 accepts
- CLI: `python removable.py domains.json state.json` prints that mapping; reads `DATABRICKS_HOST` and `DATABRICKS_TOKEN`; exits non-zero on any API error

- [ ] **Step 1: Failing tests:** owns nothing; owns a schema; created a job; runs a job someone else created; two removed domains, one holding; never had a principal, and no removed domain at all (both make no API call); every list read to its last page; system catalogs skipped; a list without `removed` (older backend) removes nothing; an API error propagates.
- [ ] **Step 2: Run,** expect an import error. **Step 3: Implement.** The jobs list does not carry who a job runs as, so read each job. **Step 4: Run,** expect pass. Commit.

### Task 4: Remove Only Those

**Files:**
- Modify: `infra/terraform/domain_identities/{plan_guard.py,main.tf,variables.tf,outputs.tf,report.sh}`, `.github/workflows/domain-identities.yml`, `infra/terraform/README.md` (section 6)
- Create: `infra/terraform/domain_identities/check_removed.sh`
- Test: `tests/unit/infra/test_plan_guard.py`

**Interfaces:**
- Consumes: Task 3's CLI, Task 2's endpoints.
- Produces: `classify(plan, removable: Collection[str] = ()) -> Verdict(blocked, review, creates, removes)`; CLI `python plan_guard.py plan.json ['["<domain id>"]']`; the variable `removable_domains` (list of ids, default empty).

- [ ] **Step 1: Failing guard tests:** the four deletes of a removable domain are `auto`; the same without the list are `blocked`; another domain's delete in the same plan is `blocked`; a replace of a removable domain is `blocked`; another resource name or type is `blocked`; delete plus create is `auto`; delete plus update is `review`.
- [ ] **Step 2: Implement the guard.** Match the whole address against the four the stack declares per domain. Run. Expected: pass.
- [ ] **Step 3: The stack.** A domain leaves `for_each` only when it is both marked `removed` and in `removable_domains`. Drop both `prevent_destroy`.
- [ ] **Step 4: The scripts and the workflow.** `check_removed.sh` runs after `init` in both jobs, writes `removals.json` and exports `TF_VAR_removable_domains`. `report.sh` skips removed domains when reporting identities, then sends each removal, naming what is held as a warning.
- [ ] **Step 5: Verify** with `terraform fmt -check`, `validate`, `actionlint`, `shellcheck`, and a mocked `terraform test` (not committed) with one live, one removable, one held and one vanished domain.
- [ ] **Step 6: README section 6,** then the whole suite. Commit.

### Task 5: Verify and Open the PR

- [ ] Run `removable.py` read-only against the live workspace.
- [ ] Full backend suite, `ruff check backend`, `ruff format --check`.
- [ ] Push and open the PR against `develop`, naming what is not verified until release: the run as `dmplt-admin`, and one domain created and deleted live.
