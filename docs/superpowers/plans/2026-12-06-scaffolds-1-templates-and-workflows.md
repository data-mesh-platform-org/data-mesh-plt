# Scaffolds Plan 1: Templates v2 and Reusable Workflows v2 Implementation Plan

**Status:** Runs in `dmplt-tech-scaffolds` and `dmplt-gh-workflows`, outside this repository; the platform renders `dmplt-tech-scaffolds` at `SCAFFOLDS_REF` (default `v2.0.0`).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Python and Scala scaffolds render from the platform's context into products that respect ODPS and ODCS, and make the reusable workflows validate `odps.yaml` and reach Databricks through GitHub OIDC.

**Architecture:** `dmplt-tech-scaffolds` v2.0.0 takes a context the platform builds (names, ports with contract tables and Unity Catalog locations, tier). The template never models ODPS: the platform writes `odps.yaml` and `.dmplt/platform.yaml` next to the rendered files. `dmplt-gh-workflows` v2 validates `odps.yaml` against the official schema, reads the tier from `.dmplt/platform.yaml`, and authenticates to Databricks with `github-oidc`.

**Tech Stack:** cookiecutter ≥ 2.6, Python 3.12 + uv + ruff + pytest + PySpark/Polars, Scala 2.13 + sbt + Spark 4.0 + ScalaTest, GitHub Actions reusable workflows, Databricks CLI.

**Spec:** `docs/superpowers/specs/2026-12-05-product-scaffolds-design.md` (sections 4, 5, 10, 11)

**Plans in this series:** 1 (this one) → `2026-12-06-scaffolds-2-databricks-oidc.md` → `2026-12-06-scaffolds-3-platform.md`. The next phase, where CI reads the tier and the contracts from the platform, is recorded in the spec's "Next Phase" section and gets its own plan after this series.

## Global Constraints

- Repositories: `D:\Projetos\GitHub\dmplt-tech-scaffolds` and `D:\Projetos\GitHub\dmplt-gh-workflows`. Both remotes still point at `GuhBrando/...`. Before the first push, run `git remote set-url origin https://github.com/data-mesh-platform-org/<repo>.git`.
- Each repository gets one branch, `feat/v2`, and one PR to `main`. Tag after the merge: scaffolds `v2.0.0`; workflows `v2.0.0` plus the floating tag `v2`. `v1` stays untouched.
- `ci_workflows_repo` default: `data-mesh-platform-org/dmplt-gh-workflows`. Callers use `@v2`.
- Bundle targets are exactly `dev`, `sandbox`, `pre`, `pro`. The `prod` target goes. `dev` has **no** `mode: development`.
- OIDC environment variables are exactly `DATABRICKS_AUTH_TYPE: github-oidc` and `DATABRICKS_CLIENT_ID: ${{ vars.DATABRICKS_DEV_CLIENT_ID }}`. No `DATABRICKS_TOKEN` anywhere.
- Every job that reaches Databricks runs in `environment: dev`, which gives the OIDC subject `repository_owner:data-mesh-platform-org:environment:dev`.
- Callers grant `permissions: {id-token: write, contents: read}`.
- `product.yaml`, `scripts/validate_product.py` and input version ranges are removed from both templates.
- Commit messages carry no Claude or Claude Code attribution.

## Review Focus

- **An output port without a contract** (ODPS rule 2) renders a table named after the port and still passes CI. Python Task 2 and Scala Task 4 render one in the sample.
- **An input port with no known location** (`locations` empty) renders, and `location()` raises a message naming the port. It must not write to a wrong table. Tests in Tasks 1 and 4.
- **A product with zero input ports** renders and runs. Tests in Tasks 2 and 4.
- **Port and column names that are not identifiers** (`exposicao-credito`, `Data Ref`) still produce valid Python and Scala identifiers. Sample in Task 1.
- **A missing `.dmplt/platform.yaml`** (a hand-rendered repository) fails CI with a message naming the file, not a Python traceback. Test in Task 5.

---

## The Context Contract

Plan 3 builds exactly this, and the templates consume exactly this. The defaults in each `cookiecutter.json` **are** the sample context: rendering with `--no-input` must produce a product that passes its own CI.

