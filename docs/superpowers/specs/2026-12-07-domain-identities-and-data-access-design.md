# Domain Identities and Data Access Requests Design

**Date:** 2026-12-07
**Status:** Approved by the owner (2026-12-07). Part A (plan 1) implemented in PR #71, on `develop`, not released yet. Part B (plan 2) in review in PR #72.

## Why

Today, two shortcuts stand in for access control on the data plane:

1. **One deploy identity for the whole organization.** Every product repository
   deploys to `dev` as `dmplt-deploy-dev`. Its federation policy accepts any GitHub
   Actions token of the organization (`repository_owner_id`). Any repository can
   therefore deploy, overwrite or drop any product's tables. That principal owns every
   product schema in `dev`.
2. **One group that reads everything.** People read every catalog through
   `dmplt-readers`. Its members are a list of emails, `reader_user_names`, kept in a
   Terraform file that is not committed. Nobody asks and nobody approves, and the
   platform knows nothing about it.

The owner wants the data mesh model instead:

- **The domain is the unit of identity.** Each domain has its own principal. Its
  products deploy and run as that principal, and reach only what is theirs.
- **Access is requested and approved.** A person or a domain asks for an output
  port. The owner of the producing domain approves. The platform records the
  decision and applies it in Unity Catalog. It also takes the access away when
  the decision is reversed.

