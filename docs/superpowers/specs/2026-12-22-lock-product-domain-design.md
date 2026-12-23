# A Product's Domain Is Fixed Once It Has a Repository

**Status:** Approved by the owner on 2026-12-22 and implemented; released in v0.7.1 (#90).

## Why

Changing a product's domain in the platform left its GitHub repository in the old one.
The effect goes past the name:

- `.dmplt/platform.yaml` took the new domain's principal, while the repository's
  `dmplt_domain` property, which the federation policy checks, kept the old domain. The
  next deploy would be refused.
- The schemas, tables, volumes and jobs already in Databricks stay owned by the old
  domain's principal.
- The repository's name carries the domain, and the product's schema is named after it.

## Goals

- A product with a repository keeps its domain, whoever asks, platform admins included.
- The form says why, and what to do instead.

## Non-Goals

- Moving a repository, its tables or its jobs between domains.
- Renaming repositories.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| Refuse the change once a repository exists | Nothing changes on GitHub or Databricks. A domain cannot be emptied by moving such products | **Chosen** |
| Create a new product in the other domain and deprecate the old one | Works today with no code. Needs a new contract, the data loaded again, and new access requests | The way out for those who need to move |
| Move everything: property, ownership of schemas and jobs, contracts | Names stay, but only a workspace admin may change a job's owner, and the backend is not one | Not now. The rule does not prevent it later |

## Design

- **Rule**, in the aggregate (`DataProduct.revised`): with a `repo_url`, a different
  `domain_id` breaks a product rule. The API answers `422` with the message, before
  anything is stored, reconciled or committed.
- **A product without a repository** changes domain as before, with a role in both
  domains.
- **Form:** the Domain field is disabled. A short hint, "Locked by its repository",
  shares the label's line, so the form is no taller; the full message shows on hover.
- **Contracts** are not affected: they keep their own rule for changing domain.

## Known Limit

The rule reads the product as stored. A domain change saved in the seconds while
another person's Create repository is still running is not refused.