| Key | Type | Python | Scala | Meaning |
|---|---|---|---|---|
| `product_name` | str | ✓ | ✓ | Display name |
| `product_slug` | str, kebab | ✓ | ✓ | `slugify(name)` from the platform |
| `domain` | str, kebab | ✓ | ✓ | `slugify(domain)` |
| `repo_name` | str | ✓ | ✓ | Platform's repository name; the output folder is `{{cookiecutter.repo_name}}` |
| `product_id` | str, UUID | ✓ | ✓ | Platform product id |
| `description` | str | ✓ | ✓ | `description.purpose` |
| `owner_email` | str, may be `""` | ✓ | ✓ | Failure notifications, commented out when empty |
| `tier` | choice `"3","2","1","4"` | ✓ | ✓ | Local convenience gates only; CI reads `.dmplt/platform.yaml` |
| `databricks_host` | str, `https://…` | ✓ | ✓ | Workspace URL for every target |
| `ci_workflows_repo` | str | ✓ | ✓ | `data-mesh-platform-org/dmplt-gh-workflows` |
| `ports` | dict | ✓ | ✓ | See below |
| `engine` | choice `pyspark`, `polars` | ✓ | | |
| `product_template` | choice `pipeline`, `ml-model` | ✓ | | Replaces `product_type`; not `template`, which cookiecutter reserves for nested templates |
| `python_version` | str | ✓ | | `3.12` |
| `organization` | str | | ✓ | Root package, default `dmplt` |
| `scala_version`, `spark_version`, `databricks_runtime_version` | str | | ✓ | v1 defaults kept |

`ports` shape (`key` is always `<snake(port)>__<table name>`; `locations` maps `dev`, `pre`, `pro` to `catalog.schema.table`, and an empty string means unknown):

```json
{
  "outputs": [
    {"port": "exposicao-credito", "contract_id": "5b0c…", "version": "1.0.0",
     "tables": [{"key": "exposicao_credito__exposicao_credito", "name": "exposicao_credito",
                 "columns": [{"name": "id", "logical_type": "string", "required": true}],
                 "locations": {"dev": "dev.risco_exposicao_credito.exposicao_credito",
                               "pre": "pre.risco_exposicao_credito.exposicao_credito",
                               "pro": "pro.risco_exposicao_credito.exposicao_credito"}}]},
    {"port": "alerta-limite", "contract_id": "", "version": "",
     "tables": [{"key": "alerta_limite__alerta_limite", "name": "alerta_limite", "columns": [],
                 "locations": {"dev": "dev.risco_exposicao_credito.alerta_limite", "pre": "…", "pro": "…"}}]}
  ],
  "inputs": [
    {"port": "cadastro", "contract_id": "9a1e…", "version": "2.1.0", "external": false,
     "tables": [{"key": "cadastro__cadastro_clientes", "name": "cadastro_clientes", "columns": [],
                 "locations": {"dev": "", "pre": "", "pro": ""}}]},
    {"port": "core-bancario", "contract_id": "", "version": "", "external": true, "tables": []}
  ]
}
```

Columns use ODCS `logicalType` values verbatim. Templates map them to Spark as follows; any other value (`object`, `array`, `time`, empty) maps to string with a `# TODO` comment in the generated code.

| ODCS | Spark |
|---|---|
| `string` | `StringType` |
| `integer` | `LongType` |
| `number` | `DoubleType` |
| `boolean` | `BooleanType` |
| `date` | `DateType` |
| `timestamp` | `TimestampType` |

A table with `columns: []` gets one column, `id: string`, and a `TODO` saying the contract declares no columns.

---

### Task 1: Python template v2 — context, tables and contract test

**Files** (under `python-data-product/`):
- Modify: `cookiecutter.json`; rename the folder `{{cookiecutter.__repo_name}}` → `{{cookiecutter.repo_name}}`; `hooks/pre_gen_project.py`
- Delete: `…/product.yaml`, `…/scripts/validate_product.py`, `…/tests/contract/test_product_descriptor.py`
- Create: `…/pipeline/tables.py`, `…/pipeline/contracts.py`, `…/tests/unit/test_tables.py`, `…/tests/contract/test_odps_ports.py`
- Create (repo root): `fixtures/python/odps.yaml`, `fixtures/python/platform.yaml`, `scripts/render.py`

