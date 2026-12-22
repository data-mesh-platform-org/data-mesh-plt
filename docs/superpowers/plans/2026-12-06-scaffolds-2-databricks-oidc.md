# Scaffolds Plan 2: Databricks Deploy Identity Through GitHub OIDC Implementation Plan

**Status:** Implemented in this repository — PR #69, on `develop`, not released yet (`modules/deploy_identity`, `github_org` stack). The checkboxes below were not ticked during execution.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let any product repository in `data-mesh-platform-org` deploy its bundle to the Databricks `dev` catalog through GitHub OIDC, with no secret, and prove it with a smoke repository.

**Architecture:** One Databricks-managed service principal, `dmplt-deploy-dev`, trusts GitHub's OIDC issuer through one federation policy matching the token claim `repository_owner_id` (the organization's immutable id), for the audience `https://github.com/data-mesh-platform-org` that the workflows request. No GitHub OIDC setting is changed (owner's choice on 2026-12-06; see the spec's identity table, approach 1b).

**Tech Stack:** Terraform (databricks provider, account and workspace aliases), GitHub REST (`gh api`), Databricks CLI.

**Spec:** `docs/superpowers/specs/2026-12-05-product-scaffolds-design.md` (sections 9, 11, 12, Risks)

**Depends on:** Plan 1 tagged (`dmplt-gh-workflows@v2`, `dmplt-tech-scaffolds` `scripts/render.py`).

## Global Constraints

- The `data_plane` stack is applied **manually by an operator** (`infra.yml` covers only `platform`). The executor writes the code and runs `terraform plan`; the user runs `terraform apply`.
- Principal display name: `dmplt-deploy-dev`. Grants on catalog `dev` only: `USE_CATALOG`, `CREATE_SCHEMA`.
- Federation policy:
  - issuer `https://token.actions.githubusercontent.com`;
  - `subject_claim = "repository_owner_id"`, `subject = "359737315"` (`gh api orgs/data-mesh-platform-org --jq .id`);
  - `audiences = ["https://github.com/data-mesh-platform-org"]`, which the workflows send as `DATABRICKS_TOKEN_AUDIENCE` (Task 1 finding).
- **Everything is Terraform.** Databricks resources live in `data_plane`. GitHub Actions variables live in a new stack, `infra/terraform/github_org`, applied manually like `data_plane`. The only manual change is the App's permission, which no provider manages.
- Organization Actions variable: `DATABRICKS_DEV_CLIENT_ID` (application id, not a secret).
- GitHub App `dmplt`: add the repository permission **Workflows: read and write**. Nothing else changes.
- No fixed cost: the smoke run is one serverless job run.
- Commit messages carry no Claude or Claude Code attribution.

## Review Focus

- **The `databricks_grants` on `dev` is authoritative.** Adding a second `databricks_grants` for the same catalog would strip the `dmplt-devops` grants. Task 2 extends the existing resource instead, and the plan must show no removal.
- **A token for another audience** (a workflow that does not set `DATABRICKS_TOKEN_AUDIENCE`) is refused by Databricks. Task 4 checks it with one negative call.
- **The audience the CLI sends** differs from the policy's. Task 1 pins it before any apply.
- **Serverless jobs disabled** for the principal. Task 4's run proves it, or shows the error to fix.

---

### Task 1: Verify the federation resource, the audience and the subject semantics

**Files:** Modify `docs/superpowers/specs/2026-12-05-product-scaffolds-design.md` (Risks section: record the answers).

- [ ] **Step 1: Find the first databricks provider version with `databricks_service_principal_federation_policy`.** In a scratch folder, write a `versions.tf` requiring `databricks/databricks` `~> 1.0`, run `terraform init -upgrade`, then `terraform providers schema -json | python -c "import json,sys; s=json.load(sys.stdin); print([k for k in next(iter(s['provider_schemas'].values()))['resource_schemas'] if 'federation_policy' in k])"`. Record the resolved version and the resource's argument names (`oidc_policy` block: `issuer`, `audiences`, `subject`, `subject_claim`).
- [ ] **Step 2: Pin the audience.** Read the current Azure Databricks page "Enable workload identity federation for GitHub Actions" (`learn.microsoft.com/azure/databricks/dev-tools/auth/provider-github`) and the CLI's `github-oidc` source in `databricks/databricks-sdk-go` (`config/auth_github_oidc.go`). Record which audience the CLI requests when `DATABRICKS_TOKEN_AUDIENCE` is unset. The policy's `audiences` must contain exactly that value.
- [ ] **Step 3: Check the repository-level opt-out.** Run `gh api repos/data-mesh-platform-org/data-mesh-plt/actions/oidc/customization/sub` and read GitHub's REST docs for `PUT /repos/{owner}/{repo}/actions/oidc/customization/sub`. Record whether `{"use_default": true}` keeps the GitHub default `repo:` subject when an organization template exists. If the docs are unclear, Task 3 Step 3's dispatch is the test.
- [ ] **Step 4: Commit** `docs: record OIDC federation facts for the scaffolds rollout`.