The contract access spec (`2026-11-26-contract-access-layers-design.md`) lists this
as its follow-up ("request access to an output port, approved by the owner, applied
as a `GRANT` in Unity Catalog"). The product scaffolds spec
(`2026-12-05-product-scaffolds-design.md`, §12) built the shortcuts above as a first
step.

## Decisions Made With the Owner (2026-12-07)

1. **One service principal per domain**, not per product and not one for the
   organization. The owner proposed it.
2. **The trust between repositories and a domain principal is an attribute of the
   repository.** A repository custom property, set by the platform, travels in the
   GitHub Actions OIDC token. The alternative was Entra ID's Flexible FIC, matching
   repository names by prefix. The owner chose the attribute version, rated 8.5/10
   against 3/10 for Flexible FIC.
3. **Consumers are people and domains.** An approved request grants read to a person
   or to the domain's principal.
4. **Domain principals are created by Terraform, run by a pipeline the platform
   triggers.** The backend never holds Databricks account-admin rights.
5. **Improvements toward 10/10, approved:** verification A0 first, reconciler guards (removal limit, dry run, access outside the platform), time-limited access with renewal, acceptance of the contract's terms of use, and least privilege for the identity pipeline (if verified). Signing in with Entra ID becomes its own spec, released before Part B.
6. **The Python template stays on the Databricks serverless Python (3.12)**
   (unrelated to this design, recorded the same day).

## Standards: ODPS v1.1.0 and ODCS v3.2.0

- **ODPS** has no access model. An output port points at its contract
  (`outputPorts[].contractId`), and the data's terms live there. Access is therefore
  requested **for an output port that has a contract**. A port without a contract
  cannot be requested. This matches the scaffolds spec's tier rule: such a port
  cannot be consumed through the platform.
- **ODCS** models access in `roles[]`: `role` (the IAM role), `access` (the type of
  access), `firstLevelApprovers`, `secondLevelApprovers`. It also has
  `servers[].roles[]`. The platform reads them and never writes them; it never edits
  contracts (scaffolds spec, call 4):
  - **Contract declares roles.** The request names one of them. Only read access
    is requestable: `access` equal to `read` (case-insensitive) or absent.
    The platform shows other roles but does not offer them.
  - **Contract declares none.** The request uses an implicit role, `read`.
  - **Approvers.** `firstLevelApprovers` is shown as information. The platform's
    approver is the producing domain's Data Owner (below). `secondLevelApprovers`
    is not enforced (non-goal, as in the contract access spec).
- **Which tables.** They come from the contract's `schema[]` at the port's pinned
  version. Their location per environment comes from the contract's Databricks
  `servers`, or else the convention. This is the same rule the scaffolds use
  (`backend/use_cases/data_product/scaffold.py`, `_port_tables`).

## Goals

- **One principal per domain.** Each domain gets a Databricks service principal for
  `dev`, created automatically after the domain is created. The model extends to
  `pre` and `pro` as more principals, with no change to the trust mechanism.
- **Repositories deploy as their domain.** A product repository deploys and runs as
  its domain's principal, through GitHub OIDC. There is no secret anywhere, and
  repositories of other domains are refused.
- **Access requests.** A person requests read access to an output port for
  themselves. A Data Owner or Steward of a domain requests it for their domain.
  - The requester accepts the contract's terms of use.
  - The producing domain's Data Owner approves for a limited period, or rejects,
    and can revoke at any time.
  - Expired access is removed on its own.
- **The platform applies decisions in Unity Catalog** and keeps them true. Tables
  created after the approval are covered too.
- **Members read their own domain's data**, in every environment, without asking.
- **No manual lists.** `dmplt-readers`, `reader_user_names` and `dmplt-deploy-dev`
  go away.

## Non-goals

- **Write access** to another domain's tables. Only read is requested.
- **Two-level approval** by tier (`secondLevelApprovers`). One approver, as for
  contracts.
- **One principal per product.** Products of a domain share its principal (see
  Approaches).
- **Isolation between products of the same domain.** They can read and overwrite
  each other's tables, by design.
- **`pre` and `pro` principals.** Only `dev` has a deploy target today. The design
  leaves room for them.
- **Unity Catalog ABAC `GRANT` policies.** They are recorded as a follow-up under
  Approaches.
- **Notifications** (email, Slack) about requests or expiries. Owners and grantees
  see them in the platform.
- **Signing in with Entra ID.** It is a separate spec
  (`2026-12-07-entra-id-sign-in-design.md`), released before Part B. Part B only
  depends on the one function that names a person's Databricks principal (B1).

## Anti-goals

- **The backend never holds Databricks account-admin rights.** It is exposed to the
  internet. Creating principals and federation policies stays in Terraform, run by
  CI.
- **The reconciler never destroys an identity on its own.** A domain whose principal
  owns schemas is never deleted by an automatic run. Removing it is a manual,
  documented operator step.
- **Nobody loses access during the migration.** `dmplt-readers` is removed only after
  its members read through the new model.
- **The platform never touches grants it does not manage.** It changes only grants
  whose principal is a platform user or a domain principal, on tables of the
  platform's products. It reports the others; it never removes them.
- **A bug never revokes everyone.** A reconcile pass that would remove more than its
  limit stops and applies nothing (B5).
- **No SQL warehouse** just to apply grants. Grants go through the Unity Catalog REST
  API, which costs nothing.
- **No new secret.** Every machine-to-machine call is OIDC or managed identity.

## Approaches

### Identity: who deploys and runs a product

| Approach | Trade-off | Verdict |
|---|---|---|
| One principal for the organization (today) | Simple. Any repository reaches every product | Replaced |
| One principal per product | Finest isolation and audit. One principal, policy and grant set per repository, created at repository creation | Too much machinery for the gain; products of a domain are owned by the same team |
| One per domain, Entra Flexible FIC on repository-name prefixes | Preview in Entra (its rules changed in August 2026 and broke new credentials). Needs an Entra app registration per domain and `azure/login`. `dp-risco-*` also matches `dp-risco-ops-*`, and renaming a repository moves it | Rejected (3/10) |
| **One per domain, repository custom property in the OIDC `sub`, Databricks-native federation** | GA GitHub feature (March 2026), exact match, no Entra apps, no secrets, immune to renames. Needs the subject template and an opt-in per repository | **Chosen (8.5/10)**, pending verification task A0 |
| One per domain, one federation policy per repository, `subject_claim = repository_id` | No dependency on the subject format. One policy per repository, created by the reconciler. Databricks caps policies per principal (reportedly 20) | **Fallback** if A0 fails |

### Data: how an approval becomes access

| Approach | Trade-off | Verdict |
|---|---|---|
| **Direct grants through the REST API, kept true by a reconciler** | Works today; precise to the port's tables. Tables that do not exist yet wait for the next pass | **Chosen** |
| One Unity Catalog group per port, approval adds a member | One grant per table, membership-only changes. Groups are account objects: creating them needs account-level rights in the backend (anti-goal) | Rejected |
| ABAC `GRANT` policies on governed tags (`dmplt_port`) | Covers future tables without a pass. Needs tag assignment on every table and a policy per port; GA status and limits unverified | Follow-up |

## Design

### Part A: Domain identities

#### A1. Identity model

- **One principal per domain and environment.** Each domain gets a
  Databricks-managed service principal, `dmplt-<domain slug>-dev`, keyed in Terraform
  by the domain's id. A renamed domain renames the principal and does not replace it.
- **Everything the principal may do comes from one group,**
  `dmplt-domain-principals-dev`. The principal is a member of it. The group, in
  `data_plane`:
  - is assigned to the workspace as a user;
  - has `CAN_USE` on the cluster policy `dmplt-product-jobs`;
  - has `USE_CATALOG` and `CREATE_SCHEMA` on the `dev` catalog.

  The principal owns the schemas its products create, so it can create, read and
  overwrite their tables. It reads another domain's tables only through an approved
  request.
- **Why a group.** Terraform manages catalog grants with `databricks_grants` and
  policy permissions with `databricks_permissions`, both authoritative: one
  resource lists every principal on the object. A second stack granting per domain
  would strip the first, or be stripped. With the group, the new stack only adds
  memberships, which are per member and never conflict.
- **Products run as their domain.** A bundle deployed by the domain principal
  creates jobs that run as it (`run_as` defaults to the deployer). The templates
  need no change for this.

#### A2. Trust: the domain travels in the OIDC token

- **The custom property.** A GitHub organization custom property, `dmplt_domain`:
  - String type, value = the domain's id (UUID). A UUID does not change when the
    domain is renamed.
  - Editable by organization actors only. A repository admin cannot move their
    repository to another domain.
- **The platform sets it** when it creates a product's repository, through the
  GitHub App.
- **It travels in the token.** The organization includes `dmplt_domain` in
  Actions OIDC tokens. The claim is `repo_property_dmplt_domain`.
- **The subject template.** The organization's template is
  `["repository_owner_id", "repo_property_dmplt_domain", "environment"]`.
  - A token from a product repository's `dev` environment then has
    `sub = repository_owner_id:359737315:repo_property_dmplt_domain:<domain id>:environment:dev`.
  - `environment` is there now so that `pre` and `pro` principals need no template
    change.
- **Opt-in per repository.** Organization templates apply only to repositories
  that opt in (Verified Facts, scaffolds spec). The platform opts each new
  repository in through the repository-level OIDC customization endpoint
  (`use_default: false`), right after setting the property.
- **One federation policy per domain principal.**
  - issuer `https://token.actions.githubusercontent.com`;
  - audience `https://github.com/data-mesh-platform-org` (as today);
  - `subject_claim = "sub"`, with the `sub` above as `subject`.
- **Why the token cannot be forged.** `repository_owner_id` is immutable and unique
  to the organization. Another organization can give its repository the same
  property value, but cannot produce our owner id. A repository cannot set its
  own property. Editing `.dmplt/platform.yaml` changes nothing: the policy checks
  the token, not the file.

**Task A0: verify before building anything else.** Since 2026-07-15, new
repositories get GitHub's immutable subject format, which embeds the owner and
repository ids. Sources disagree on whether those ids stay in `sub` when a template
leaves out `repo`.

1. Create a throwaway private repository in the organization.
2. Set the property, the organization claim setting and the template, and opt the
   repository in.
3. Print a token's claims from a workflow in its `dev` environment.

The outcome decides the trust mechanism:

- **`sub` is exactly the template** → A2 as written.
- **`sub` carries the repository segment anyway** → the fallback:
  - Keep one principal per domain, with one federation policy per product
    repository: `subject_claim = "repository_id"`, `subject` = the repository's
    numeric id. A repository id is immutable and unique across GitHub.
  - The custom property and the subject template are dropped. The reconciler (A3)
    reads repositories as well as domains.
  - Verify the maximum number of policies per principal (reportedly 20, so up to
    20 products per domain). Record it as a limit the UI enforces.
- **Either way.** Record the token and the decision in this spec's Verified Facts.

#### A3. Provisioning: Terraform, triggered by the platform

**New stack:** `infra/terraform/domain_identities`, with its own state file and
backend `use_azuread_auth`.

**Inputs.** The domain list comes from the platform: `data "http"` reads
`GET /internal/domains` (id, slug). The request carries a GitHub OIDC token as its
bearer.

**Resources per domain** (module `domain_identity`, generalized from
`modules/deploy_identity` to take a subject):
- the principal;
- its federation policy;
- its membership in `dmplt-domain-principals-dev`.

**Moving the cluster policy.** `data_plane` creates the group and grants it (A1).
The cluster policy moves out of the module into `data_plane` with `moved` blocks,
so nothing is recreated. Its permissions list the group, plus `dmplt-deploy-dev`
until that principal is retired.

**The workflow** is `.github/workflows/domain-identities.yml` in `data-mesh-plt`
(public, so Actions minutes are free).

Triggers:
- `workflow_dispatch`, which the platform calls after a domain is created. The
  GitHub App needs **Actions: write** on `data-mesh-plt`.
- A daily `schedule`, as reconciliation.
- `push` to `main` touching the stack.

It runs in the environment `domain-identities`, whose deployments are restricted
to `main`.

Authentication: no secret.
- **Databricks.** The workflow signs in to Azure as `dmplt-admin`, already a
  Databricks account admin. Its client secret stays where it is, used by the
  manual stacks. A new Entra federated identity credential on that app, in
  `modules/identities`, trusts this workflow's environment.
- **Platform.** The workflow requests a GitHub OIDC token for the platform's
  audience, and sends it to read the domain list and to report back.

Steps:
1. `terraform plan -out`.
2. **Guard:** the job fails if the plan destroys or replaces any principal or
   policy (`terraform show -json` and `jq`). The principals also carry
   `lifecycle { prevent_destroy = true }`.
3. **Review gate:**
   - **Creates only** (a new domain): the apply runs on its own.
   - **Changes an existing principal, policy or grant:** the apply moves to a
     second job in the environment `domain-identities-review`. Its required
     reviewer is the owner. The repository is public, so environment protection
     rules are available on the Free plan.
4. `terraform apply`.
5. **Report back:** `PUT /internal/domains/{id}/identity` with
   `{ "dev": { "client_id": "…" } }` for each domain, from the stack's output.

**Least privilege, if verified (Risks).** A workspace admin who creates a principal
becomes its manager. If a manager may also create that principal's federation
policies:
- the pipeline signs in as a new `dmplt-identity-provisioner`, a workspace admin
  with no account-admin role;
- `dmplt-admin` keeps account admin only for the manual stacks.

Otherwise it uses `dmplt-admin`, as above, and the spec records why.

**What the platform stores.** Columns on `catalog.domains`: `databricks_identity`
(JSONB, null until reported) and `identity_requested_at`. The domains page shows:
- "Identity pending" after creation;
- "Ready" once reported;
- "Failed" if nothing is reported within an hour of a dispatch, with a retry
  action for admins.

**Domain deletion** leaves the principal in place. *(Superseded on 2026-12-22 by
[keeping the platform and Databricks in step](2026-12-22-databricks-drift-design.md):
a recorded deletion removes a principal that owns nothing.)*
- A domain that still has products cannot be deleted:
  `catalog.data_products.domain_id` is `ON DELETE RESTRICT`.
- So a deleted domain's principal owns only schemas of products already deleted.
- The README documents the manual removal: transfer or drop those schemas first,
  then delete the principal.

#### A4. The platform's OIDC relying party

`backend/infra/github_oidc.py`:
- verifies a GitHub Actions token against GitHub's JWKS (cached);
- checks `iss`, `aud` (the platform API URL), `repository_id` (`data-mesh-plt`'s
  numeric id) and `job_workflow_ref`
  (`data-mesh-platform-org/data-mesh-plt/.github/workflows/<file>@refs/heads/main`).

Endpoints under `/internal`, each accepting only its own workflow file:

| Endpoint | Workflow |
|---|---|
| `GET /internal/domains` | `domain-identities.yml` |
| `PUT /internal/domains/{id}/identity` | `domain-identities.yml` |
| `POST /internal/access/reconcile` | `access-reconcile.yml` (B6) |

This is the same component the scaffolds spec's "Next Phase: CI Reads From the
Platform" needs (`GET /ci/products/{id}`), built once here.

#### A5. Product repositories

- **Repository creation** (`POST /data-products/{id}/repository`) gains two GitHub
  calls after the repository exists: set `dmplt_domain`, then opt in to the
  organization's OIDC template. The App needs the **Custom properties**
  organization permission (write), because the property is editable by
  organization actors only, and **Actions: write**. Both are manual App changes,
  documented in `infra/terraform/README.md`.
- **A domain without a ready identity** cannot get repositories. The button is
  disabled with "Waiting for the domain's Databricks identity", and the endpoint
  answers `409`.
- **`.dmplt/platform.yaml`** gains `domain_id` and
  `databricks: { dev: { client_id } }`. The platform writes it, refreshes it on
  product `PUT`, and the reusable workflows read the client id from it.
- **`dmplt-gh-workflows` v2.1** (compatible: `v2` moves to it):
  - The `bundle` and `deploy` jobs take `DATABRICKS_CLIENT_ID` from
    `.dmplt/platform.yaml`, falling back to `vars.DATABRICKS_DEV_CLIENT_ID` until
    the migration ends.
  - They pass their environment, as they do today (`environment: dev`).
  - The scaffolds need no change.
- **Migration of existing v2 repositories.**
  - A platform-admin action, "Move to domain identity", per product: set the
    property, opt in, refresh the platform files.
  - The same action **transfers ownership** of the product's schemas in `dev`
    (and their tables) from `dmplt-deploy-dev` to the domain principal, through
    the REST API. Without it, the next deploy cannot write the tables it created
    before.
  - If `MANAGE` does not allow the transfer (Risks), an operator runs it once as
    `dmplt-admin` with a documented script.
  - `dp-risco-exposicao-credito` stays on v1, untouched (scaffolds spec, call 12).
  - Once no repository uses `dmplt-deploy-dev`:
    - remove it, its policy and its grants from `data_plane`;
    - remove the organization variable `DATABRICKS_DEV_CLIENT_ID` from
      `github_org`;
    - remove the fallback in v2.2.

### Part B: Data access requests

#### B1. Who and what

- **Grantee:**
  - a **person** (a platform user). One function, `databricks_principal(user)`,
    names their Databricks principal:
    - their Entra ID user principal name, recorded at sign-in, once the Entra ID
      sign-in ships;
    - otherwise their email.

    Nothing else in Part B knows how people sign in.
  - a **domain**. Its principal for each environment comes from A3.
- **Securable:** an output port with a contract. The grant covers the port's tables
  at its current pinned version, in every environment where they exist:
  - `USE_SCHEMA` on the schema;
  - `SELECT` on each table.

  `USE_CATALOG` is not granted per request. Terraform gives it on every catalog to
  `account users`, in `modules/unity_catalog`. On its own it reads nothing: it lets
  a principal see the catalog and nothing more. So the platform never grants on a
  catalog. Terraform's authoritative catalog grants would strip anything else
  there, and that would be drift.

  The grant follows the port. When the producer moves the port to a new contract
  version that adds a table, the next reconcile covers it.
- **Role:** an ODCS read role of the contract, or the implicit `read` (see
  Standards).
- **Terms of use.** The request shows the contract's `description.usage` and
  `description.limitations` (ODCS) at the port's pinned version. The requester must
  accept them.
  - The request records the contract version whose terms were accepted. The text
    itself is in that version's immutable history.
  - A contract with neither field shows "The contract states no terms of use"
    and needs no acceptance.
- **Validity.** The approver picks how long the access lasts: 30, 90 (default) or
  180 days, or "no expiry" (Platform Admins only).
  - From 14 days before expiry, the grantee's and the producing domain's pages
    show "Expires in N days", with **Renew**.
  - Renew opens a new request linked to the current one. The current access stays
    until it expires.
  - An expired request becomes `expired`, and the reconciler removes its grants.

#### B2. Rules (pure module `backend/domain/data_access.py`)

**Request:**
- For themselves, any signed-in user.
- For a domain, a Data Owner or Data Steward who is a member of that domain, or a
  Platform Admin.
- Refused with `409` when:
  - the grantee already reads the port: it is their own domain, or an approved or
    pending request exists;
  - the product is `retired`.
  - A `deprecated` product accepts requests with a warning.

**Decide** (approve, reject, revoke):
- a Data Owner who is a member of the **producing** product's domain, or a Platform
  Admin;
- never the requester on their own request, unless they are a Platform Admin.

**Cancel:** the requester, while pending.

**Transitions:**

| From | To | Who |
|---|---|---|
| (new) | `pending` | requester |
| `pending` | `approved` | decider |
| `pending` | `rejected` | decider (reason required) |
| `pending` | `cancelled` | requester |
| `approved` | `revoked` | decider, or the grantee (relinquish) |
| `approved` | `expired` | the reconciler, when `expires_at` passes |

Any other pair answers `409`. `rejected`, `cancelled`, `revoked` and `expired` are
terminal; a new request (or Renew) starts a new row.

**Approve** needs the validity (B1). **Request** needs the terms accepted when the
contract states any.

**Automatic revocation** (`decided_by` = null, reason recorded):
- **A person leaves the platform:** their grants are revoked.
- **A port is removed or loses its contract:** its grants are revoked.
- **A domain is deleted:** its grants as grantee are revoked.

**Own-domain read:** members of a domain (any role) read every output port of
their domain's products. This is derived, not a request.

#### B3. Data model

```sql
CREATE TABLE catalog.access_requests (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id       UUID NOT NULL REFERENCES catalog.data_products(id) ON DELETE CASCADE,
    port_name        TEXT NOT NULL,
    contract_id      UUID NOT NULL,
    role             TEXT NOT NULL DEFAULT 'read',
    grantee_user_id  UUID REFERENCES iam.users(id) ON DELETE CASCADE,
    grantee_domain_id UUID REFERENCES catalog.domains(id) ON DELETE CASCADE,
    status           TEXT NOT NULL CHECK (status IN
                       ('pending','approved','rejected','cancelled','revoked','expired')),
    reason           TEXT NOT NULL DEFAULT '',
    decision_note    TEXT NOT NULL DEFAULT '',
    terms_version    TEXT,          -- contract version whose terms were accepted
    terms_accepted_at TIMESTAMPTZ,
    expires_at       TIMESTAMPTZ,   -- NULL: no expiry (admin only)
    renews_id        UUID REFERENCES catalog.access_requests(id) ON DELETE SET NULL,
    requested_by     UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    decided_by       UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at       TIMESTAMPTZ,
    CHECK ((grantee_user_id IS NULL) <> (grantee_domain_id IS NULL))
);
-- One pending and one approved request per grantee and port (a renewal is
-- pending while the access it renews is still approved).
CREATE UNIQUE INDEX access_requests_live
    ON catalog.access_requests (product_id, port_name, status,
        COALESCE(grantee_user_id, grantee_domain_id))
    WHERE status IN ('pending', 'approved');
```

When a renewal is approved, the request it renews becomes `expired` in the same
transaction. The grantee never holds two approved requests for one port.

- **Per-table state** goes to `catalog.access_grant_state`: per request or
  own-domain pair, environment and table, the last result (`applied`,
  `waiting_for_table`, `no_databricks_principal`, `error`) and its time. The UI
  shows it.
- **Pass summaries** go to `catalog.access_reconcile_runs`, one row per full pass:
  - `started_at`, `finished_at`;
  - `dry_run`, `forced`, `stopped`;
  - counts: added, removed, waiting, errors;
  - `unmanaged`: JSONB, the outside-the-platform grants per product.

  The admin page and the Access panel read the latest row.
- **Migration.** SQL, with `atlas.sum` regenerated, and the rollback in comments, as
  every migration.
- **`ON DELETE CASCADE` on the grantee is only a fallback.** The revocation path
  (B2) runs first, so Unity Catalog loses the grant before the row disappears.

#### B4. API

| Method and path | Who | Purpose |
|---|---|---|
| `GET /data-products/{id}/output-ports/{port}/access-terms` | signed-in users | The contract's roles (requestable or not), `firstLevelApprovers`, and terms (`usage`, `limitations`, version) |
| `POST /data-products/{id}/output-ports/{port}/access-requests` | requester | `{ "grantee": "me" \| {"domain_id": …}, "role": "read", "reason": "…", "accept_terms_version": "1.2.0" \| null, "renews": <id> \| null }` |
| `GET /access-requests?inbox=true` | deciders | Pending requests for ports they decide on |
| `GET /access-requests?mine=true` | everyone | Requests they made or that grant to them or their domains |
| `GET /data-products/{id}/access` | readers of the product | Grants on its ports, with per-table state; producing domain's members see grantees, others see only their own |
| `POST /access-requests/{id}/approve` \| `/reject` \| `/cancel` \| `/revoke` | per B2 | Transition. `approve` takes `{ "valid_days": 30 \| 90 \| 180 \| null }`; `reject` needs `{ "note": "…" }` |
| `POST /internal/access/reconcile` | `access-reconcile.yml` (OIDC) | Full pass; `?dry_run=true` returns the changes without applying them |
| `POST /admin/access/reconcile` | Platform Admin | Same as above from the UI, with `dry_run` and, after a stopped pass, `force` |

- **Product responses** gain, per output port, `access` for the current user:
  `"own_domain" | "approved" | "pending" | "none" | "not_requestable"`.
  `not_requestable` means the port has no contract.
- **Input ports** carry the same for the consuming product's domain.
- **One query per list.** No N+1, tested like the other lists.

#### B5. Applying grants (`backend/infra/unity_catalog_grants.py`)

**Backend identity on Databricks** (Terraform, `data_plane`):
- the Container App's user-assigned managed identity
  (`backend_identity_client_id`) is registered as an Azure-managed service
  principal and assigned to the workspace;
- on each catalog it has `USE_CATALOG`, `USE_SCHEMA` and `MANAGE`. `MANAGE` lets it
  grant and revoke on child objects without owning them.

The backend gets a token with `ManagedIdentityCredential` for the Azure Databricks
resource, so there is no secret.

**API.** `PATCH /api/2.1/unity-catalog/permissions/{securable_type}/{full_name}`
with `changes: [{principal, add | remove}]`. The current state comes from `GET` on
the same path.

**Reconciler** (`backend/use_cases/data_access/reconcile.py`, pure core plus
adapter):
1. **Desired state.** For each output port with a contract, each environment and
   each table location:
   - the grantees of approved requests;
   - the members of the producing domain.

   Grantees resolve to principals: a person by email, a domain by its client id
   for that environment. A domain with no principal in an environment (today
   `pre` and `pro`) is skipped there. Its state is `no_databricks_principal` where
   the table exists; where it does not, `waiting_for_table`, as for anyone else.
2. **Actual state.** For each of those tables, its schema and its catalog: the
   current grants, filtered to principals the platform manages. Those are emails of
   platform users and client ids of domain principals; anything else is left alone.
3. **Apply the difference.** Add what is missing and remove what is extra.
   - A table that does not exist is recorded as `waiting_for_table`.
   - A principal Databricks does not know is recorded as `no_databricks_principal`.
   - Neither stops the pass.
4. **Record per-table state** (B3).

`USE_SCHEMA` is removed only when no remaining grant of that principal needs it.
The reconciler writes only on schemas and tables, which Terraform does not manage.
It reads catalogs only to report access outside the platform.

**Guards:**
- **Removal limit.** A full pass computes every change before applying any. It
  stops, applies nothing, and records a `stopped` summary when it would remove:
  - more than 20% of the managed grants it found;
  - or more than 50 grants.

  Both limits are settings. A Platform Admin reviews the dry run and re-runs with
  `force`. Passes scoped to one port (a revoke) are exempt: their removals are the
  decision itself.
- **Dry run.** Every pass can run as a dry run, returning the additions and
  removals per table without applying them. The admin page shows the last
  summary: when, added, removed, waiting, errors, stopped or not.
- **Access outside the platform.** Grants on a product's tables, schema or catalog
  that the platform did not make are collected during the pass: another
  principal's, or a privilege the platform never grants (a manual `MODIFY`),
  whoever holds it.
  - Examples: a manual `GRANT`, the `dmplt-devops` grants, a group someone added by
    hand.
  - The producing domain sees, in the Access panel, those that reach the data, as
    "Outside the platform": not `USE_CATALOG`, `USE_SCHEMA`, `CREATE_SCHEMA` or
    `BROWSE`, nor the backend's own grants. The summary keeps them all.
  - The platform never removes them.

**When it runs:**
- **On each decision** (approve, revoke, expiry, automatic revocation): for that
  port only, after the transaction commits. A failure leaves the request decided
  and the state `error`, and the next pass retries.
- **Expiry:** each full pass first moves approved requests past their
  `expires_at` to `expired`, then reconciles.
- **On domain membership changes:** for that domain's ports.
- **When a domain's principal is reported for the first time, or changes:** for the
  ports the domain is approved to read. A request can be approved before the
  principal exists.
- **A full pass on schedule:** `.github/workflows/access-reconcile.yml`, daily,
  calls `POST /internal/access/reconcile` with an OIDC token (A4). The Container
  App scales to zero, so the schedule lives in GitHub.

**Cost:** REST calls only. No warehouse, no cluster.

#### B6. Unity Catalog "Request access" (optional, verify first)

If the account supports access-request destinations with a redirect URL, configure
it on each catalog, in Terraform if the provider has it. A user who clicks
"Request access" in Catalog Explorer then lands on the platform's product page.
If it cannot be codified, leave it out: it is a convenience.

#### B7. UI

**Product page, output ports:** each port shows an access chip and an action.

```
exposicao-credito   v1.2.0  ● Approved · read          [Relinquish]
alerta-limite       v1.0.0  ○ No access                [Request access]
limites-diarios     —       No contract: cannot be requested
```

Members of the producing domain see "Your domain" and no button. A badge beside the
port's name says where its data is: the servers its contract declares at the pinned
version, or Databricks when it declares none, where the convention places the tables.
The platform grants in Databricks only. A port whose contract declares only other
servers (Postgres, Azure) says "Access is not managed here", and the API refuses a
request to it.

**Request access modal:**

```
┌ Request access ─────────────────────────────────────┐
│ exposicao-credito · Exposicao Credito (risco)        │
│ For    (●) Me   ( ) My domain [Cobranca ▾]           │
│ Role   [read ▾]   (from the contract's ODCS roles)   │
│ Read access in Databricks to                         │
│   risco_exposicao.exposicao          dev, pre, pro   │
│ Approver: owner of Risco · contract lists "CRO"      │
│ Terms of use (contract v1.2.0)                       │
│   Usage: credit risk reporting only.                 │
│   Limitations: no export outside the bank.          │
│   [✓] I accept these terms                           │
│ Reason [________________________________]            │
│                              [Cancel] [Request]      │
└──────────────────────────────────────────────────────┘
```

The approver's Approve opens a small choice: valid for 30, 90 or 180 days, plus "No
expiry" for Platform Admins.

**Access requests page** (new menu entry, with a count badge for deciders):
- an *Inbox* tab, pending requests to decide, each with Approve and Reject
  (Reject asks for a note);
- a *Mine* tab, own requests with status and per-table state.

**Product page, "Access in Databricks" panel** (producing domain only): who reads each
port, since when, approved by whom, until when, with Revoke and the per-table state.
Each port is one row, closed unless it is the only one, with how many read it and what
needs attention (`2 expiring soon · 1 without account`). It opens to its readers:
those who need attention first, then domains, then people. Past 8 readers the list
scrolls and gets a search. Each reader is one short row (`Reads in dev · waiting for
2 tables`, `Expires in 9 days`) that opens to the rest:
- `waiting for table pre.risco_exposicao.exposicao`;
- `no Databricks account for ana@…`.

A last section, closed at first, lists "Outside the platform", the unmanaged grants
that reach the data (B5), by principal, read-only.

**Admin page, "Access reconciliation":** the last pass's summary, a Dry run button,
and Force when the last pass stopped.

**Input ports:** an input port on another domain's contract shows its domain's
access, with "Request access for <domain>". An input without a contract comes from
outside the platform: an "External" badge says so, with a link to its source.

**Domains page:** the identity state (A3).

English, like the rest of the UI. Each new component ships with tests.

#### B8. Retiring `dmplt-readers`

1. Release Part B. Own-domain read and approved requests now apply.
2. Every current member of `dmplt-readers` either belongs to a domain or gets
   approved requests. Check their grants show `applied`.
3. Remove `dmplt-readers`, its grant and `reader_user_names` from Terraform. Delete
   the value from the local `terraform.tfvars`.

## Failure Modes

| Failure | Handling |
|---|---|
| The identity pipeline fails or is never triggered | Domain stays "Identity pending"; after an hour "Failed" with Retry (admin). Repository creation answers `409` meanwhile |
| The plan would destroy a principal | The guard fails the job; nothing applied; the run log names the resource |
| A product repository's token is refused (property missing, not opted in) | Visible in its Actions run; "Move to domain identity" repairs it; the README troubleshooting names the claim to check |
| Grant fails: the person has no Databricks account | State `no_databricks_principal`; the request stays approved; the UI says what is missing |
| Grant fails: the table does not exist yet | State `waiting_for_table`; the daily pass applies it once it exists |
| Databricks API error | State `error`; retried by the next pass; logged with the securable and principal |
| `/internal` called with a wrong token | `401`; logged without the token |

## Rollout

1. **Task A0** (verification) and the decision it implies, recorded here.
2. **Terraform.**
   - `data_plane`: the group `dmplt-domain-principals-dev` with its grants, the
     cluster policy moved out of the module (`moved` blocks), and `USE_CATALOG` for
     `account users` on every catalog. The plan adds and moves; it removes nothing.
   - The backend's principal and `MANAGE` grants are added.
   - The Entra credential is added for the identity workflow.
3. **`github_org`:** the custom property, the claim setting and the subject
   template. Use the provider's resources where they exist, else `terraform_data`
   with `gh api`, still in the stack.
4. **The GitHub App:** add the organization permission **Custom properties:
   write** and **Actions: write** (manual), then accept them on the installation.
5. **Platform release (Part A):**
   - the domain identity columns;
   - `/internal` endpoints;
   - the dispatch on domain creation;
   - the domains page states;
   - the repository creation changes;
   - "Move to domain identity".
6. **Run `domain-identities.yml`.** Every existing domain gets its principal.
7. **`dmplt-gh-workflows` v2.1.** Move existing v2 product repositories to their
   domain identity.
8. **Entra ID sign-in** (separate spec) released: people's Databricks principals
   come from their sign-in.
9. **Platform release (Part B):**
   - access requests, the reconciler and the UI;
   - `access-reconcile.yml`.
10. **Retire `dmplt-readers`** (B8), then `dmplt-deploy-dev` (A5).

## Validation

- **Backend unit tests:**
  - `data_access` rules: table-driven over role × membership × status, and
    mutation-tested like the other domain modules;
  - the reconciler's pure core:
    - desired against actual sets, and only managed principals touched;
    - the removal limit (stop, `force`), and the dry run applying nothing;
    - unmanaged grants reported, never removed;
    - expiry moving requests to `expired` before the diff;
  - the OIDC verifier: issuer, audience, repository, workflow ref, expiry, and
    signature with a test key;
  - router status codes;
  - N+1 detection on the lists.
- **Migration test** on Docker Postgres.
- **Frontend:** `npm test`, `npm run lint`, `npm run build`. Component tests for the
  chip, the modal, the inbox, the access panel and the identity states.
- **Terraform:**
  - `plan` of `data_plane`: the group, its grants, `account users` `USE_CATALOG` and the
    moved cluster policy; no removal, no replacement;
  - `domain_identities` plan from a fake domain list: creates only;
  - the destroy guard, tested with a plan that removes a domain.
- **Live, end to end:**
  1. Create a domain and see its identity become Ready.
  2. Create a product repository in it. CI deploys to `dev` as the domain principal
     (check the job's owner).
  3. A repository of another domain is refused by the same policy.
  4. A consumer requests a port and the owner approves. The consumer runs `SELECT`
     in Databricks SQL.
  5. The owner revokes, and the `SELECT` fails.
  6. A domain request lets the consuming product's job read the port.

## Calls Made by the Designer

1. The domain's id (UUID), not its name, is the property value: renames change
   nothing.
2. `environment` is in the subject template from the start, so `pre` and `pro`
   principals need no template change.
3. The platform, not a GitHub variable, stores each domain's client id. The
   pipeline reports it back over OIDC. The reusable workflows read it from
   `.dmplt/platform.yaml`, which is safe because the policy checks the token, not
   the file.
4. Domain principals get their rights through the group `dmplt-domain-principals-dev`,
   and everyone gets `USE_CATALOG` through `account users`. So no stack and no
   backend call writes to an object another manages authoritatively, and nothing
   drifts.
5. Grants go to individual principals through the REST API, kept true by a
   reconciler, not through per-port groups (which would need account rights in the
   backend).
6. Domain members read their own domain's ports without requests.
7. One approver: the producing domain's Data Owner members, or a Platform Admin. A
   requester never approves their own request, unless they are a Platform Admin.
8. Approval covers every environment where the port's tables exist.
9. `deprecated` products accept requests with a warning; `retired` ones refuse.
10. The daily full pass runs from GitHub Actions, because the Container App scales
    to zero.
11. `dmplt-gh-workflows` ships as v2.1 with a fallback, not v3: the callers need no
    change.
12. Validity: 30, 90 (default) or 180 days. "No expiry" is for Platform Admins.
    Renewal is a new request linked to the old one, and reminders are in-platform
    from 14 days before.
13. Removal limit of a full pass: 20% of the managed grants found, or 50, whichever
    is lower. Both are settings.
14. Terms of use are ODCS `description.usage` and `description.limitations`. The
    request records the accepted contract version, not a copy of the text.
15. Identity changes that touch existing principals wait for the owner's approval
    in the `domain-identities-review` environment. New domains go through on their
    own.

## Verified Facts (2026-12-07)

**Decision: the custom-property mechanism (A2) stands.** A token whose subject
template leaves out `repo` carries no repository segment, even with immutable
subjects. Its `sub` is exactly the template.

Verified on a throwaway private repository, `dp-oidc-probe` (id `1487747686`,
created 2026-12-08 UTC, so on immutable subjects), from its `dev` environment:

| Template | `sub` |
|---|---|
| default (`use_default: true`) | `repo:data-mesh-platform-org@359737315/dp-oidc-probe@1487747686:environment:dev` |
| `["repository_owner_id", "environment"]` (`use_default: false`) | `repository_owner_id:359737315:environment:dev` |

The template was set at repository level for this check. The token also carried
`repository_id = "1487747686"` and `repository_owner_id = "359737315"`.

**Not yet verified live.** The custom property definition and its claim setting
need a token with `admin:org`, which this run did not have:
- the property in the token as `repo_property_dmplt_domain`;
- the organization template plus the repository opt-in, instead of a
  repository-level template.

Rollout checks both on `dp-oidc-probe` after the `github_org` apply (Task 3), before
the first domain identity.

**Providers** (`integrations/github` 6.13.0, `databricks/databricks` 1.146.0):

| Setting | Resource |
|---|---|
| Custom property definition | `github_organization_custom_properties` (`property_name`, `value_type`, `required`, `values_editable_by`) |
| Property in OIDC claims | none. REST: `POST /orgs/{org}/actions/oidc/customization/properties/repo` with `{"custom_property_name": "<name>"}` (`201`, `422` if present); `GET` lists, `DELETE …/repo/{name}` removes. Needs org Administration (write), so `admin:org` |
| Organization subject template | `github_actions_organization_oidc_subject_claim_customization_template` |
| Repository opt-in | `github_actions_repository_oidc_subject_claim_customization_template` (`use_default`); the platform calls the REST endpoint |
| Property value on a repository | `github_repository_custom_property` (not used: the platform sets it) |
| Access-request destinations (B6) | `databricks_rfa_access_request_destinations`, with `url_configuration.redirect_url`; REST `PATCH /api/3.0/rfa/destinations` |

**Workspace membership through a group is not enough for the token exchange.**
A principal that was a member of a group assigned to the workspace as `USER` was
refused, five minutes after the assignment:
`invalid_client: user '<application id>' is not a member of workspace 7405617882405029`.
Once the principal itself was assigned to the workspace, the same token was
exchanged and `current-user me` answered with its application id. So the
`domain_identities` stack assigns each principal to the workspace directly
(`databricks_mws_permission_assignment`, one per principal, never authoritative).
Its other rights still come from the group.

**`data-mesh-plt` uses immutable subjects** (`use_default: true`,
`use_immutable_subject: true`, prefix
`repo:data-mesh-platform-org@359737315/data-mesh-plt@1087487046`). Its Entra
federated credentials name the repository as `platform`'s `github_repo` variable
already does.

**Not verified in this run** (the owner's credentials are needed):
- **`MANAGE` (A5, B5).** Granting on a securable it does not own, and transferring
  a schema's ownership. Checked at rollout. If it fails, the move to the domain
  identity transfers ownership with a documented operator script run as
  `dmplt-admin`, as A5 says.
- **Least privilege (A3).** No workspace-admin-only identity exists to try it. The
  identity workflow signs in as `dmplt-admin` (the A3 default), through a new
  federated credential.

Cleanup: the probe principal, group, assignments and policy were deleted; the
probe repository's template is back to `use_default: true`. The repository itself
stays until the property checks above, and is then deleted (it needs a token with
`delete_repo`).

## Risks to Verify First

- **The `sub` format with the template (A0).** Its outcome picks the trust
  mechanism.
- **Custom properties in OIDC tokens.** The exact endpoint and claim name
  (`repo_property_<name>`), and whether the GitHub Terraform provider has a resource
  for the claim setting and for custom property definitions.
- **App permissions.** That the App can set property values (**Custom properties**)
  and the repository OIDC template (**Actions**).
- **App installation.** That the App's installation includes `data-mesh-plt`, so it
  can dispatch `domain-identities.yml`.
- **Ownership transfer.** That `MANAGE` lets the backend transfer ownership of a
  schema and its tables, for the migration in A5.
- **Federation policy limits.** The maximum policies per principal, for the
  fallback.
- **Least privilege for the pipeline.** Whether a workspace admin can create
  account principals through the workspace SCIM API, and, as their manager, their
  federation policies, without the account-admin role (A3).
- **`MANAGE`.** That `MANAGE` on a catalog lets the backend grant and revoke on
  tables it does not own, through the REST API.
- **Principals.** That an Entra user not yet in the Databricks account can be
  granted (automatic identity management), or else that `no_databricks_principal`
  is the honest answer.
- **Unity Catalog access-request destinations** with a redirect URL, and their
  Terraform support (B6).

## Repository Rules

- `data-mesh-plt`:
  - branch from `develop`; PRs target `develop`; releases squash-merge into `main`;
  - `git commit` needs `.venv\Scripts` on `PATH`;
  - lint with `ruff check backend`;
  - migrations are SQL, with `atlas.sum` regenerated through the `arigaio/atlas`
    image.
- `dmplt-gh-workflows`: a branch and a PR, then a `v2.1.0` tag and `v2` moved to it.
- Every Azure, Databricks and GitHub setting is in Terraform. The App's
  permissions are the only manual step.
- Commit messages and PR text carry no Claude or Claude Code attribution.

## Left to the Builder

- Module boundaries:
  - pure rules in `backend/domain/data_access.py`;
  - the reconciler's core in `backend/use_cases/data_access/`;
  - adapters in `backend/infra/`.
- **Extract the table and location logic** from
  `backend/use_cases/data_product/scaffold.py` into a shared pure module used by
  both the scaffold plan and the reconciler, so the two never disagree.
- The exact wording of messages, chips and READMEs.
- The JWKS cache lifetime, and the reconciler's batch sizes and timeouts.