**Interfaces:**
- Produces, in the generated package:
  - `pipeline.tables`: `Column(name: str, logical_type: str, required: bool)` and `Table(key: str, port: str, name: str, columns: tuple[Column, ...], locations: dict[str, str])`, both frozen dataclasses. `OUTPUTS: tuple[Table, ...]`, `INPUTS: tuple[Table, ...]`, `EXTERNAL_INPUTS: tuple[str, ...]` (port names). `location(table: Table, target: str, user: str = "") -> str`.
  - `pipeline.contracts`: `OUTPUT_CONTRACTS: tuple[tuple[str, str], ...]` ((contract_id, version) of each output port with a contract).
- Produces at the repo root: `scripts/render.py <template-dir> <out-dir> [--set key=value ...]`. It renders with cookiecutter `no_input=True` and the overrides, then copies `fixtures/<python|scala>/odps.yaml` to `<out>/<repo_name>/odps.yaml` and `fixtures/<…>/platform.yaml` to `<out>/<repo_name>/.dmplt/platform.yaml`. Plan 2 uses it for the smoke repository.

- [ ] **Step 1: Write `cookiecutter.json` with the context contract**, defaults as in the sample above (`product_id` a fixed UUID, `repo_name` `dp-risco-exposicao-credito`). Keep `package_name` derived: `{{ cookiecutter.product_slug.replace('-', '_') }}`. Remove `__repo_name`, `owner_name`, `catalog`, `contract_id`, `contract_version` and `product_type`. The sample `ports` must contain:
  - one output with a contract and a table with columns `id` (string, required), `valor` (number), `data ref` (timestamp);
  - one output without a contract;
  - one input with a contract but empty locations;
  - one external input.

- [ ] **Step 2: Write the fixtures.** `fixtures/python/odps.yaml` is a valid ODPS v1.1.0 document whose `id` is the sample `product_id` and whose `outputPorts` are the two sample outputs: `contractId` and `version` on the first, neither on the second. `fixtures/python/platform.yaml`:

```yaml
# Generated by the Data Mesh Platform. Do not edit: the platform overwrites it.
product_id: <sample product_id>
tier: 3
implementation: {language: python, engine: pyspark, template: pipeline, scaffold_ref: v2.0.0}
```

- [ ] **Step 3: Write the failing tests in the template** (`tests/unit/test_tables.py`, `tests/contract/test_odps_ports.py`):

```python
def test_sandbox_location_suffixes_the_dev_schema():
    table = OUTPUTS[0]
    catalog, schema, name = table.locations["dev"].split(".")
    assert location(table, "sandbox", user="jane") == f"{catalog}.{schema}_jane.{name}"

def test_unknown_location_names_the_port():
    table = next(t for t in INPUTS if not t.locations["dev"])
    with pytest.raises(ValueError, match=table.port):
        location(table, "dev")

def test_identifiers_are_valid_for_any_port_name():
    assert all(t.key.isidentifier() for t in OUTPUTS + INPUTS)

def test_code_declares_the_output_contracts_of_odps_yaml():
    doc = yaml.safe_load((ROOT / "odps.yaml").read_text(encoding="utf-8"))
    declared = {(p["contractId"], p["version"]) for p in doc["outputPorts"] if "contractId" in p}
    assert set(OUTPUT_CONTRACTS) == declared
```

When `odps.yaml` is missing, the contract test fails with `odps.yaml is written by the Data Mesh Platform; render through the platform or scripts/render.py`.

- [ ] **Step 4: Render and run, expect FAIL:** `python scripts/render.py python-data-product out` then `cd out/dp-risco-exposicao-credito && uv sync --extra dev && uv run pytest`. Expected: the failures above (`ImportError` on `pipeline.tables`).

