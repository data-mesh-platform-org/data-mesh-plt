# Data Mesh Platform — Terraform Infrastructure

All Azure infrastructure is managed here. Region: `westus2`.

## Layout

The config is split into independent **stacks** (separate state files) so that no
provider configuration ever depends on a value that is unknown at plan time. This
removes the chicken-and-egg the old monolithic root suffered (the
`databricks.workspace` provider was configured from a workspace created in the same
apply, which broke `import` and any non-`-target` `plan`).

```
infra/terraform/
  bootstrap/    one-time: creates the remote state storage (local state)
  modules/      shared modules (core, backend_app, frontend, storage,
                identities, databricks_workspace, unity_catalog)
  platform/     Azure layer: identities, core, apps, storage, Databricks WORKSPACE
                  state key: platform.tfstate · providers: azurerm, azuread
  data_plane/   Databricks layer: metastore, catalogs, grants (Unity Catalog)
                  state key: data_plane.tfstate · providers: databricks
                  reads platform outputs via terraform_remote_state
```

`data_plane` configures its `databricks.workspace` provider from the **platform**
stack's remote state. Those values are committed to state, hence known at plan time
— so each stack runs with a plain `terraform apply` (no `-target` gymnastics).

> **Shell note.** All `terraform`, `az`, `cd` and `terraform output` commands are
> identical on every OS. Only two things differ between shells: setting an
> environment variable, and which import helper you call. Both variants are shown
> below — PowerShell (Windows) and bash (Linux/macOS/Git Bash).

## 0. One-time bootstrap (remote state backend)

```bash
cd bootstrap
az login
terraform init
terraform apply -var="subscription_id=<SUB_ID>"   # creates dmplttfstate storage
cd ..
```

## 1. Platform stack

PowerShell:

```powershell
cd platform
Copy-Item terraform.tfvars.example terraform.tfvars   # fill in real values (gitignored)
terraform init
```

bash:

```bash
cd platform
cp terraform.tfvars.example terraform.tfvars          # fill in real values (gitignored)
terraform init
```

### Import pre-existing resources (first run only)

If the resource group `dmplt-rg` and friends already exist (created previously by
`scripts/azure-setup.sh`), import them so Terraform does not try to recreate them.

PowerShell:

```powershell
$env:SUBSCRIPTION_ID = "<SUB_ID>"
./import.ps1
terraform plan    # MUST show zero destroy/replace on imported resources
```

bash:

```bash
export SUBSCRIPTION_ID=<SUB_ID>
bash import.sh
terraform plan    # MUST show zero destroy/replace on imported resources
```

Imported: `dmplt-rg`, `dmpltacr`, `dmplt-cae`, `dmplt-ca-backend`,
`dmplt-stapp-frontend`. **New** (not imported, created by apply): the data storage
account `dmpltsta`, the Databricks workspace, the access connector, and the storage
role assignment.

> **Log Analytics note.** `dmplt-cae` may have been created with an auto-generated
> Log Analytics workspace (names like `workspace-dmpltrg…`). This config declares an
> explicit `dmplt-law`. Before `apply`, either import the existing LAW as
> `module.core.azurerm_log_analytics_workspace.main`, or verify `terraform plan`
> shows **no destroy/replace on `dmplt-cae`**.

### Apply

Creating Azure role assignments (`azurerm_role_assignment.uc_storage`, devops
Contributor) requires **Owner** or **User Access Administrator** — plain
`Contributor` cannot. Run with a privileged identity or grant the CI principal
`User Access Administrator`.

```bash
terraform apply
```

### Drift

Each setting has one owner. Terraform owns the shape of the resources; `cd.yml`
owns what changes per release on `dmplt-ca-backend` (image, env, secrets, CORS)
and the Static Web Apps deploy action records the repository and branch. Those are
listed in `lifecycle.ignore_changes`. Change everything else here, not in the portal
or with `az`, or the next apply reverts it.

`infra.yml` also runs every Monday on `main` with `terraform plan
-detailed-exitcode`: the run fails, and GitHub emails you, when live Azure no longer
matches the code. Reconcile by codifying the live value or by reverting the manual
change, until `plan` reports no changes.

The OIDC subject of the CI federated credentials contains the repository
(`github_repo`). The organization uses GitHub's immutable subject claims, so it
carries names and numeric IDs: `repo:<owner>@<owner_id>/<repo>@<repo_id>:...`. After
renaming or transferring the repository, update it and apply, or CI can no longer
log in to Azure. The exact subject GitHub sent is in the `azure/login` error
(`AADSTS700213 ... presented assertion subject '...'`).

## 2. Grant the admin SP account-admin (one-time)

The `dmplt-admin` service principal must be a Databricks **account admin** so the
data_plane stack can create the Unity Catalog metastore. This grant must be done
once by an existing account admin (an Azure AD Global Administrator is one).

