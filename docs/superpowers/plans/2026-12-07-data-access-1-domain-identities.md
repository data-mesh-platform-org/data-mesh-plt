# Data Access Plan 1: Domain Identities Implementation Plan

**Status:** Implemented — Tasks 1–10 in PR #71, on `develop`, not released yet. Task 11 runs in `dmplt-gh-workflows` and Task 12 is the live rollout, both outside this repository. The checkboxes below were not ticked during execution.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every domain its own Databricks service principal, trusted by its product repositories through GitHub OIDC, created by Terraform when the platform creates the domain, and move product repositories from the organization-wide `dmplt-deploy-dev` to it.

**Architecture:**
- **The trust.** A repository custom property `dmplt_domain` (the domain's id) travels in the OIDC `sub`. Each domain principal has one Databricks federation policy matching it exactly. Task 1 verifies this first; its fallback is one policy per repository on `repository_id`.
- **The principals.** A Terraform stack, run by a GitHub workflow the platform dispatches, creates them. It reads the domains from the platform, and reports client ids back, over GitHub OIDC.
- **Their rights.** They come from one group, so no stack writes to another's authoritative grants.

**Tech Stack:** Terraform (databricks, azuread, github, http providers), FastAPI + asyncpg, PyJWT (JWKS), httpx, azure-identity, React + TanStack Query, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md` (Part A, Rollout 1–7, Risks)

## Global Constraints

- **Naming:**
  - custom property `dmplt_domain`, its value the domain's UUID;
  - claim `repo_property_dmplt_domain`;
  - organization subject template `["repository_owner_id", "repo_property_dmplt_domain", "environment"]`;
  - `sub = repository_owner_id:359737315:repo_property_dmplt_domain:<domain id>:environment:dev`.
- **Federation policy:**
  - issuer `https://token.actions.githubusercontent.com`;
  - audience `https://github.com/data-mesh-platform-org`;
  - `subject_claim = "sub"`.
- **Principal:** display name `dmplt-<domain slug>-dev`, keyed by domain id.
- **Group:** `dmplt-domain-principals-dev`. It is assigned to the workspace (USER), has `CAN_USE` on `dmplt-product-jobs`, and has `USE_CATALOG` and `CREATE_SCHEMA` on `dev`.
- **`account users`** gets `USE_CATALOG` on every catalog. Only that privilege.
- **Backend principal:** the Container App's user-assigned managed identity, with `USE_CATALOG`, `USE_SCHEMA` and `MANAGE` on every catalog.
- **Workflows:** `.github/workflows/domain-identities.yml`, environments `domain-identities` (deployments: `main`) and `domain-identities-review` (required reviewer: the owner).
- **Identity state:** pending until reported; `failed` after 1 hour without a report.
- **Repository creation** for a domain without a ready identity: `409` "Waiting for the domain's Databricks identity".
- **Applying:** `data_plane` and `github_org` are applied manually by the owner. The executor writes code and runs `terraform plan`; the owner runs `apply`.
- **Repository rules:**
  - PRs target `develop`;
  - `git commit` needs `.venv\Scripts` on `PATH`;
  - lint with `ruff check backend` (never pass test paths);
  - migrations are SQL, with `atlas.sum` regenerated via `arigaio/atlas`;
  - no Claude or Claude Code attribution in commits or PR text.

## Review Focus

- **The platform returns an empty domain list** (outage, bug). The identity run must change nothing, never destroy. This is pinned in Task 7 (guard test + `prevent_destroy`).
- **A domain renamed after its principal exists.** The principal is updated in place, never replaced, and the update waits for review. Pinned in Task 7 (guard: update → `review`).
- **`/internal` called from a pull-request run of `data-mesh-plt`** (`job_workflow_ref` at `refs/pull/...`). The answer is `401`. Pinned in Task 4.
- **A domain created where GitHub is not configured** (local development). The domain is created, with identity state `none`, and no `500`. Pinned in Task 6.
- **Create repository clicked while the domain identity is pending.** The answer is `409`, and nothing is created on GitHub. Pinned in Task 8.

---

### Task 1: Verify the trust mechanism and the Databricks facts (A0)

**Files:** Modify `docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md` (new section "Verified Facts (2026-12-07)", and A2 if the fallback wins).

No product code. Everything created here is deleted at the end: Terraform creates the lasting settings in Tasks 2 and 3. The owner provides a `gh` token with `admin:org` and account-admin access to Databricks (`az login` as a Global Administrator, or the `dmplt-admin` credentials).

- [ ] **Step 1: Provider support.**
  - In a scratch folder, `terraform init` with `integrations/github` (latest) and `databricks/databricks` (latest).
  - List the resource names containing `custom_propert`, `oidc` and `federation` (`terraform providers schema -json`).
  - Record which of these have a resource:
    - the custom property definition;
    - the OIDC custom-property claim setting;
    - the organization subject template;
    - the repository opt-in.
- [ ] **Step 2: The claim endpoint.** From GitHub's REST docs ("Actions OIDC"), record the endpoint that adds a custom property to OIDC claims. The changelog of 2026-03-12 names the feature.
- [ ] **Step 3: Probe repository.**
  1. Create a private repository `dp-oidc-probe`.
  2. Define the organization property `dmplt_domain` (string, editable by organization actors only) and set it on the repository to `00000000-0000-4000-8000-000000000001`.
  3. Add it to the OIDC claims (Step 2).
  4. Set the organization template to the Global Constraints value.
  5. Opt the repository in: `gh api -X PUT repos/data-mesh-platform-org/dp-oidc-probe/actions/oidc/customization/sub -F use_default=false`.
  6. Add the workflow `probe.yml`: `environment: dev`, `permissions: {id-token: write}`. It requests a token for the audience `https://github.com/data-mesh-platform-org` through `ACTIONS_ID_TOKEN_REQUEST_URL` and prints the decoded payload (`cut -d. -f2 | base64 -d | jq`).
  7. Run it.
  8. Record `sub`, `repo_property_dmplt_domain`, `repository_id`, `repository_owner_id` and `environment`.
- [ ] **Step 4: Decide.**
  - **`sub` equals** `repository_owner_id:359737315:repo_property_dmplt_domain:00000000-0000-4000-8000-000000000001:environment:dev` → the custom-property mechanism stands.
  - **Otherwise** → the fallback (spec A2): one policy per repository, `subject_claim = "repository_id"`. Record the max policies per principal from the Databricks docs.
  - Write the decision as the first line of "Verified Facts". Tasks 3, 7 and 8 say what changes under the fallback.
- [ ] **Step 5: Group workspace assignment is enough for token exchange.**
  1. As account admin, create a temporary principal `dmplt-probe-dev`.
  2. Add it to a temporary group assigned to the workspace as USER. Do not assign the principal directly.
  3. Give it a federation policy matching the probe's `sub`, or its `repository_id` under the fallback.
  4. From `probe.yml`, run `databricks current-user me` with `DATABRICKS_AUTH_TYPE=github-oidc`, `DATABRICKS_CLIENT_ID` and `DATABRICKS_TOKEN_AUDIENCE`.

  Record success, or the error. If it fails, Task 7 also assigns each principal to the workspace directly.
- [ ] **Step 6: Least privilege (spec A3).** As an identity that is workspace admin only:
  - create a principal through the workspace SCIM API (`databricks service-principals create`);
  - then create its federation policy through the account API.

  Record whether both succeed. Task 7 uses `dmplt-identity-provisioner` if they do, `dmplt-admin` if not.
- [ ] **Step 7: `MANAGE`.**
  1. Grant the probe principal `USE_CATALOG`, `USE_SCHEMA` and `MANAGE` on `dev`.
  2. As `dmplt-admin`, create `dev.probe_schema.t` (`databricks tables`/SQL editor), owned by `dmplt-admin`.
  3. From `probe.yml`, as the probe principal:
     - `PATCH /api/2.1/unity-catalog/permissions/table/dev.probe_schema.t` adding `SELECT` for `account users`;
     - `PATCH /api/2.1/unity-catalog/schemas/dev.probe_schema` with `{"owner": "<probe client id>"}`.

  Record both results.
- [ ] **Step 8: Access-request destinations (spec B6).** Record whether the Unity Catalog API and the Terraform provider can set a redirect-URL destination on a catalog, with the endpoint or resource name.
- [ ] **Step 9: Clean up.** Delete:
  - the probe repository;
  - the organization property definition;
  - the claim setting;
  - the template (`use_default` back on, organization template removed);
  - the probe principal, group, policy and schema.

  Confirm with `gh api orgs/data-mesh-platform-org/properties/schema` (empty) and the account console.
- [ ] **Step 10: Commit** `docs: record the verified facts for domain identities`.

---

### Task 2: Terraform `data_plane`: the domain group, catalog traversal and the backend principal

**Files:**
- Modify: `infra/terraform/modules/unity_catalog/{main.tf,variables.tf}`, `infra/terraform/data_plane/{main.tf,outputs.tf}`, `infra/terraform/modules/deploy_identity/{variables.tf,outputs.tf}`, `infra/terraform/README.md`
- Delete: `infra/terraform/modules/deploy_identity/policy.tf` (its resources move to `data_plane/compute.tf`)
- Create: `infra/terraform/data_plane/compute.tf`

**Interfaces:**
- **Produces:** `data_plane` output `domain_principals_group_id` (string), for Task 7.
- **Produces:** module `deploy_identity` no longer owns the cluster policy. Its cluster variables move to `data_plane`; nothing else changes. It is retired in Task 12.
- **Produces:** `unity_catalog` inputs:
  - `domain_principals` (map catalog key → group name, default `{}`), granted `USE_CATALOG` and `CREATE_SCHEMA`;
  - `backend_principal` (string application id, default `""`), granted `USE_CATALOG`, `USE_SCHEMA` and `MANAGE` on every catalog.

  `account users` gets `USE_CATALOG` on every catalog.

- [ ] **Step 1: Move the cluster policy out of the module.**
  - `data_plane/compute.tf` holds `databricks_cluster_policy.product_jobs` and `databricks_permissions.product_jobs_policy` (same arguments as `policy.tf`).
  - The permissions list two entries: the group `dmplt-domain-principals-dev` (`group_name`) and `module.deploy_identity_dev.application_id`, both `CAN_USE`.
  - Two `moved` blocks map `module.deploy_identity_dev.databricks_cluster_policy.product_jobs` and `module.deploy_identity_dev.databricks_permissions.product_jobs_policy` to the new addresses.
- [ ] **Step 2: Trim `deploy_identity`.** Remove the cluster variables (`cluster_policy_name`, `cluster_spark_versions`, `cluster_node_types`, `cluster_max_workers`) from the module. Declare them as `data_plane` locals in `compute.tf`, with the same values. Its principal and policy must plan with no change.
- [ ] **Step 3: The group and grants.**
  - In `data_plane/main.tf`: `databricks_group.domain_principals_dev` (`dmplt-domain-principals-dev`, account provider) and its `databricks_mws_permission_assignment` (`USER`).
  - Pass `domain_principals = { dev = "dmplt-domain-principals-dev" }` to `unity_catalog`.
  - In `unity_catalog/main.tf`, add to the authoritative `databricks_grants.devops`:
    - a `grant { principal = "account users", privileges = ["USE_CATALOG"] }`;
    - a dynamic grant for `domain_principals[each.key]`;
    - a dynamic grant for `backend_principal` when not empty.
- [ ] **Step 4: The backend principal.**
  - `databricks_service_principal.backend` (account provider), with `application_id = local.platform.backend_identity_client_id` and `display_name = "dmplt-backend"`.
  - Its `databricks_mws_permission_assignment` (`USER`).
  - Pass its application id as `backend_principal`.
  - Confirm `backend_identity_client_id` is in the platform state's outputs (`infra/terraform/platform/outputs.tf`).
- [ ] **Step 5: Output** `domain_principals_group_id = databricks_group.domain_principals_dev.id`.
- [ ] **Step 6: Verify.** Run `terraform fmt -check -recursive infra/terraform` and `terraform -chdir=infra/terraform/data_plane validate`, then `terraform -chdir=infra/terraform/data_plane plan`.

  Expected:
  - **creates:** the group, two workspace assignments, the backend principal;
  - **in-place updates:** the `databricks_grants` on each catalog (grants added only) and the cluster policy permissions (the group added);
  - **moves:** two resources;
  - **destroy:** `0`.

  Paste the plan summary in the task report. **The owner applies.**
- [ ] **Step 7: README.** Update `infra/terraform/README.md` §5. Domain principals take every right from the group; `account users` has `USE_CATALOG` only, which reads nothing; the backend principal has `MANAGE`.
- [ ] **Step 8: Commit** `feat(infra): domain principals group, catalog traversal and the backend principal`.

---

### Task 3: Terraform `github_org`: the property, the claim and the subject template

**Skip under the fallback** (Task 1, Step 4), except Step 4.

**Files:** Create `infra/terraform/github_org/oidc.tf`. Modify `infra/terraform/github_org/{variables.tf,main.tf}`, `infra/terraform/README.md`.

- [ ] **Step 1: The property.** The organization property `dmplt_domain`:
  - `value_type = "string"`;
  - `required = false`;
  - `values_editable_by = "org_actors"`.

  Use the resource Task 1 found; else `terraform_data` with `gh api -X PUT orgs/data-mesh-platform-org/properties/schema/dmplt_domain` in `local-exec`, triggered by a hash of its body.
- [ ] **Step 2: The claim.** Add `dmplt_domain` to the OIDC claims, by resource, or `terraform_data` with the endpoint from Task 1.
- [ ] **Step 3: The template.** `github_actions_organization_oidc_subject_claim_customization_template` with `include_claim_keys = ["repository_owner_id", "repo_property_dmplt_domain", "environment"]`.
  - It changes no existing repository: each opts in.
  - Before applying, check `gh api repos/data-mesh-platform-org/<repo>/actions/oidc/customization/sub` for `data-mesh-plt` and the product repositories: `use_default: true`, so they are unaffected.
- [ ] **Step 4: The admin client id variable.** Add the repository variable `AZURE_IDENTITY_CLIENT_ID` on `data-mesh-plt`. Its value is the client id the identity workflow signs in with (Task 1, Step 6), from the `platform` remote state.
- [ ] **Step 5: Verify.** Run `terraform -chdir=infra/terraform/github_org plan`. Expected: creates only. **The owner applies** with a token that has `admin:org`.
- [ ] **Step 6: Commit** `feat(infra): carry the domain in GitHub Actions OIDC tokens`.

---

### Task 4: The platform as an OIDC relying party for its own workflows

**Files:**
- Create: `backend/infra/github_oidc.py`, `tests/unit/infra/test_github_oidc.py`
- Modify: `backend/infra/config.py`, `.env_example`, `.github/workflows/cd.yml`

**Interfaces:**
- **Produces:** `class InvalidOidcToken(Exception)`.
- **Produces:** `class GitHubOidcVerifier`:
  - `__init__(self, audience: str, repository_id: str, jwks: PyJWKClient | None = None)`;
  - `verify(self, token: str, workflow: str) -> dict[str, Any]`.
- **Produces:** `def require_workflow(workflow: str) -> Callable[..., Awaitable[dict[str, Any]]]`, a FastAPI dependency that returns the claims, answers `401` on `InvalidOidcToken`, and `503` when the settings are empty.
- **Produces:** settings:
  - `PLATFORM_OIDC_AUDIENCE` (the API's public URL);
  - `PLATFORM_REPOSITORY_ID` (`data-mesh-plt`'s numeric id);
  - `PLATFORM_REPOSITORY` (default `data-mesh-platform-org/data-mesh-plt`).

- [ ] **Step 1: Write the failing tests.** Generate an RSA key with `cryptography`. A stub JWKS client returns its public key for `kid = "k1"`. The tests:
  - `test_valid_token_returns_claims`;
  - `test_rejects_other_issuer`;
  - `test_rejects_other_audience`;
  - `test_rejects_other_repository_id`;
  - `test_rejects_other_workflow_file`;
  - `test_rejects_pull_request_ref` (`job_workflow_ref` ending `@refs/pull/7/merge`);
  - `test_rejects_expired`;
  - `test_rejects_unknown_kid`.

  Each failing case asserts `pytest.raises(InvalidOidcToken)`. A valid token has these claims:
  - `iss = "https://token.actions.githubusercontent.com"`;
  - `aud = AUD`;
  - `repository_id = "123"`;
  - `job_workflow_ref = "data-mesh-platform-org/data-mesh-plt/.github/workflows/domain-identities.yml@refs/heads/main"`;
  - `exp` = now + 5 minutes.
- [ ] **Step 2: Run** `uv run pytest tests/unit/infra/test_github_oidc.py -q`. Expected: import error.
- [ ] **Step 3: Implement.**
  - `PyJWKClient("https://token.actions.githubusercontent.com/.well-known/jwks", cache_keys=True, lifespan=3600)`;
  - `jwt.decode(..., algorithms=["RS256"], audience=..., issuer=...)`;
  - then compare `repository_id`, and require `job_workflow_ref == f"{PLATFORM_REPOSITORY}/.github/workflows/{workflow}@refs/heads/main"`;
  - wrap every `jwt` and JWKS error in `InvalidOidcToken`.
- [ ] **Step 4: Run** the tests. Expected: 8 passed.
- [ ] **Step 5: Settings.** Add the three settings to `config.py`, `.env_example` and `cd.yml` (`vars.PLATFORM_OIDC_AUDIENCE`, `vars.PLATFORM_REPOSITORY_ID`). Add both variables to the `github_org` stack (`github_actions_variable`); `PLATFORM_REPOSITORY_ID` comes from `data "github_repository"`.
- [ ] **Step 6: Commit** `feat(backend): verify GitHub Actions OIDC tokens from the platform's workflows`.

---

### Task 5: Domain identity state and the `/internal` domain endpoints

**Files:**
- Create:
  - `database/migrations/20261207000001_domain_identity.sql`;
  - `backend/domain/domain_identity.py`;
  - `backend/interface/routers/internal.py`;
  - `tests/unit/test_domain_identity.py`;
  - `tests/unit/interface/test_internal_router.py`;
  - `tests/integration/test_domain_identity_migration.py`.
- Modify:
  - `database/migrations/atlas.sum`;
  - `backend/domain/entities/domain.py`;
  - `backend/domain/interfaces/domain_repository.py`;
  - `backend/infra/repositories/domain_repository.py`;
  - `backend/interface/schemas/domain.py`;
  - `backend/interface/routers/domains.py`;
  - `backend/interface/routers/__init__.py`;
  - `tests/integration/odps_schema.py`.

**Interfaces:**
- **Migration:** `ALTER TABLE catalog.domains ADD COLUMN databricks_identity JSONB NULL, ADD COLUMN identity_requested_at TIMESTAMPTZ NULL;`, with the rollback in comments.
- **Produces:** `Domain.databricks_identity: dict | None` and `Domain.identity_requested_at: datetime | None`, both constructor keywords defaulting to `None`.
- **Produces:** `identity_status(identity: dict | None, requested_at: datetime | None, now: datetime) -> Literal["ready", "pending", "failed", "none"]`:
  - `ready` when `identity["dev"]["client_id"]` is set;
  - `pending` when requested less than 1 hour ago;
  - `failed` after that;
  - `none` when never requested.

  Also `def dev_client_id(identity: dict | None) -> str | None`.
- **Produces** on the repository:
  - `set_identity(domain_id: UUID, identity: dict) -> bool` (`False` when the domain is unknown);
  - `mark_identity_requested(domain_id: UUID, at: datetime) -> None`.
- **Produces:** domain responses gain `identity_status: str` and `databricks_client_id: str | None`.
- **Produces:** the internal endpoints, both behind `require_workflow("domain-identities.yml")`:
  - `GET /internal/domains` → `[{"id": str, "slug": str}]`. Under the fallback, each item also has `"repository_ids": [str]`: the numeric ids of its products' repositories, from `repo_url`, via `GitHubClient`.
  - `PUT /internal/domains/{id}/identity` with body `{"dev": {"client_id": str}}` → `204`, or `404` for an unknown domain.

- [ ] **Step 1: Failing tests.**
  - `test_domain_identity.py`: table-driven over the four states, including the boundary at exactly 1 hour (`failed`).
  - `test_internal_router.py`:
    - list with two domains (slugs `risco`, `cobranca`);
    - `PUT` stores the identity;
    - `PUT` for an unknown domain → `404`;
    - no token → `401`;
    - verifier raising → `401`.

    Override `require_workflow` with closures (pattern: `tests/unit/interface/test_product_repository_router.py`).
  - Migration test: the columns exist, are nullable, and the rollback drops them.
- [ ] **Step 2: Run** the tests. Expected: they fail.
- [ ] **Step 3: Implement** the migration (regenerate `atlas.sum` with `arigaio/atlas`), the entity fields, the repository methods (the `SELECT`s read both columns), the pure module, the schemas and the router. Register the router in `routers/__init__.py`. Add the migration to `migrated()` in `odps_schema.py`.
- [ ] **Step 4: Run** `uv run pytest tests/unit -q` and the integration tests with `TEST_DATABASE_URL` (Docker Postgres). Expected: all pass. Then `uv run ruff check backend`.
- [ ] **Step 5: Commit** `feat(domains): track each domain's Databricks identity`.

---

### Task 6: Dispatch the identity workflow on domain creation, and retry

**Files:** Modify:
- `backend/infra/github_client.py`;
- `backend/infra/config.py`;
- `backend/interface/routers/domains.py`;
- `tests/unit/infra/test_github_client.py`;
- `tests/unit/interface/test_domains_router.py`.

**Interfaces:**
- **Produces:** `GitHubClient.dispatch_workflow(self, repo_full_name: str, workflow_file: str, ref: str = "main") -> None`. It calls `POST /repos/{repo}/actions/workflows/{file}/dispatches` with `{"ref": ref}` and raises `httpx.HTTPStatusError` on failure.
- **Produces:** settings `IDENTITY_WORKFLOW_REPO` (default `PLATFORM_REPOSITORY`) and `IDENTITY_WORKFLOW_FILE` (default `domain-identities.yml`).
- **Produces:** `POST /domains/{id}/identity/retry`, Platform Admin only:
  - `202` after dispatching;
  - `503` "GitHub is not configured";
  - `502` "Could not start the identity workflow: …".

- [ ] **Step 1: Failing tests.**
  - `test_dispatch_workflow_posts_ref` (route mock asserts the path and body).
  - `test_create_domain_dispatches_and_marks_requested`.
  - `test_create_domain_without_github_creates_it` (`identity_status == "none"`, `201`).
  - `test_create_domain_dispatch_failure_still_creates` (`201`, warning logged, `identity_status == "pending"`, so the hour-long `failed` state appears if nothing arrives).
  - `test_retry_requires_admin` (`403`).
  - `test_retry_dispatches` (`202`).
  - `test_retry_without_github_503`.
- [ ] **Step 2: Run.** Expected: they fail.
- [ ] **Step 3: Implement.**
  - **Dispatch:** create, then `mark_identity_requested(now)`, then dispatch.
  - **Warn-only on create;** errors reported on retry.
  - **Retry:** mark, then dispatch.
- [ ] **Step 4: Run** the router and client tests, then `uv run pytest tests/unit -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(domains): start the identity workflow when a domain is created`.

---

### Task 7: The `domain_identities` stack, its guard and its workflow

**Files:**
- Create:
  - `infra/terraform/domain_identities/{backend.tf,versions.tf,providers.tf,remote_state.tf,variables.tf,main.tf,outputs.tf}`;
  - `infra/terraform/domain_identities/plan_guard.py`;
  - `tests/unit/infra/test_plan_guard.py`;
  - `.github/workflows/domain-identities.yml`.
- Modify: `infra/terraform/modules/identities/main.tf` (federated credentials), `infra/terraform/README.md` (new §6).

**Interfaces:**
- **Consumes:**
  - `data_plane` output `domain_principals_group_id` (Task 2);
  - `GET`/`PUT /internal/domains` (Task 5).
- **Produces:** output `identities = { "<domain id>" = { dev = { client_id = "<application id>" } } }`.
- **Produces:** `plan_guard.classify(plan: dict) -> Verdict`, where `Verdict` is a `NamedTuple` of `blocked: list[str]`, `review: list[str]` and `creates: list[str]`.
  - The CLI is `python plan_guard.py plan.json`.
  - It prints one word, `blocked`, `review`, `auto` or `noop`, to stdout and `$GITHUB_OUTPUT`.
  - It exits 1 on `blocked`.

- [ ] **Step 1: Failing guard tests** (plan JSON fixtures inline, `resource_changes[].change.actions`):
  - `test_delete_of_principal_is_blocked`;
  - `test_replace_is_blocked` (`["delete", "create"]`);
  - `test_update_of_policy_needs_review`;
  - `test_rename_of_principal_needs_review` (update of `display_name`);
  - `test_creates_only_is_auto`;
  - `test_no_changes_is_noop`;
  - `test_any_delete_blocks_even_with_creates`.

  Protected types:
  - `databricks_service_principal`;
  - `databricks_service_principal_federation_policy`;
  - `databricks_group_member`;
  - `databricks_mws_permission_assignment`.

  A delete of any other type is also `blocked`: this stack never deletes.
- [ ] **Step 2: Run** `uv run pytest tests/unit/infra/test_plan_guard.py -q`. Expected: import error. Then implement `plan_guard.py`: stdlib only, imported by the tests through `sys.path`. Run again. Expected: 7 passed.
- [ ] **Step 3: The stack.**
  - **Backend:** state key `domain_identities.tfstate`, `use_azuread_auth = true`.
  - **Providers:** databricks account and workspace, authenticated through the Azure OIDC environment (`ARM_USE_OIDC`); `http`.
  - **Input:**
    - `data "http" "domains"`;
    - `url = "${var.platform_api_url}/api/v1/internal/domains"`;
    - `request_headers = { Authorization = "Bearer ${var.platform_token}" }`, with `var.platform_token` sensitive;
    - a `postcondition` requiring status 200.
  - **Per domain**, declared directly in `main.tf` (no module) with `for_each = { for d in jsondecode(data.http.domains.response_body) : d.id => d }`:
    - `databricks_service_principal.domain` (`display_name = "dmplt-${each.value.slug}-dev"`);
    - `databricks_service_principal_federation_policy.domain`, with `subject_claim = "sub"` and `subject` = the Global Constraints `sub` with the domain id;
    - `databricks_group_member.domain`, with `group_id` from the `data_plane` remote state;
    - `databricks_mws_permission_assignment.domain`, only if Task 1, Step 5 showed the group assignment is not enough.
  - **Lifecycle:** the principal and the policy carry a literal `lifecycle { prevent_destroy = true }`. The guard is the first barrier; this is the second.
  - **Fallback:** under the fallback, `for_each` runs over `(domain, repository)` pairs, with one principal per domain and one `databricks_service_principal_federation_policy` per repository (`subject_claim = "repository_id"`, `policy_id = "repo-<id>"`).
- [ ] **Step 4: Federated credentials.** In `modules/identities`, add `azuread_application_federated_identity_credential`s on the identity Task 1 chose. Subjects:
  - `repo:data-mesh-platform-org/data-mesh-plt:environment:domain-identities`;
  - `repo:data-mesh-platform-org/data-mesh-plt:environment:domain-identities-review`.

  `data-mesh-plt` predates the immutable subjects, so name-based subjects apply. Check with `gh api repos/data-mesh-platform-org/data-mesh-plt/actions/oidc/customization/sub`.
- [ ] **Step 5: The workflow** (`.github/workflows/domain-identities.yml`).
  - **Triggers:** `workflow_dispatch`; `schedule: "17 5 * * *"`; `push` to `main` on `infra/terraform/domain_identities/**`.
  - **`concurrency: domain-identities`.**
  - **Job `plan`** (environment `domain-identities`, `permissions: {id-token: write, contents: read}`):
    - Azure login variables as `infra.yml`, with `ARM_CLIENT_ID: ${{ vars.AZURE_IDENTITY_CLIENT_ID }}`;
    - fetch a GitHub OIDC token for `vars.PLATFORM_OIDC_AUDIENCE` into `TF_VAR_platform_token` (`::add-mask::`);
    - `terraform init`, `plan -out tfplan`, `show -json tfplan > plan.json`;
    - `python plan_guard.py plan.json` sets `outputs.verdict`;
    - when the verdict is `auto`: `terraform apply tfplan`, then report.
  - **Job `apply-reviewed`** (`needs: plan`, `if: needs.plan.outputs.verdict == 'review'`, environment `domain-identities-review`): plan again, guard again (must not be `blocked`), apply, report.
  - **Report step:**
    ```bash
    terraform output -json identities | jq -c 'to_entries[]' | while read -r e; do
      curl -fsS -X PUT -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
        "$API/api/v1/internal/domains/$(jq -r .key <<<"$e")/identity" -d "$(jq -c .value <<<"$e")"
    done
    ```
    It runs with a fresh token: the plan's may have expired.
- [ ] **Step 6: Verify locally.**
  - `terraform fmt -check`, `validate`.
  - `actionlint` (docker `rhysd/actionlint`) on the workflow.
  - A `plan` with `platform_api_url` pointed at a local backend serving two domains: expected 2× (principal + policy + membership) to create, guard `auto`.
- [ ] **Step 7: README §6.** How the stack runs; the review environment; why it never deletes; the manual removal of a deleted domain's principal (transfer or drop its schemas, then `terraform state rm` and delete in the account console).
- [ ] **Step 8: Commit** `feat(infra): domain principals from the platform's domains, created by a guarded workflow`.

---

### Task 8: Product repositories carry their domain

**Files:** Modify:
- `backend/infra/github_client.py`;
- `backend/domain/entities/data_product.py`;
- `backend/infra/repositories/data_product_repository.py`;
- `backend/use_cases/data_product/scaffold.py`;
- `backend/interface/routers/product_repository.py`;
- `backend/interface/schemas/data_product.py`.

Tests in:
- `tests/unit/infra/test_github_client.py`;
- `tests/unit/use_cases/data_product/test_scaffold.py`;
- `tests/unit/interface/test_product_repository_router.py`;
- `tests/unit/test_data_product_aggregate.py`.

**Interfaces:**
- **Produces:** `GitHubClient.set_custom_property(self, repo_full_name: str, name: str, value: str) -> None`. It calls `PATCH /repos/{repo}/properties/values` with `{"properties": [{"property_name": name, "value": value}]}`.
- **Produces:** `GitHubClient.opt_in_oidc_template(self, repo_full_name: str) -> None`. It calls `PUT /repos/{repo}/actions/oidc/customization/sub` with `{"use_default": false}`.
- **Produces:** `class MissingRepositoryPermission(RuntimeError)`, raised on `403` by both, naming the App permission: "Custom properties" or "Actions".
- **Produces:** `Implementation.identity: Literal["organization", "domain"] = "organization"`. It is read from JSON with that default, and new scaffolds store `"domain"`.
- **Produces:** `platform_files(product: DataProduct, tier: int, client_id: str | None = None) -> dict[str, bytes]`. With a `client_id`, `.dmplt/platform.yaml` gains `domain_id: <product.domain_id>` and `databricks: {dev: {client_id: <client_id>}}`.
- **Produces:** `RepositoryPreviewModel.identity_ready: bool`.

- [ ] **Step 1: Failing tests.**
  - The client: both calls' paths and bodies; `403` → `MissingRepositoryPermission`.
  - `platform_files`: with and without `client_id`, YAML parsed and compared.
  - `Implementation` parsed from `{"language": "python", ...}` without `identity` → `"organization"`.
  - The router:
    - `test_create_refuses_pending_identity_409` (no GitHub call made);
    - `test_create_sets_property_then_opts_in_then_commits` (call order recorded by the mock);
    - `test_property_permission_missing_502_keeps_repo_url`;
    - `test_platform_yaml_has_client_id`;
    - `test_new_implementation_identity_is_domain`;
    - `test_preview_reports_identity_ready`.
- [ ] **Step 2: Run.** Expected: they fail.
- [ ] **Step 3: Implement.**
  - `create_repository` loads the domain and refuses `409` unless `identity_status == "ready"`.
  - After the repository exists (and `repo_url` is saved), it calls `set_custom_property(repo, "dmplt_domain", str(domain.id))` and `opt_in_oidc_template(repo)`, then renders and commits as today.
  - `refresh_platform_files` passes the domain's `dev_client_id` only for implementations with `identity == "domain"`.
  - **Under the fallback:** replace the two calls with a dispatch of the identity workflow (Task 6), and drop the opt-in.
- [ ] **Step 4: Run** `uv run pytest tests/unit -q` and `uv run ruff check backend`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(products): repositories carry their domain into OIDC and platform.yaml`.

---

### Task 9: Shared table locations, the Databricks client, and "Move to domain identity"

**Files:**
- Create:
  - `backend/use_cases/data_product/locations.py`;
  - `backend/infra/databricks_client.py`;
  - `tests/unit/use_cases/data_product/test_locations.py`;
  - `tests/unit/infra/test_databricks_client.py`.
- Modify:
  - `backend/use_cases/data_product/scaffold.py` (uses `locations`);
  - `backend/interface/routers/product_repository.py`;
  - `backend/interface/dependencies.py`;
  - `backend/infra/config.py`;
  - `tests/unit/interface/test_product_repository_router.py`.

**Interfaces:**
- **Produces:** in `locations.py`, moved from `scaffold.py` with no behavior change:
  - `TARGETS`;
  - `class TableLocation(NamedTuple): port: str; key: str; name: str; columns: list[dict]; locations: dict[str, str]`;
  - `def output_tables(product: DataProduct, snapshots: Snapshots, repo: str | None = None) -> dict[str, list[TableLocation]]` (port name → tables);
  - `def input_tables(product, snapshots) -> dict[str, list[TableLocation]]`.

  `scaffold.py`'s context is built from these. Every existing scaffold test passes unchanged.
- **Produces:** `class DatabricksError(RuntimeError)` with `status: int` and `class DatabricksNotFound(DatabricksError)`.
- **Produces:** `class DatabricksClient`:
  - `__init__(self, host: str, credential: AsyncTokenCredential, transport: httpx.AsyncBaseTransport | None = None)`;
  - `async get(self, path: str, params: dict | None = None) -> dict`;
  - `async patch(self, path: str, body: dict) -> dict`.

  Tokens are for scope `2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default`.
- **Produces:** `get_databricks_client() -> DatabricksClient | None`. It returns `None` when `DATABRICKS_HOST` is empty, and uses `ManagedIdentityCredential(client_id=AZURE_CLIENT_ID)` from `azure.identity.aio`.
- **Produces:** `POST /data-products/{id}/repository/domain-identity`, Platform Admin only. It answers:
  - `200` with the product;
  - `409` when already `identity == "domain"`, there is no implementation, or the domain identity is not ready;
  - `502` naming the failed step, after reporting the steps already done.

- [ ] **Step 1: Locations, refactor first.** Write `test_locations.py` from three existing scaffold cases:
  - two outputs colliding on a table name;
  - an input with a producer domain;
  - a port without a contract.

  Each asserts `TableLocation` values. Run (fails). Move the code (`_port_tables`, `_Keys`, `_server`, `_tables`, `_column`). Run `uv run pytest tests/unit/use_cases/data_product -q`: everything passes, including the untouched scaffold tests.
- [ ] **Step 2: Databricks client tests** (`httpx.MockTransport`, fake credential returning `"tok"`):
  - `test_sends_bearer_token`;
  - `test_404_raises_not_found`;
  - `test_error_carries_status_and_message` (Databricks `{"error_code", "message"}`);
  - `test_patch_sends_json`.

  Run (fail), implement, run (pass).
- [ ] **Step 3: Move-to-domain-identity tests** (router):
  - `test_move_sets_property_opts_in_transfers_and_refreshes`: asserts the order, and `PATCH /api/2.1/unity-catalog/schemas/dev.<schema>` with `{"owner": "<client id>"}` once per distinct `dev` schema of the product's outputs, then `PATCH /api/2.1/unity-catalog/tables/<full name>` for each table listed by `GET /api/2.1/unity-catalog/tables?catalog_name=dev&schema_name=<schema>`;
  - `test_move_skips_missing_schema` (`404` → skipped, still `200`);
  - `test_move_requires_admin`;
  - `test_move_twice_409`;
  - `test_move_databricks_failure_502_names_step`.
- [ ] **Step 4: Run** (fail), implement, run. Then the full unit suite and `ruff check backend`.
- [ ] **Step 5: Settings.** `AZURE_CLIENT_ID` comes from the backend identity, in `cd.yml` from the platform output (`vars.BACKEND_IDENTITY_CLIENT_ID`). Add that variable to `github_org`.
- [ ] **Step 6: Commit** `feat(products): move a product to its domain identity`.

---

### Task 10: UI: identity states, the disabled button and the move action

**Files:**
- Modify:
  - `frontend/src/types/index.ts`;
  - `frontend/src/hooks/useDomains.ts`;
  - `frontend/src/hooks/useDataProducts.ts`;
  - `frontend/src/pages/Domains/DomainCard.tsx`;
  - `frontend/src/pages/DataProducts/RepositoryPanel.tsx`;
  - `frontend/src/pages/DataProducts/CreateRepositoryModal.tsx`.
- Tests: next to each file (`*.test.tsx`).

**Interfaces:**
- **Consumes:** `identity_status`, `databricks_client_id` (Task 5); `identity_ready` (Task 8); the retry and move endpoints (Tasks 6 and 9).
- **Produces:**
  - `Domain.identity_status: 'ready' | 'pending' | 'failed' | 'none'`;
  - `Implementation.identity: 'organization' | 'domain'`;
  - `useRetryDomainIdentity()`;
  - `useMoveToDomainIdentity()`.

- [ ] **Step 1: Failing tests.**
  - `DomainCard` shows "Identity ready", "Identity pending" or "Identity failed". The `[Retry]` button appears for admins on `failed` only.
  - `RepositoryPanel`:
    - with `identity_ready: false`, the button is disabled and shows "Waiting for the domain's Databricks identity";
    - an admin sees "Move to domain identity" when `implementation.identity === 'organization'`;
    - after the move, the implementation line shows "Deploys as dmplt-<slug>-dev".
- [ ] **Step 2: Run** `npm test -- --run <files>` in `frontend/`. Expected: they fail.
- [ ] **Step 3: Implement**, following the existing `Button`, chip and `Modal` patterns. The move asks for confirmation ("Transfers its dev schemas to the domain principal").
- [ ] **Step 4: Run** `npm test -- --run`, `npm run lint`, `npm run build`. Expected: all pass, coverage ≥ 80%.
- [ ] **Step 5: Commit** `feat(frontend): domain identity states and the move to domain identity`.

---

### Task 11: `dmplt-gh-workflows` v2.1: the client id from `platform.yaml`

**Repository:** `D:\Projetos\GitHub\dmplt-gh-workflows`, branch `feat/v2.1` from `main`.

**Files:**
- Create: `scripts/platform_value.py`, `tests/test_platform_value.py`
- Modify: `.github/workflows/{python-data-product-ci.yml,scala-data-product-ci.yml,databricks-bundle-deploy.yml}`, `tests/test_workflows.py`, `README.md`

**Interfaces:**
- **Produces:** `python scripts/platform_value.py <platform.yaml> <dotted.key>`. It prints the value, or nothing when a key is missing, and exits 0. It exits 2 when the file is unreadable.
- **Produces:** the descriptor jobs output `client_id`.

- [ ] **Step 1: Failing tests.**
  - `test_platform_value.py`:
    - a present key (`databricks.dev.client_id`);
    - a missing key → empty output;
    - an unreadable file → exit 2.
  - `test_workflows.py`:
    - `test_bundle_and_deploy_take_the_client_id_from_platform_yaml`: every job with `DATABRICKS_CLIENT_ID` in `env` references `client_id` (descriptor output, or a step reading `platform_value.py`) before `vars.DATABRICKS_DEV_CLIENT_ID`;
    - the `bundle` jobs `need` `descriptor`.
- [ ] **Step 2: Run** `uv run --no-project --python 3.12 --with-requirements tests/requirements.txt pytest tests -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement.**
  - **Descriptor:** after the validation it runs `CLIENT_ID=$(python .../platform_value.py .dmplt/platform.yaml databricks.dev.client_id)` and writes the `client_id` output.
  - **`bundle`:** `needs: descriptor` and `DATABRICKS_CLIENT_ID: ${{ needs.descriptor.outputs.client_id || vars.DATABRICKS_DEV_CLIENT_ID }}`.
  - **Deploy workflow:**
    - check out `.dmplt-ci` at `v2`;
    - install `scripts/requirements.txt` with hashes;
    - compute the value into `$GITHUB_ENV`, falling back to `vars.DATABRICKS_DEV_CLIENT_ID`;
    - keep the "fail fast" message when both are empty.
  - Every job keeps the `permissions` rule (tests already enforce it).
- [ ] **Step 4: Run** the tests and `actionlint` (docker). Expected: all pass.
- [ ] **Step 5: README:** where the client id comes from, and the fallback until the migration ends.
- [ ] **Step 6: Commit, PR, merge, tag.**
  1. Commit `feat: deploy as the product's domain principal, read from platform.yaml`.
  2. Open a PR to `main`.
  3. After green checks and the owner's OK, merge (merge commit).
  4. `git tag -a v2.1.0 -m "..."` and `git tag -f v2`, then `git push origin v2.1.0` and `git push -f origin v2`.

---

### Task 12: Rollout, live validation and retiring `dmplt-deploy-dev`

**Files:** Modify:
- the spec (Verified Facts: live results);
- `infra/terraform/data_plane/{main.tf,compute.tf,outputs.tf}`;
- `infra/terraform/github_org/main.tf`;
- `infra/terraform/README.md`.

- [ ] **Step 1: Platform release.**
  1. Open the PR to `develop` with Tasks 4–10.
  2. Release `develop` → `main` (squash) and tag `v0.7.0`. Give the owner the `gh` merge command.
  3. The owner adds **Custom properties: write** and **Actions: write** to the App `dmplt`, and accepts them on the installation. The installation must include `data-mesh-plt`: check it under the App's installation settings.
- [ ] **Step 2: Every domain gets its identity.** Run `domain-identities.yml` manually. Expected: guard `auto`, one principal per domain, each domain "Identity ready" in the UI.
- [ ] **Step 3: Live checks** (record each in Verified Facts).
  1. Create a domain `probe-a` → Ready within the run.
  2. Create a product in it, with an output contract that has a `dev` server, then Create repository (Python). The CI goes green, and the deploy to `dev` succeeds. The bundle's job creator (`databricks jobs get`) is `dmplt-probe-a-dev`.
  3. In a repository of another domain, change `.dmplt/platform.yaml`'s client id to `probe-a`'s and push to a branch. `bundle validate` fails with a federation error.
  4. Rename `probe-a`. The next run is `review`; after approval the principal is renamed, with the same application id.
- [ ] **Step 4: Move the existing v2 product repositories.** Use "Move to domain identity" on each; check their next deploy is green.
- [ ] **Step 5: Retire `dmplt-deploy-dev`.**
  - Remove `module "deploy_identity_dev"` and its entry in the cluster policy permissions from `data_plane`, and the organization variable `DATABRICKS_DEV_CLIENT_ID` from `github_org`.
  - `plan`: expected destroys of exactly the principal, its policy, its workspace assignment, and the variable. The owner applies.
  - Then, in `dmplt-gh-workflows`, remove the `vars.DATABRICKS_DEV_CLIENT_ID` fallback, tag `v2.2.0`, and move `v2`.
- [ ] **Step 6: Clean up the probe domain** and its repository (archive). Leave its principal, per the README's manual removal.
- [ ] **Step 7: Commit** `docs: record domain identity live results; retire the organization-wide deploy principal`.
