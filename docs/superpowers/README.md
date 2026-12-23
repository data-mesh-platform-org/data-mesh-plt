# Designs and Implementation Plans

Each feature has a design spec in [`specs/`](specs/) and one or more implementation
plans in [`plans/`](plans/). Plans use checkboxes for their steps, but the
checkboxes were not ticked during execution: the **Status** line at the top of each
spec and plan, and the table below, say what shipped.

Last checked on 2026-12-15 against `develop` at `bf85ee2`. The latest release is
`v0.5.0` (`main`); PRs #67, #69 and #71 are merged into `develop` and not released yet.

## Status

| Date | Spec | Plans | Status | PRs | Release |
|---|---|---|---|---|---|
| 2026-04-05 | [Azure CD](specs/2026-04-05-azure-cd-design.md) | [plan](plans/2026-04-05-azure-cd.md) | Implemented | #4 | v0.1.0 |
| 2026-04-20 | [Login via Swagger](specs/2026-04-20-login-swagger-design.md) | [plan](plans/2026-04-20-login-swagger.md) | Implemented | #11 | v0.2.0 |
| 2026-04-22 | [Login front page](specs/2026-04-22-login-frontpage-design.md) | [plan](plans/2026-04-22-login-frontpage.md) | Implemented | #12 | v0.2.0 |
| 2026-04-23 | [Responsive design](specs/2026-04-23-responsive-design.md) | [plan](plans/2026-04-23-responsive.md) | Implemented | #13 | v0.2.1 |
| 2026-04-26 | [Data contract structured form](specs/2026-04-26-data-contract-structured-form-design.md) | [plan](plans/2026-04-26-data-contract-structured-form.md) | Implemented | #14 | v0.2.2 |
| 2026-04-28 | [RBAC](specs/2026-04-28-rbac-design.md) | [plan](plans/2026-04-28-rbac.md) | Implemented | #15 | v0.2.3 |
| 2026-04-30 | [GitHub code quality validation](specs/2026-04-30-github-code-quality-validation-design.md) | [plan](plans/2026-04-30-github-code-quality-validation.md) | Implemented | #16, #17 | v0.2.3 |
| 2026-05-03 | [Admin domain access](specs/2026-05-03-admin-domain-access-design.md) | [plan](plans/2026-05-03-admin-domain-access.md) | Implemented | #18 | v0.2.3 |
| 2026-05-03 | [Domains](specs/2026-05-03-domains-feature-design.md) | [plan](plans/2026-05-03-domains-feature.md) | Implemented | #18 | v0.2.3 |
| 2026-06-10 | [Per-product GitHub repository](specs/2026-06-10-per-product-github-repo-design.md) | [plan](plans/2026-06-10-per-product-github-repo.md) | Implemented; automatic creation later replaced by scaffolds | #21, #28 | v0.2.7, v0.3.0 |
| 2026-06-13 | [GitHub button on data products](specs/2026-06-13-github-button-data-products-design.md) | [plan](plans/2026-06-13-github-button-data-products.md) | Implemented | #21 | v0.2.7 |
| 2026-06-22 | [Terraform, Azure and Databricks](specs/2026-06-22-terraform-azure-databricks-design.md) | [plan](plans/2026-06-22-terraform-azure-databricks.md) | Implemented | #22 | v0.2.7 |
| 2026-06-24 | [`provision-infra` skill](specs/2026-06-24-provision-infra-skill-design.md) | none (small spec) | Implemented | #22, #36 | v0.2.7 |
| 2026-08-09 | [MCP catalog server](specs/2026-08-09-mcp-catalog-server-design.md) | none yet | **Draft**, revised 2026-12-15; waiting for the owner's decisions, then plans | #27 | — |
| 2026-11-01 | [ODCS adoption](specs/2026-11-01-odcs-adoption-design.md) | [1](plans/2026-11-01-odcs-1-serialization.md), [2](plans/2026-11-01-odcs-2-central-repo-migration.md), [3](plans/2026-11-01-odcs-3-contract-metadata.md), [4](plans/2026-11-01-odcs-4-quality-and-sla.md), [5](plans/2026-11-01-odcs-5-versioning.md) | Implemented, **except plan 2 Task 7** | #30, #31, #33, #34, #35 | v0.3.0 |
| 2026-11-22 | [GitHub App authentication](specs/2026-11-22-github-app-auth-design.md) | none | Implemented, **except rollout step 8** | #46, #48 | v0.4.0, v0.4.1 |
| 2026-11-24 | [ODPS adoption](specs/2026-11-24-odps-adoption-design.md) | [1](plans/2026-11-24-odps-1-ports-status-domain.md), [2](plans/2026-11-24-odps-2-product-metadata.md), [3](plans/2026-11-24-odps-3-export.md) | Implemented | #57, #59, #61 | v0.4.4, v0.5.0 |
| 2026-11-26 | [Contract access layers](specs/2026-11-26-contract-access-layers-design.md) | [plan](plans/2026-11-26-contract-access-layers.md) | Implemented | #67 | not released |
| 2026-12-05 | [Product scaffolds](specs/2026-12-05-product-scaffolds-design.md) | [1](plans/2026-12-06-scaffolds-1-templates-and-workflows.md), [2](plans/2026-12-06-scaffolds-2-databricks-oidc.md), [3](plans/2026-12-06-scaffolds-3-platform.md) | Implemented (plan 1 in other repositories) | #69 | not released |
| 2026-12-07 | [Domain identities and data access](specs/2026-12-07-domain-identities-and-data-access-design.md) | [1](plans/2026-12-07-data-access-1-domain-identities.md), [2](plans/2026-12-07-data-access-2-access-requests.md) | Part A implemented; **Part B in review** | #71; #72 open | not released |
| 2026-12-07 | [Entra ID sign-in](specs/2026-12-07-entra-id-sign-in-design.md) | none yet | **Draft** for the owner's review | — | — |
| 2026-12-22 | none (the plan carries the design) | [plan](plans/2026-12-22-domain-membership.md) | Domain membership: **in review** | #78 open | — |
| 2026-12-22 | [Domain roles and join requests](specs/2026-12-22-domain-roles-and-join-requests-design.md) | [roles](plans/2026-12-22-domain-roles.md); the others follow | Approved; Part A implemented; **Part B in review**; Parts C, D and E have no plan yet | #83; #87 open | v0.6.2 (Part A) |
| 2026-12-22 | [Keeping the platform and Databricks in step](specs/2026-12-22-databricks-drift-design.md) | [1](plans/2026-12-22-removed-domains.md) | Delivery 1 implemented; deliveries 2 and 3 have no plan yet | #85 | v0.6.3 |
| 2026-12-22 | [A product's domain is fixed once it has a repository](specs/2026-12-22-lock-product-domain-design.md) | none (small spec) | Implemented | #90 | v0.7.1 |
| 2026-12-23 | [Bronze, silver and gold schemas per domain](specs/2026-12-23-domain-layer-schemas-design.md) | [1](plans/2026-12-23-domain-layer-schemas-1.md), [2](plans/2026-12-23-domain-layer-schemas-2.md) | Approved; delivery 1 implemented; **delivery 2 in review**; deliveries 3 and 4 have no plan yet | #92; #94 open | v0.8.0 (delivery 1) |

## Open Work

In this repository:

1. **ODCS plan 2, Task 7:** remove the legacy DCS reader
   (`backend/use_cases/data_contract/legacy_dcs.py`), the migration script and its
   tests, and the GitHub client helpers only the script used. Its first step checks
   that the contracts repository holds no legacy file.
2. **GitHub App rollout step 8:** stop passing the personal access token
   (`GH_CONTRACT_TOKEN` → `github-token` → `GITHUB_TOKEN`) in `cd.yml`, delete the
   secrets and revoke the token.
3. **Data access plan 2** (access requests): PR #72 is open against `develop`. The
   access design releases Entra ID sign-in (rollout step 8) before Part B (step 9).
4. **Entra ID sign-in:** the design waits for the owner's review; no plan yet.
5. **MCP catalog server:** the design was revised on 2026-12-15 for today's API. It
   lists four decisions for the owner, then three plans.
6. **Product scaffolds, "Next Phase: CI Reads From the Platform":** recorded in the
   spec, with no plan yet.
7. **[Auth security roadmap](../security/auth-security-roadmap.md):** token storage
   and login rate limiting, both open; the Entra ID design would supersede them.

Outside this repository, not verifiable from here: ODCS plan 2 Tasks 5–6 (contracts
repository), scaffolds plan 1 (`dmplt-tech-scaffolds`, `dmplt-gh-workflows`), data
access plan 1 Task 11 (`dmplt-gh-workflows` v2.1) and the live rollout steps of each
design.

## Keeping This Current

When a plan's PR merges, update the **Status** line of the plan and of its spec, and
the row above. When a release ships it, fill in the release.