- [ ] **Step 5: Implement `pipeline/tables.py` and `pipeline/contracts.py` as Jinja over `cookiecutter.ports`.** `location`:
  - for `dev`, `pre` and `pro`, returns the table's location for that target;
  - for `sandbox`, returns the `dev` location with `_<user>` appended to the schema;
  - for an empty location, raises `ValueError(f"No {target} location for port {table.port}: set it in pipeline/tables.py")`.

  The pre-gen hook rejects:
  - a `repo_name` not matching `dp-[a-z0-9]+(-[a-z0-9]+)*`;
  - a `product_id` that is not a UUID;
  - an output port with no table.

  Each rejection prints one line naming the key.

- [ ] **Step 6: Render and run, expect PASS:** the same commands. Then `uv run ruff check . && uv run ruff format --check .`.

- [ ] **Step 7: Commit** `feat(python): render from the platform context; contracts and locations from ports`.

---

### Task 2: Python template v2 — skeleton that writes the contract's tables

**Files** (under the generated package):
- Create: `pipeline/schema.py`, `tests/unit/test_schema.py`
- Modify: `pipeline/transform.py`, `pipeline/quality.py`, `pipeline/config.py`, `pipeline/main.py`, `databricks.yml`, `resources/{{cookiecutter.package_name}}_job.yml`, `tests/unit/test_transform.py`, `tests/unit/test_quality.py`, `tests/unit/test_config.py`, `tests/conftest.py`, `pyproject.toml`

**Interfaces:**
- Consumes: `pipeline.tables` (Task 1).
- Produces:
  - `schema.spark_type(logical_type: str) -> pyspark.sql.types.DataType` (the map above) and `schema.struct(table: Table) -> StructType`.
  - Polars engine only: `schema.polars_type(logical_type: str) -> pl.DataType`.
  - `transform.build(table: Table, spark) -> DataFrame` (PySpark), or `transform.build(table: Table) -> pl.DataFrame` (Polars): an empty frame with the table's columns, plus a `TODO` docstring for the real logic.
  - `quality.run_all(df, table: Table) -> list[RuleResult]`: required columns have no nulls.
  - `config.Settings(target: str, user: str)` with `from_args(argv) -> Settings` reading `--target` and `--user`.
  - `main.run(settings) -> int`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_struct_follows_the_contract_columns():
    table = OUTPUTS[0]
    assert [f.name for f in struct(table).fields] == ["id", "valor", "data ref"]
    assert [type(f.dataType) for f in struct(table).fields] == [StringType, DoubleType, TimestampType]

def test_table_without_columns_gets_an_id_column():
    table = next(t for t in OUTPUTS if not t.columns)
    assert [f.name for f in struct(table).fields] == ["id"]

def test_build_returns_an_empty_frame_with_the_contract_schema(spark):
    df = build(OUTPUTS[0], spark)
    assert df.count() == 0 and df.schema == struct(OUTPUTS[0])

def test_required_columns_pass_on_an_empty_frame(spark):
    assert all(r.passed for r in run_all(build(OUTPUTS[0], spark), OUTPUTS[0]))

def test_settings_read_target_and_user():
    assert Settings.from_args(["--target", "dev", "--user", "jane"]) == Settings("dev", "jane")
