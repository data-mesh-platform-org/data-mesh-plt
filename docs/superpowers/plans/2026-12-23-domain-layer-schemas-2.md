# Domain Layer Schemas, Delivery 2: Implementation Plan

**Status:** Implemented (#94) and live since v0.9.0 (2026-12-23); the templates are in `dmplt-tech-scaffolds#5`, and the products in `dp-riscos-scr-credito#3` and `dp-cartoes-exposicao-cartoes#2`. Each product's job ran once: both tables are in their domain's gold schema, and Cartoes reads the one of Riscos. The removal limit stopped the access reconciliation, as expected, and the pass went through after a review. Not verified yet: that `dmplt.product` stays on a table after a second run on Databricks, and that another domain's reader cannot open a silver table.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A product writes each table in its domain's schema for that table's layer: contracts in gold, working tables in silver, raw data in bronze.

**Architecture:** The platform's convention moves from one schema per product to the domain's `g_` and `s_` schemas, and access to a shared schema is decided by the port's contract instead of by who owns the schema. The repository receives the bronze and silver schemas and the product's id in `ports.json`. The templates get a helper that names, records and protects working tables. The existing products move with one PR each.

**Tech Stack:** FastAPI, React with Vitest, cookiecutter, PySpark 4.0 and Scala 2.13 on Spark 4.0 (Delta on Databricks).

**Spec:** [`2026-12-23-domain-layer-schemas-design.md`](../specs/2026-12-23-domain-layer-schemas-design.md), Delivery 2.

## Global Constraints

- Contract table: `<env>.g_<domain>.<contract table>`. Output without a contract: `<env>.s_<domain>.<port>`. Working table: `s_`. Raw table or volume: `b_`. `<domain>` is the domain's stored `schema_name`, never its present name.
- A contract that declares a Databricks server for an environment decides the location there.
- No table name carries the product. The property `dmplt.product` holds the product's id; a volume holds it in its comment.
- `SELECT` is granted on tables only, never on a schema. Bronze and silver open to nobody through the platform.
- Existing contracts are not edited.
- Shared schemas are never created by a job; the personal `sandbox` creates its own `<schema>_<you>`.
- Product jobs cost money: the owner authorizes each run.
- Code comments explain the reason; they never cite this plan or its spec. No attribution trailers.

## Decided Here

- **A draft contract still opens gold to its own domain's members**, as a product's own schema does today. Requests already need a published contract.
- **The layer schemas of a deleted domain stay closed** while their record exists.
- **"Move to domain identity" goes away:** the three scaffolded repositories (`scr-credito`, `previsao-credito`, `exposicao-cartoes`) already deploy as their domain.
- **The helper creates the table before the first write**, with the property, so a job that dies halfway never leaves a table that records no product. It writes the property and the comment again after each overwrite.

## Review Focus

1. **A domain renamed after its schemas were created:** outputs, and inputs of other domains, still name the old schema (Task 1).
2. **A contract whose server names another domain's gold, or any bronze or silver, in other letter case or with quotes:** no access (Task 2).
3. **A product without a repository whose contract already names the domain's gold**, as every new contract will: no access until it has one (Task 2).
4. **A person who removed the filled servers, then changes the domain:** they do not come back (Task 5).
5. **A silver table that records no product**, made by hand: refused, saying how to claim it, and nothing is written (Tasks 6 and 7).

---

### Task 1: Locations by Layer

**Files:**
- Create: `backend/domain/layers.py`
- Modify: `backend/domain/entities/data_product.py`, `backend/infra/repositories/data_product_repository.py`, `backend/use_cases/data_product/locations.py`, `scaffold.py`, `backend/use_cases/data_access/port_tables.py` and its callers
- Test: `tests/unit/use_cases/data_product/test_locations.py`, `test_scaffold.py`, `tests/integration/` for the product query

**Interfaces (produces):**
- `BRONZE, SILVER, GOLD`; `layer_schema(layer: str, domain_schema: str) -> str`
- `DataProduct.domain_schema: str`, `ProductRef.domain_schema: str`, `ContractSummary.domain_id: uuid.UUID | None`
- `output_tables(product, snapshots) -> dict[str, list[TableLocation]]`: no `repo` argument, since the repository no longer names the schema

- [x] **Step 1: Failing tests:** one per row of the names table; a contract's server wins for its environment only; an input lives in its producer's gold; two outputs with one table name get two tables; a domain whose `domain_schema` is not its name.
- [x] **Step 2:** run them, expect failures; implement; run the unit and integration suites. Commit.

### Task 2: Access to a Shared Schema

**Files:** modify `backend/use_cases/data_access/table_trust.py`, `reconcile.py`, `backend/interface/routers/access_requests.py`; test `test_reconcile.py`, `test_access_requests_router.py`, new `test_table_trust.py`

**Interfaces (produces):** `TableTrust(products, published, domains)`, where `domains` are the live and the removed ones, each with `id` and `schema_name`

- [x] **Step 1: Failing tests:** one per row of the spec's access table, for a live and for a removed domain; the location written as `` DEV.`G_Riscos`.x ``; a product without a repository; a draft contract in its own domain's gold.
- [x] **Step 2:** run, implement, run. Commit.

### Task 3: One Product per Table

**Files:** modify `backend/interface/routers/product_repository.py`, `locations.py`; test `test_product_repository_router.py`

**Interfaces (produces):** `written_by_another(product, others, snapshots) -> tuple[str, str] | None`: the location and the other product's name

- [x] **Step 1: Failing tests:** `409` `dev.g_riscos.x is already written by scr-credito`, before anything is rendered or created; another product without a repository does not count; neither does the product itself.
- [x] **Step 2:** run, implement, run. Commit.

### Task 4: What the Repository Receives

**Files:** modify `scaffold.py`; remove the `repository/domain-identity` endpoint, its hook, its button and their tests; test `test_scaffold.py`, `test_scaffold_renderer.py`

**Interfaces (produces):** in `ports`: `"product_id": "<uuid>"` and `"schemas": {"bronze": {"dev": "dev.b_riscos", "pre": …, "pro": …}, "silver": {…}}`

- [x] **Step 1: Failing test** for the two keys; the template pinned today still renders with them.
- [x] **Step 2:** implement, run both suites. Commit.

### Task 5: The New Contract's Servers

**Files:** modify `frontend/src/pages/DataContracts/DataContractForm.tsx`, `contractMetadata.ts`; test `DataContractForm.test.tsx`, `contractMetadata.test.ts`

**Interfaces (produces):** `goldServers(domainSchema: string): ContractServer[]`: `dev`, `pre` and `pro`, type `databricks`

- [x] **Step 1: Failing tests:** choosing a domain fills three servers with `g_<schema_name>`; another domain refills them; edited or removed ones stay as the person left them; an existing contract is never filled.
- [x] **Step 2:** run, implement, `npm test`, lint and build. Commit.

### Task 6: The Python Template

**Files (in `dmplt-tech-scaffolds`):** create `pipeline/working.py`, `tests/unit/test_working.py`; modify `tables.py`, `main.py`, `transform.py`, `cookiecutter.json`, `hooks/pre_gen_project.py`, fixtures, READMEs

**Interfaces (produces):**
- `Working(spark, target, user="")`: `.name(layer, name) -> str`, `.save(df, layer, name, description) -> str`, `.claim(df, layer, name, description) -> str` for other write modes, `.volume(name, description) -> str` giving the mount path in bronze
- `ready(spark, schema, target)`: creates a sandbox schema, refuses a missing shared one
- `record(spark, table, description)`: property and comment

- [x] **Step 1: Failing tests** on local Spark: a new table records the product and the description; the product's own is replaced, with new columns too; another product's, and one that records none, are refused and keep their rows; an empty description is refused; a missing shared schema fails and names the domain's identity; the sandbox creates its own; the volume's statements.
- [x] **Step 2:** implement; render every variant of the CI matrix and run its lint and tests. Check on Delta 4.0 that the property survives an overwrite or is written again. Commit.

### Task 7: The Scala Template

The same interface in `Working.scala`, with the same tests in `WorkingSpec.scala`. Render the CI matrix; run `scalafmtCheckAll coverage test`. Commit.

### Task 8: The Existing Products

One PR in each repository; none is merged, and no job runs, before the owner says so.

- [x] `dp-riscos-scr-credito`: output to `g_riscos`, the volume `arquivos_bcb` to `b_riscos`, no schema created in `dev`.
- [x] `dp-cartoes-exposicao-cartoes`: input from `g_riscos`, output to `g_cartoes`.
- `dp-riscos-previsao-credito` stays as it is: the product is deprecated on the platform, and its code is still the empty skeleton.

### Task 9: Documentation

`docs/superpowers/README.md`, the spec's Status, `infra/terraform/README.md` where it names the old convention.

---

## Rollout

Each step waits for the one before.

1. Merge the templates' PR and note its commit.
2. Merge and release the platform. From here to step 4, access to the old tables of the existing products is removed by the next reconciliation.
3. Set `scaffolds_ref` to that commit in the `github_org` stack, apply it, and deploy the backend again (the backend reads it at deploy).
4. Merge `scr-credito`, run its job **(owner's authorization)**, then a dry run of the access reconciliation and the real one. Merge `exposicao-cartoes`, run it **(owner's authorization)**. The first run of `scr-credito` loads only the newest month unless `dat_ref_carga` asks for a range.
5. **Live checks:** the tables are where the names table says; `dmplt.product` is on them after a second run; a reader of another domain opens gold and not silver.

**Rolling back the platform:** the old release looks for tables in the products' schemas, which still hold the data until Delivery 3 drops them.