---

### Task 2: Terraform — principal, grants and federation policy

**Files:**
- Create: `infra/terraform/modules/deploy_identity/{main.tf,variables.tf,outputs.tf,versions.tf}`
- Modify: `infra/terraform/modules/unity_catalog/{main.tf,variables.tf}`, `infra/terraform/data_plane/{main.tf,outputs.tf,versions.tf}`, `infra/terraform/README.md`

**Interfaces:**
- Produces: module `deploy_identity`.
  - Inputs: `display_name`, `workspace_numeric_id`, `github_org_id` (number), `audiences` (list of strings).
  - Providers: `databricks.account`, `databricks.workspace`.
  - Outputs: `application_id`.
- Produces: `unity_catalog` variable `deploy_principals: map(string)` (catalog key → application id), default `{}`.
- Produces: `data_plane` output `deploy_dev_client_id`.

- [ ] **Step 1: Bump the provider** in `data_plane/versions.tf` and in the modules that pin it, to the version from Task 1. `terraform init -upgrade` succeeds.
- [ ] **Step 2: Write `deploy_identity`:**
  - `databricks_service_principal` (account provider, `display_name`, no `application_id`, so it is Databricks-managed);
  - `databricks_mws_permission_assignment` with `permissions = ["USER"]`;
  - `databricks_service_principal_federation_policy` with `oidc_policy = { issuer = "https://token.actions.githubusercontent.com", audiences = var.audiences, subject_claim = "repository_owner_id", subject = tostring(var.github_org_id) }`.
- [ ] **Step 3: Extend `databricks_grants.devops`** in `unity_catalog/main.tf` with `dynamic "grant"` over `lookup(var.deploy_principals, each.key, null) == null ? [] : [var.deploy_principals[each.key]]`, granting `["USE_CATALOG", "CREATE_SCHEMA"]`. The resource name stays the same, so there is no state move.
- [ ] **Step 4: Wire `data_plane/main.tf`:**
  - `module "deploy_identity_dev"` with `github_org_id = 359737315` and `audiences = ["https://github.com/data-mesh-platform-org"]`;
  - `deploy_principals = { dev = module.deploy_identity_dev.application_id }` on `unity_catalog`;
  - output `deploy_dev_client_id`.
- [ ] **Step 5: `terraform fmt -check` and `terraform validate` pass. `terraform plan` shows only additions:** the principal, the assignment, the policy, and an in-place update of `databricks_grants.devops["dev"]` that adds one grant and removes none. A removal stops the task.
- [ ] **Step 6: README.** Add a "Product deploy identity" section with the apply order (`data_plane`, then `github_org`) and the rollback.
- [ ] **Step 7: Commit** `feat(infra): dmplt-deploy-dev principal with a GitHub OIDC federation policy`. Ask the user to run `terraform apply` in `infra/terraform/data_plane`, then read `terraform output deploy_dev_client_id`.

---

### Task 3: GitHub Actions variables as Terraform (stack `github_org`)

Every GitHub setting this rollout changes is codified here, so a new organization replicates it and nothing drifts. No OIDC setting changes (approach 1b). The only manual step is the App's permission (Step 6), which no Terraform provider manages.

**Files:**
- Create: `infra/terraform/github_org/{backend.tf,providers.tf,versions.tf,remote_state.tf,main.tf,variables.tf,terraform.tfvars.example}`
- Modify: `infra/terraform/README.md`, `.gitignore` if `terraform.tfvars` of the new stack is not already ignored