```

For Polars, the same tests use `polars_type` and the Polars frame (`df.height == 0`, `df.schema` names).

- [ ] **Step 2: Render both engines and expect FAIL:** `python scripts/render.py python-data-product out-spark` and `python scripts/render.py python-data-product out-polars --set engine=polars`. Run `uv run pytest` in each.

- [ ] **Step 3: Implement.**
  - `main.run` runs `CREATE SCHEMA IF NOT EXISTS <catalog>.<schema>` once per distinct output schema at the target, then for each output table: `build`, then `run_all` (abort with exit 1 on a failed rule), then `saveAsTable(location(table, target, user))` in overwrite mode.
  - Polars builds and checks in Polars. It writes through the Spark session: `spark.createDataFrame(df.to_pandas(), schema=struct(table))`. Keep `pyspark` a runtime dependency of both engines.
  - Inputs are read only by real transform logic. The skeleton reads none, so a product whose inputs have no location still runs.

- [ ] **Step 4: Rewrite `databricks.yml` and the job.**
  - Targets:
    - `dev`: `default: true`, `root_path: /Shared/.bundle/dev/${bundle.name}`, no mode;
    - `sandbox`: `mode: development`;
    - `pre` and `pro`: `mode: production`, `root_path: /Shared/.bundle/<target>/${bundle.name}`.
  - Every target uses `host: {{cookiecutter.databricks_host}}`.
  - The job's wheel task `named_parameters`: `target: ${bundle.target}`, `user: ${workspace.current_user.short_name}`.
  - Remove the `catalog`, `schema` and `run_env` variables.
  - Keep serverless `environments`.

- [ ] **Step 5: Render both engines; expect PASS** for `pytest`, `ruff check`, `ruff format --check`. If the Databricks CLI is available locally, `databricks bundle validate -t dev` is a bonus check; CI covers it in Plan 2.

- [ ] **Step 6: Commit** `feat(python): skeleton writes the contract's tables per target`.

---

### Task 3: Python template v2 — ML template, callers, hooks, README

**Files:** `…/pipeline/model/*`, `…/tests/unit/test_train.py`, `…/.github/workflows/ci.yml`, `…/.github/workflows/deploy.yml`, `hooks/post_gen_project.py`, `…/README.md`, `…/Makefile`, repo `README.md`

- [ ] **Step 1: Callers.**
  - `ci.yml`:
    - triggers on `pull_request` to `main`;
    - `permissions: {id-token: write, contents: read}`;
    - `uses: {{cookiecutter.ci_workflows_repo}}/.github/workflows/python-data-product-ci.yml@v2` with `python-version`;
    - no `secrets: inherit`.
  - `deploy.yml`:
    - triggers on `push` to `main` with `paths-ignore: ["odps.yaml", ".dmplt/**"]`, and on `workflow_dispatch` with a boolean input `run` (default `false`);
    - same permissions;
    - `uses: …/databricks-bundle-deploy.yml@v2` with `stack: python`, `target: dev`, `run-job: ${{ inputs.run == true }}`, `job-key: {{cookiecutter.package_name}}_job`.
- [ ] **Step 2: Hooks.** `post_gen_project.py` keeps the ML cleanup, keyed on `product_template != "ml-model"`, and prints one line: `Generated <repo_name>`. Delete the printed `git`/`gh` steps.
- [ ] **Step 3: ML template.** `train.py` and `evaluate.py` keep their v1 behaviour. The model's predictions are written as the first output table through `main.run`, so the ML product also produces a contract table. Render with `--set product_template=ml-model`; `pytest` passes.
- [ ] **Step 4: READMEs.**
  - The generated README explains:
    - the platform flow (the repository is created from the product page);
    - that `odps.yaml` and `.dmplt/platform.yaml` are platform-owned;
    - the targets;
    - how to run (`workflow_dispatch` with `run`);
    - troubleshooting for OIDC (`environment: dev`, the organization variable);
    - that protecting `main` against `dmplt[bot]` stops the platform-file refresh.
  - The repo `README.md` leads with the platform; the CLI section says it is for developing the scaffolds and uses `scripts/render.py`.
  - `Makefile` targets use `-t sandbox` for personal deploys.
- [ ] **Step 5: Render all three Python variants; `pytest` and `ruff` pass.** The variants are pyspark/pipeline, polars/pipeline and pyspark/ml-model.
- [ ] **Step 6: Commit** `feat(python): v2 callers, OIDC-ready deploy, platform-first README`.

---

### Task 4: Scala template v2

**Files** (under `scala-data-product/`): `cookiecutter.json`, `hooks/*`, rename the folder to `{{cookiecutter.repo_name}}`; under the package: `Contracts.scala` (replaces `Contract.scala`), `Tables.scala`, `Schemas.scala`, `Transform.scala`, `Quality.scala`, `Main.scala`; tests `TablesSpec.scala`, `SchemasSpec.scala`, `TransformSpec.scala`, `QualitySpec.scala`, `OdpsPortsSpec.scala` (replaces `ContractSpec.scala`); `build.sbt` (add `org.yaml % snakeyaml` in Test); `databricks.yml`; `resources/*_job.yml`; callers; README. Delete `product.yaml` and `scripts/validate_product.py`. Fixtures: `fixtures/scala/odps.yaml`, `fixtures/scala/platform.yaml`.