> Terraform cannot do this grant — the provider's `access_control_rule_set` has no
> `account_admin` role. Use the SCIM API instead (the script below) or the console.

**Automated (recommended, idempotent):** first apply the `databricks_bootstrap`
stack to register the SP, then run the grant script:

```bash
cd databricks_bootstrap
terraform init && terraform apply          # registers dmplt-admin in the account
ACCOUNT_ID=<databricks-account-id> bash grant-account-admin.sh
```

The script (`grant-account-admin.sh`) gets an Azure CLI token, finds the SP and adds
the `account_admin` role via the Databricks CLI — additively (it never manages a
list of admins) and idempotently. Requires `az` (logged in as Global Admin), the
[Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) and `jq`.

**Manual alternative:** in the Account Console (https://accounts.azuredatabricks.net)
→ User management → Service principals → `dmplt-admin` → toggle **Account admin**.

The **Databricks Account ID** comes from the same console → it goes into
`data_plane/terraform.tfvars`.

## 3. Data plane stack (Unity Catalog)

PowerShell:

```powershell
cd ../data_plane
Copy-Item terraform.tfvars.example terraform.tfvars   # set databricks_account_id
terraform init
terraform apply
```

bash:

```bash
cd ../data_plane
cp terraform.tfvars.example terraform.tfvars          # set databricks_account_id
terraform init
terraform apply
```

`terraform_remote_state` pulls the workspace URL/id, storage, connector and SP ids
from the platform stack automatically — no manual wiring.

## 4. Read access for people

The catalogs are owned by the `dmplt-admin` service principal, so by default people
would not see them (Unity Catalog only shows catalogs you have a privilege on).
`data_plane` creates the account group **`dmplt-readers`** and grants it read
(`USE_CATALOG` + `USE_SCHEMA` + `SELECT`, inherited by all schemas/tables) on every
catalog, in the same authoritative `databricks_grants` as the other principals. List
its members in `data_plane/terraform.tfvars` (not committed):

```hcl
reader_user_names = ["you@example.com"]
```

Not `account users` for read: that built-in group also holds every service
principal, so the product principals (below) would read `pre` and `pro`.
`account users` gets `USE_CATALOG` only, on every catalog. That privilege reads
nothing: it lets a principal see the catalog, so the platform grants only
`USE_SCHEMA` and `SELECT` when it applies an access request.

## 5. Product deploy identity (GitHub OIDC)

Product repositories deploy their Databricks Asset Bundles to the `dev` catalog as
`dmplt-deploy-dev`, a Databricks-managed service principal with no secret
(`modules/deploy_identity`, applied with `data_plane`):

- Its federation policy accepts GitHub Actions OIDC tokens whose
  `repository_owner_id` is `data-mesh-platform-org`'s id (`359737315`), for the
  audience `https://github.com/data-mesh-platform-org`, which the reusable workflows in
  `dmplt-gh-workflows` v2 request.
- It is a workspace user with `USE_CATALOG` and `CREATE_SCHEMA` on `dev` only; it owns
  the schemas products create there.
- It may create clusters only through the policy `dmplt-product-jobs` (job clusters,
  allowed runtimes and node types, at most 2 workers), which the Scala template's job
  cluster looks up by name. The policy lives in `data_plane/compute.tf`.
- `github_org`'s `scaffolds_ref` must be a commit SHA of `dmplt-tech-scaffolds`: the
  templates run inside the backend, and a tag can be moved.

Apply order: `data_plane` (the principal; `terraform output deploy_dev_client_id`),
then `github_org` (publishes that id as the organization variable
`DATABRICKS_DEV_CLIENT_ID`). Rollback: `terraform destroy -target` the
`module.deploy_identity_dev` resources and drop the `dev` entry of
`deploy_principals`; products' deploys then fail with a message naming the variable.

**Domain principals** (spec
`docs/superpowers/specs/2026-12-07-domain-identities-and-data-access-design.md`)
replace `dmplt-deploy-dev`, one per domain. They take every right from the group
`dmplt-domain-principals-dev`, created here:

- the workspace (`USER`);
- `CAN_USE` on `dmplt-product-jobs`;
- `USE_CATALOG` and `CREATE_SCHEMA` on `dev`.

The stack `domain_identities` (§6) only manages each principal's membership of the
group and its workspace assignment (a group assignment is not enough for the OIDC
token exchange).
The catalog grants and the policy permissions are authoritative resources of this
stack, so no other stack writes them.

**The backend principal.** `dmplt-backend` is the Container App's managed identity
(`platform` output `backend_identity_client_id`) as a Databricks principal, a
workspace user with `USE_CATALOG`, `USE_SCHEMA` and `MANAGE` on every catalog. It
grants and revokes approved access through the Unity Catalog REST API. It holds no
account right.

**The domain in the OIDC token** (`github_org/oidc.tf`). The organization custom
property `dmplt_domain` (the domain's id, editable by organization actors only) is
added to Actions OIDC tokens as `repo_property_dmplt_domain`, and the organization
subject template is `["repository_owner_id", "repo_property_dmplt_domain",
"environment"]`. Only repositories that opt in use it: the platform sets the property
and opts in each repository it creates, so their `dev` tokens carry
`sub = repository_owner_id:359737315:repo_property_dmplt_domain:<domain id>:environment:dev`.
The claim setting has no Terraform resource: `terraform_data.dmplt_domain_claim`
calls the REST endpoint with `gh`, so apply with `GITHUB_TOKEN="$(gh auth token)"`
and `gh` on `PATH`, from a token with `admin:org`.

Manual App permissions (no provider manages them): the App `dmplt` needs the
**organization** permission **Custom properties: Read and write** (to set
`dmplt_domain`) and the repository permission **Actions: write** (to opt a
repository in to the template, and to dispatch `domain-identities.yml`), accepted on
the installation, and the installation must include `data-mesh-plt`. The property is
editable by organization actors only, so the repository-level Custom properties
permission is not enough: GitHub answers `422 Actor doesn't have permissions to edit
properties`. The platform sets the value through `PATCH /orgs/{org}/properties/values`,
which only the organization permission covers.

## 6. Domain identities (`domain_identities`)

One Databricks service principal per platform domain, `dmplt-<domain slug>-dev`,
keyed by the domain's id. Each has one federation policy that accepts the Actions
OIDC token of its domain's product repositories in the `dev` environment
(`sub = repository_owner_id:359737315:repo_property_dmplt_domain:<domain id>:environment:dev`,
§5), is a member of `dmplt-domain-principals-dev` and is assigned to the workspace.

Each domain also has three schemas in every catalog (`dev`, `pre` and `pro`), empty until
a product writes to them. The domain's products share them, and each table records its
product in the property `dmplt.product` (a volume, in its comment):

| Schema | Holds |
|---|---|
| `b_<domain>` | bronze: data and files as they arrived |
| `s_<domain>` | silver: working tables of the domain's products |
| `g_<domain>` | gold: the tables of the domain's data contracts |

`<domain>` is `catalog.domains.schema_name`, taken from the name the domain was created
with. Renaming the domain does not change it: a new name would be a new schema. The
domain's principal owns its schemas in `dev`, which takes no grant. In `pre` and `pro` no
domain has a principal yet, so `dmplt-admin` owns them. Do not add `databricks_grants` to
them: it is authoritative and would remove the access the platform gives to readers.

**How it runs.** `.github/workflows/domain-identities.yml`, never by hand in normal
operation. The platform dispatches it when a domain is created or deleted (and on an
admin's retry); a daily run and every push to `main` touching the stack reconcile. It:

1. reads the domains from the platform (`GET /api/v1/internal/domains`) with a
   GitHub OIDC token for the API's audience, which the platform accepts only from
   this workflow on `main`. The list includes the domains deleted in the platform,
   marked `removed`, until their principal is gone;
2. checks what each deleted domain still holds (`check_removed.sh`, `removable.py`):
   anything in its bronze, silver and gold schemas, any other schema its principal owns,
   and jobs it created or runs. Those that hold nothing leave the stack;
3. plans, and `plan_guard.py` classifies the plan: **blocked** when anything else
   would be deleted, or anything replaced (the job fails), **review** when an
   existing principal, policy or membership would change (a renamed domain renames
   its principal), **auto** when it only creates, removes those domains or updates
   the stack's outputs, **noop** otherwise;
4. applies an `auto` plan at once; a `review` plan waits in the environment
   `domain-identities-review` for its reviewer (`github_org` variable
   `identity_reviewer`), then is planned, guarded and applied again;
5. reports every domain's client id to the platform
   (`PUT /api/v1/internal/domains/{id}/identity`), so the domain shows "Identity
   ready" (its schemas exist by then) and its repositories can be created, and what
   became of each deleted domain's principal (`PUT /api/v1/internal/domains/{id}/removal`).

Both jobs sign in to Azure as `dmplt-admin` through federated credentials on the
environments `domain-identities` and `domain-identities-review`
(`modules/identities`); `dmplt-admin` needs Storage Blob Data Contributor on the
state account (`platform/grant-ci-permissions.sh`, grant 2b). The domain list's
token is stored in this stack's state by the `http` data source; it expires within
minutes and opens only the domain list.

**When a principal and its schemas are removed.** Only when the platform recorded the
domain's deletion and nothing is left in them. They hold the products' tables, and an
empty or wrong domain list must not take those away, so a domain that is merely missing
from the list keeps everything and its run is blocked. The guard is the only barrier: Terraform's
`prevent_destroy` allows no exception. The stack cannot be planned from a laptop, since the
platform answers the domain list only to the workflow.

**A deleted domain that still holds something** keeps its principal and its schemas, and
blocks nobody. Each run warns with what is left, such as `schema dev.g_riscos (3 tables)`.
Drop or move what is in them, transfer or drop any other schema, delete or take over
those jobs, and the next run removes the rest. Until then no new domain may take its name.

**A schema that already exists** fails the apply, which names it. Drop it if it is empty, or
rename it (`databricks schemas update dev.g_riscos --new-name <other>`), and run the
workflow again.

**A blocked run** means a domain left the list with no recorded deletion: deleted before
the platform recorded deletions (v0.6.2 and earlier), or straight in the database. Find out
why first. If the domain is really gone, record its deletion in the platform's database
and run the workflow again:

```sql
INSERT INTO catalog.removed_domains (id, name, schema_name)
VALUES ('<domain id>', '<name>', '<its schemas'' name, without b_, s_ or g_>');
```

Without `schema_name`, a domain with tables stays blocked: the stack plans to delete its
schemas. The run also blocks when the platform is rolled back to a version that does not
list `schema_name` (v0.7.0 and earlier); it recovers on its own with the next version.

Without access to the database, remove it by hand:

1. Transfer the schemas the principal owns in `dev` to another owner, or drop them. In
   `pre` and `pro`, drop its `b_`, `s_` and `g_` schemas if they are empty.
2. `terraform state rm` its resources (`databricks_service_principal.domain`,
   `databricks_service_principal_federation_policy.domain`,
   `databricks_group_member.domain`, `databricks_mws_permission_assignment.domain`,
   each `["<domain id>"]`, and the nine
   `databricks_schema.domain["<domain id>/<catalog>/<layer>"]`), from
   `domain_identities/` with `az login` as an account admin.
3. Delete the principal in the Databricks account console.
4. Run the workflow. Its apply takes the domain out of the stack's `identities` output,
   which `terraform state rm` leaves as it was.

**Apply order for a new environment:** `platform` (federated credentials, the
`backend_url` output), `grant-ci-permissions.sh` (grant 2b), `data_plane` (the
group), `github_org` (environments and variables), then run the workflow.

## 7. Access requests (`access-reconcile.yml`)

People and domains request read access to an output port in the platform; the
producing domain's Data Owner approves it for 30, 90 or 180 days. The backend
applies the decision in Unity Catalog through the permissions REST API, as its
managed identity, which has `MANAGE` on every catalog (`backend_principal` in
`data_plane`). It grants only `USE_SCHEMA` on schemas and `SELECT` on tables, so
nothing it writes is owned by the authoritative catalog grants above. A domain's bronze
and silver schemas open to nobody this way, and its gold only to its own contracts.

- **Daily pass:** `.github/workflows/access-reconcile.yml` calls
  `POST /api/v1/internal/access/reconcile` with a GitHub OIDC token for
  `vars.PLATFORM_OIDC_AUDIENCE` (the same variable `domain-identities.yml` uses). It
  expires due requests, then adds and removes grants. A run fails when the pass
  stopped.
- **Removal limit:** a full pass that would remove more than 20% of the managed
  grants it found, or more than 50, applies nothing. What a request gave until it
  expired or was revoked counts neither as removed nor as found. Change the limits
  with the backend settings `ACCESS_MAX_REMOVAL_RATIO` and `ACCESS_MAX_REMOVALS`. A
  Platform Admin reviews a dry run on the **Access reconciliation** page and forces
  it there.
- **Catalog Explorer:** `modules/unity_catalog` sets each catalog's access-request
  destination to `<platform>/data-products` (`databricks_rfa_access_request_destinations`),
  from the `platform` stack's `frontend_url` output. Until `platform` is applied
  with that output, `data_plane` plans no destination.

## Steady state

After bootstrap + the one-time grant: `terraform apply` in `platform/`, then in
`data_plane/`. The grant and import steps are never repeated.

## Outputs

- platform: `admin_client_id`, `devops_client_id`, `workspace_url`,
  `admin_client_secret` (sensitive), plus the wiring outputs the data_plane reads.
- data_plane: `catalog_names`, `metastore_id`, `deploy_dev_client_id`,
  `domain_principals_group_id`.

Retrieve sensitive outputs: `terraform output -raw admin_client_secret` (in
`platform/`).

## Costs

Only fixed cost is ACR Basic (~$5/mo). Databricks Premium has no idle cost (DBU
pay-per-use); no clusters/SQL warehouses are provisioned here. Storage is Standard
LRS; Container App scales to zero; Static Web App is Free.