**Interfaces:**
- Consumes: the `platform` state output `workspace_url`, and the `data_plane` state output `deploy_dev_client_id` (Task 2).
- Produces, in the GitHub organization `data-mesh-platform-org`:
  - the organization variable `DATABRICKS_DEV_CLIENT_ID`;
  - the `data-mesh-plt` repository variables `DATABRICKS_HOST` and `SCAFFOLDS_REF`, consumed by Plan 3's `cd.yml`.

- [ ] **Step 1: Stack skeleton.**
  - `backend.tf`: `azurerm`, `key = "github_org.tfstate"`, the same storage account as `data_plane`, plus `use_azuread_auth = true`.
  - `versions.tf`: `integrations/github` pinned to the current major.
  - `providers.tf`: `provider "github" { owner = "data-mesh-platform-org" }`, authenticated through `GITHUB_TOKEN`. The operator exports it from `gh auth token`; the token needs `admin:org` (organization variables) and `repo`.
  - `remote_state.tf`: `platform` and `data_plane`.
- [ ] **Step 2: Resources (`main.tf`):**
  - `github_actions_organization_variable` `DATABRICKS_DEV_CLIENT_ID`, `visibility = "all"`, value from `data_plane`;
  - `github_actions_variable` `DATABRICKS_HOST` (`https://` + the `platform` `workspace_url`, unless it already carries the scheme) and `SCAFFOLDS_REF` (variable `scaffolds_ref`, default `"v2.0.0"`) on `data-mesh-plt`.
- [ ] **Step 3: `terraform fmt -check`, `terraform validate`, `terraform plan`.** The plan shows three creations and nothing else. Commit `feat(infra): GitHub Actions variables as code`.
- [ ] **Step 4: The user applies** (`terraform apply` in `infra/terraform/github_org`).
- [ ] **Step 5: Drift check.** A second `terraform plan` reports no changes.
- [ ] **Step 6: App permission (manual, not manageable by Terraform).**
  - GitHub → Organization settings → Developer settings → GitHub Apps → `dmplt` → Permissions → Repository → **Workflows: Read and write** → Save.
  - Accept it on the installation: Organization settings → GitHub Apps → `dmplt` → Review request.
  - Verify: `gh api orgs/data-mesh-platform-org/installations --jq '.installations[] | select(.app_slug=="dmplt") | .permissions.workflows'` → `write`.
  - Document it in `infra/terraform/README.md` as the one manual GitHub step, next to the App's existing setup.

---

### Task 4: Smoke repository — CI, deploy and run through OIDC

**Files:** none in `data-mesh-plt`. A throwaway repository `data-mesh-platform-org/dp-smoke-oidc`.

- [ ] **Step 1: Render the sample** from the `v2.0.0` tag of `dmplt-tech-scaffolds`: `python scripts/render.py python-data-product out --set repo_name=dp-smoke-oidc --set databricks_host=<workspace URL>`. The sample's `dev` locations (`dev.risco_exposicao_credito.*`) are usable as they are, because the job creates the schema.
- [ ] **Step 2: Push it:** `gh repo create data-mesh-platform-org/dp-smoke-oidc --private --source out/dp-smoke-oidc --push`.
- [ ] **Step 3: Open a PR** with a one-line README change. Expected: every CI job passes, including "Validate Databricks bundle" through OIDC (not skipped).
- [ ] **Step 4: Merge.** Expected: the deploy workflow passes (`databricks bundle deploy -t dev`).
- [ ] **Step 5: Run:** `gh workflow run deploy.yml -R data-mesh-platform-org/dp-smoke-oidc -f run=true`, then `gh run watch`. Expected: the job run succeeds. Then `databricks tables get dev.risco_exposicao_credito.exposicao_credito` (operator login) shows the columns `id`, `valor`, `data ref`.
- [ ] **Step 6: Negative check.** In the smoke repository, run a workflow job that calls `databricks current-user me` with `DATABRICKS_AUTH_TYPE=github-oidc` and the client id but `DATABRICKS_TOKEN_AUDIENCE=https://example.invalid`. Expected: it fails to authenticate (the policy accepts only its audience).
- [ ] **Step 7: Clean up:**
  - `databricks schemas delete dev.risco_exposicao_credito --force`;
  - `databricks bundle destroy -t dev --auto-approve` from the rendered folder;
  - `gh repo archive data-mesh-platform-org/dp-smoke-oidc --yes`.
- [ ] **Step 8: Record the outcome** (versions, audience, any surprise) in the spec's Risks section and commit `docs: OIDC smoke results for the scaffolds rollout`.