**Interfaces:** These mirror Task 1 and Task 2:
- `Tables.Column(name, logicalType, required)` and `Tables.Table(key, port, name, columns: Seq[Column], locations: Map[String, String])`;
- `Tables.Outputs`, `Tables.Inputs`, `Tables.ExternalInputs`, `Tables.location(table, target, user = ""): String`;
- `Contracts.OutputContracts: Seq[(String, String)]`;
- `Schemas.sparkType(logicalType): DataType`, `Schemas.struct(table): StructType`;
- `Transform.build(table)(implicit spark): DataFrame`;
- `Quality.runAll(df, table): Seq[RuleResult]`;
- `Main` arguments `--target <t> --user <u>`.

- [ ] **Step 1: `cookiecutter.json` with the context contract** (Scala columns of the table), the same sample `ports`, and fixtures matching it.
- [ ] **Step 2: Write the failing specs**, the same cases as Task 1 Step 3 and Task 2 Step 1:
  - sandbox suffix;
  - an unknown location names the port;
  - struct follows the columns;
  - the `id` fallback;
  - empty build;
  - quality passes on an empty frame;
  - `OutputContracts` equals the contracts in `odps.yaml`.
- [ ] **Step 3: Render** (`python scripts/render.py scala-data-product out-scala`) and run `sbt test`; expect FAIL.
- [ ] **Step 4: Implement**, with `Main` doing what Task 2 Step 3 describes for Python.
  - `databricks.yml` targets as in Task 2 Step 4.
  - The job's `spark_jar_task.parameters`: `["--target", "${bundle.target}", "--user", "${workspace.current_user.short_name}"]`.
  - Callers as in Task 3 with `stack: scala` and the Scala CI workflow.
- [ ] **Step 5: Render; `sbt scalafmtCheckAll test` passes.**
- [ ] **Step 6: Commit** `feat(scala): v2 template from the platform context`.

---

### Task 5: Scaffolds CI, PR and tag

**Files:** Create `.github/workflows/render-and-test.yml` in `dmplt-tech-scaffolds`.

- [ ] **Step 1: Write the workflow.**
  - It runs on `pull_request` and `push` to `main`, as a matrix over `{python pyspark pipeline, python polars pipeline, python pyspark ml-model, scala}`.
  - Each leg installs cookiecutter (`pip install "cookiecutter>=2.6"`), renders with `scripts/render.py`, then runs:
    - Python: `uv sync --extra dev`, `ruff check`, `ruff format --check`, `pytest`;
    - Scala: `sbt scalafmtCheckAll test` on Java 17.
  - The Python legs also run `python -c "import yaml; yaml.safe_load(open('.dmplt/platform.yaml'))['tier']"` from the rendered folder, so a fixture regression shows here.
- [ ] **Step 2: Push `feat/v2`, open the PR.** The PR body lists the breaking changes: descriptor, targets, context keys, `@v2` callers. The CI must be green.
- [ ] **Step 3: After the merge, tag:** `git tag v2.0.0 && git push origin v2.0.0`.

---

### Task 6: Workflows v2 — ODPS validation script

**Files** (in `dmplt-gh-workflows`):
- Create: `schemas/odps-json-schema-v1.1.0.json` (byte copy of `data_mesh_plt/tests/fixtures/odps/odps-json-schema-v1.1.0.json`), `scripts/validate_odps.py`, `tests/test_validate_odps.py`, `.github/workflows/self-test.yml`

**Interfaces:**
- Produces: `validate(doc: dict, schema: dict) -> list[str]` and the CLI `python scripts/validate_odps.py <odps.yaml> [<platform.yaml>]`. The CLI exits 1 with one `ERROR: …` line per problem, and prints the tier on success when given `platform.yaml`.

- [ ] **Step 1: Copy the schema and record its SHA-256.** The two files must match: `sha256sum` here equals `Get-FileHash` on the platform's fixture.
- [ ] **Step 2: Write the failing tests:**

```python
def test_valid_document_has_no_problems(): assert validate(VALID, SCHEMA) == []
def test_no_output_port(): assert "A data product needs at least one output port" in validate({**VALID, "outputPorts": []}, SCHEMA)
def test_unknown_status(): assert any("status" in p for p in validate({**VALID, "status": "live"}, SCHEMA))
def test_platform_field_at_top_level_is_rejected(): assert validate({**VALID, "tier": 2}, SCHEMA)
def test_missing_platform_yaml_names_the_file(tmp_path): # CLI with a missing platform.yaml
    assert ".dmplt/platform.yaml" in run_cli(VALID_PATH, tmp_path / "missing.yaml").stderr
```

- [ ] **Step 3: Run `pytest`; expect FAIL.**
- [ ] **Step 4: Implement** with `jsonschema` (the validator class from the schema's `$schema`) plus the two prose rules: at least one output port, and `status` in `proposed, draft, active, deprecated, retired`. Messages are written for a person.
- [ ] **Step 5: `pytest` passes.** `self-test.yml` runs `pytest` and `actionlint` (`docker run --rm -v "$PWD:/repo" --workdir /repo rhysd/actionlint:latest`) on PRs.
- [ ] **Step 6: Commit** `feat: validate odps.yaml against ODPS v1.1.0`.

---

### Task 7: Workflows v2 — product CI and deploy with OIDC

**Files:** Modify `.github/workflows/python-data-product-ci.yml`, `.github/workflows/scala-data-product-ci.yml`, `.github/workflows/databricks-bundle-deploy.yml`, `README.md`.

**Interfaces:**
- Consumes: `scripts/validate_odps.py` (Task 6), from a checkout of this repository at `v2` into `.dmplt-ci` (`repository: data-mesh-platform-org/dmplt-gh-workflows`, `ref: v2`, `path: .dmplt-ci`).
- Produces: the same input names as v1 (`working-directory`, `python-version`, `stack`, `target`, `java-version`, `run-job`, `job-key`), with `target` defaulting to `dev`. No `secrets:` block.

- [ ] **Step 1: Descriptor job** (both CIs).
  - It runs `pip install pyyaml jsonschema`, then `python .dmplt-ci/scripts/validate_odps.py odps.yaml .dmplt/platform.yaml`.
  - The printed tier sets `coverage_gate`: 1 → 90, 2 → 80, 3 → 70, 4 → 0.
  - Lint, test and security jobs are unchanged.
- [ ] **Step 2: Bundle validation job** (both CIs).
  - `environment: dev`, `permissions: {id-token: write, contents: read}`, the OIDC environment variables, `databricks bundle validate -t dev`.
  - When `vars.DATABRICKS_DEV_CLIENT_ID` is empty, print `::notice::DATABRICKS_DEV_CLIENT_ID is not set for this organization; skipping bundle validation` and exit 0.
- [ ] **Step 3: Deploy workflow.**
  - The job runs in `environment: ${{ inputs.target }}` with the same permissions and OIDC variables.
  - It runs `databricks bundle deploy -t "$TARGET"`, then `databricks bundle run -t "$TARGET" "$JOB_KEY"` when `run-job` is true.
  - It fails fast when `run-job` is true and `job-key` is empty.
  - The token check goes.
- [ ] **Step 4: `actionlint` passes**, and the README documents v2:
  - the inputs;
  - the OIDC requirements (organization variable `DATABRICKS_DEV_CLIENT_ID`, environment `dev`, the organization subject template from Plan 2);
  - the descriptor files.
- [ ] **Step 5: Push `feat/v2`, open the PR**, and merge once `self-test` is green.
- [ ] **Step 6: Tag:** `git tag v2.0.0 && git tag -f v2 && git push origin v2.0.0 && git push -f origin v2`.

End-to-end behaviour (a real PR and deploy) is verified by the smoke repository in Plan 2.
