# Keeping the Platform and Databricks in Step Design

**Date:** 2026-12-22
**Status:** Draft for the owner's review. The owner chose approach A on 2026-12-22; the rest waits for approval.

## Why

On 2026-12-22 the owner deleted a domain in the platform. The next run of
`domain-identities.yml` failed: Terraform planned to destroy the domain's service
principal and `prevent_destroy` refused. Until someone cleans up by hand, every run
fails, so no new domain gets an identity either.

The owner's concern is wider than that failure: things created in Databricks that
never reach the platform, and changes in the platform that never reach Databricks.
They want this automated.

What happens today:

| | Platform to Databricks | Databricks to platform |
|---|---|---|
| **Domain** | Created automatically. **Deletion blocks the workflow.** | A principal added by hand is not seen |
| **Access** | Applied at once and reconciled daily | Grants made outside are shown, on product tables only |
| **Product** | Deletion revokes access and archives the repository. **The schema, tables and job stay.** | **A schema, table or job made by hand is not seen** |
| **Catalogs and grants** | Terraform, applied by hand | The weekly drift check covers the `platform` stack, **not `data_plane`** |

One door is open: every workspace user may create tables, volumes, functions and
models in `dmplt_adb.default`, the schema Databricks creates with the workspace. On
`dev`, `pre` and `pro` people hold only `USE_CATALOG`.

## Goals

- Deleting a domain or a product in the platform reaches Databricks with no manual
  step when no data is at stake, and with one approval when there is.
- Whatever exists in Databricks without an owner in the platform is listed within a
  day, with what to do about it.
- One stuck item never blocks the others: a new domain gets its identity whatever
  else is pending.

## Non-Goals

- **Creating products or contracts automatically** from what is found in Databricks.
- **Comparing columns** with the contract. Product pipelines check that when they write.
- **Clusters, SQL warehouses, pipelines, dashboards, notebooks and experiments.**
- **Volumes, functions and models in a product's own schema.** In a schema without an
  owner they are counted, so nobody removes it believing it is empty.
- **Undoing a deletion** from the platform.

## Must Never Happen

- **Data removed without a person's approval.** Automatic removal covers only what
  holds no data.
- **An empty or wrong list from the platform taking anything away.** Absence from a
  list is never a reason to remove. Only a recorded deletion is.
- **The backend gaining account-admin or workspace-admin rights.**
- **Personal data in the Actions log.** The repository is public, so its logs are too.

## Approaches

- **A. The platform decides; Databricks is checked against it every day.** Safe
  differences are corrected; the ones with data wait for a decision. Costs an
  inventory, a page and some state. **Chosen by the owner.**
- **B. Two-way synchronization.** A schema found in Databricks becomes a product. It
  would arrive without a contract, an owner or a domain. With two sources of truth, a
  table dropped by mistake could delete a product.
- **C. Only block manual creation.** Cheapest, but it misses leftovers of deletions,
  failures halfway and whatever an admin does. Its useful part is delivery 2.

## Design

Three deliveries, each released on its own, in this order.

### Delivery 1: Deleting a Domain Reaches Databricks

**The cause.** The stack sees only that a domain is missing from the list. It cannot
tell "deleted on purpose" from "the platform answered wrong", so it refuses both. The
platform must say which one it is.

**Record the deletion.** New table `catalog.removed_domains`:

| Column | |
|---|---|
| `id` | the domain's id, primary key |
| `name`, `slug` | as they were |
| `removed_by`, `removed_at` | `removed_by` references `iam.users`, `ON DELETE SET NULL` |
| `holds` | JSONB list: what the principal still owns, empty by default |
| `cleared_at` | when the principal was removed; NULL until then |

The domain's delete and this insert are one SQL statement, so neither happens alone.
After it, `DELETE /domains/{id}` dispatches `domain-identities.yml`, as creation does. A
failed dispatch is only logged: the daily run picks the deletion up.

**Tell the workflow.** `GET /internal/domains` also returns the domains removed and not
yet cleared, with `removed: true`.

**What each run does:**

1. **Check.** For each removed domain, a new script (`removable.py`) lists what its
   principal owns: schemas in every catalog, and jobs it created or runs. The
   principal's client id comes from the stack's own state (`terraform output`), not
   from the platform. A domain that owns nothing is **removable**. If the check itself
   fails, the run fails before planning.
2. **Plan.** The stack keeps every domain listed except the removable ones, passed as
   the variable `removable_domains`. A removed domain that still owns something stays
   unchanged and blocks nobody.
3. **Guard.** `plan_guard.py` receives the same list. It allows a delete only for the
   stack's four resources of a removable domain. Any other delete, and every replace,
   is still blocked. Creates and allowed deletes are `auto`; an update still waits for
   the reviewer.
4. **Report.** Live domains report their client id, as today. Each removed domain
   reports `cleared` or what it still holds, to a new
   `PUT /internal/domains/{id}/removal`. Until delivery 3 shows the holds on a page,
   the run's log names those schemas and jobs, and an admin transfers or drops them in
   Databricks.

| The domain is | The run |
|---|---|
| in the list | keeps its principal |
| removed, owns nothing | removes its principal |
| removed, owns something | keeps the principal, records what it owns |
| **missing from the list, no record** | **is blocked, as today** |

**`prevent_destroy` goes.** Terraform accepts only a literal there, so it cannot make
an exception for a removable domain. The guard becomes the only barrier. That is
acceptable because the stack cannot be planned from a laptop: the platform gives the
domain list only to this workflow on `main`.

**Release order does not matter.** The stack reads `removed` with a default of false,
and an older stack simply keeps a removed domain's principal.

**The domain deleted on 2026-12-22 is not covered.** Its row is gone and nothing
recorded the deletion. It needs the manual steps of the README (section 6) once.

### Delivery 2: Close the Door

Terraform only, no application code.

- **`dmplt_adb.default`:** `data_plane` takes over its grants and leaves workspace users
  with `USE_SCHEMA`. It is empty today, so nobody loses anything.
- **`data_plane` joins the weekly drift check** in `infra.yml`. The job plans with
  `-detailed-exitcode` and fails when Databricks no longer matches the code. It prints
  only the addresses of what changed, never the plan: the plan contains the emails in
  `reader_user_names`, which the job reads from a secret. Both go away when
  `dmplt-readers` is retired. Applying `data_plane` stays manual.

### Delivery 3: Inventory and the Drift Page

**Who looks.** A new workflow, `databricks-drift.yml`, daily at 05:00 in Brasília and on
demand. It signs in as `dmplt-admin` through the environment `domain-identities`, so it
needs no new credential. That identity owns the catalogs and administers the workspace,
so it sees every schema and job. The backend cannot see all of them, and giving it that
right would break a limit above.

**One run:**

```
collect from Databricks ─► PUT /internal/databricks/inventory
                              platform compares and stores the differences
                          ◄── answers what may be removed now
remove those ────────────► report each result
```

The comparison is a pure module, tested without I/O. The workflow only lists and
removes.

**What has an owner:**

| Kind | It has an owner when |
|---|---|
| Schema | it is a live product's own schema (`own_schema`), or a contract's Databricks server names it. `default` and `information_schema` always have one |
| Schema, personal copy | its name is a product's own schema plus the user name of the person who owns it (the `sandbox` target of the templates) |
| Table or view | its schema has no owner (then only the schema is listed), or a product's output port or a contract names it |
| Job | its bundle (`deployment.metadata_file_path`) is a live product's repository |
| Principal | it is a live or not yet cleared domain's, among the members of `dmplt-domain-principals-dev` |
| Catalog | it is `dev`, `pre`, `pro`, the workspace's own, or a system one |

A draft contract counts as an owner here. It still gives no access to anyone.

**Leftovers of a deleted product.** `catalog.removed_products` records the deletion the
same way: id, name, domain name, repository, own schema, who and when. It lets the page
say who left an object behind, and it allows the automatic part below.

**What happens to each difference:**

| Difference | Treatment |
|---|---|
| Job of a deleted product | removed automatically; its definition stays in the archived repository |
| Empty schema of a deleted product | removed automatically, **without** `force`, so Databricks itself refuses if it is not empty |
| Schema of a deleted product with anything in it | waits for a decision |
| Schema, table or job nobody recorded | waits for a decision |
| Principal or catalog nobody recorded | listed only: it is infrastructure, fixed in Terraform |

**The page**, for Platform Admins, at `/admin/drift`, with the number of open items in
the sidebar:

```
Drift                                       Last check 05:02 · [Check now]

Waiting for a decision (3)
 Schema  dev.riscos_teste       4 tables · left by product "Teste",
                                deleted on 2026-12-20
                                             [Adopt] [Remove] [Ignore]
 Table   dev.riscos_scr.tmp_x   not in any contract · first seen 2026-12-21
                                             [Adopt] [Remove] [Ignore]
 Job     carga-manual           no repository · created by a person
                                                     [Remove] [Ignore]

Done automatically (1)      Ignored (2)
```

- **Adopt** (schemas and tables) opens the new contract form filled in with the
  catalog, schema, tables and columns found. The item closes by itself at the next
  check, once a contract names it. There is no separate "adopted" state.
- **Remove** asks for the object's name to be typed. It says how many tables go, and
  that managed tables can be recovered for 7 days (`UNDROP`). The platform then
  dispatches the workflow.
- **Ignore** asks for a note and can be undone.

**A removal is decided twice.** The run that removes first sends a new inventory. The
platform returns an approved removal only if the object is still there and still has no
owner. A schema adopted after the approval is therefore not removed.

**Incomplete runs.** When listing a catalog fails, the inventory says so. The platform
then closes and removes nothing in that catalog, and the run fails.

**Being told.** The run fails when it finds items that were not there before, so GitHub
emails the owner, as the weekly infrastructure check does. Known items do not fail it
again. The log shows counts only: names of things made by hand can say anything.

**State.** One table, `catalog.databricks_drift`, unique by kind and full name: detail
(JSONB), the deleted product if known, first and last seen, status (`open`, `ignored`,
`approved`, `removed`, `resolved`), who decided, when, the note, and the last error. An
object that comes back after `removed` or `resolved` opens again. Holds from delivery 1
appear on this page too, next to the domain that waits for them.

## What Can Go Wrong

| Failure | What happens |
|---|---|
| The platform answers an empty domain list | The guard blocks the plan; nothing is removed |
| The principal was removed but the report was lost | The next run finds nothing to remove and reports again |
| A deleted domain's principal owns a schema | It is kept and listed; new domains are not affected |
| A removal fails in Databricks | The item stays approved, shows the error, and is tried at the next run |
| Someone fills an empty schema just before its removal | Databricks refuses, and the item waits for a decision |

## Cost

No new Azure resource and no SQL warehouse: REST calls from a daily GitHub Actions job,
plus three small tables in the existing database.

## Verify First

Each delivery starts by checking its facts live, as `dmplt-admin`:

1. **Tables.** The documentation names the metastore admin, the table's owner and
   `SELECT` holders as those who can list a table. Confirm that the catalog's owner sees
   them all. If not, `data_plane` grants `dmplt-admin` what is missing.
2. **Schema deletion.** The API reference lets the parent catalog's owner delete a
   schema; another page says only the schema's owner may. Confirm on a throwaway schema.
3. **Jobs.** Confirm that a workspace admin lists the jobs of every principal.
4. **`dmplt_adb.default`.** Confirm that Terraform can own its grants, since the workspace
   administrators' group owns it.

## Tests

- **Guard:** a removable domain's four deletes pass; the same deletes without a record,
  any other resource, and every replace are blocked; a mix with an update goes to review.
- **`removable.py`:** owns nothing, owns a schema, owns a job, principal never created,
  API error.
- **Deletion records:** the row and its record go together; a refused deletion (domain
  still in use) records nothing.
- **Comparison:** one case per row of the ownership and treatment tables, plus an
  incomplete inventory and an object adopted after its removal was approved.
- **Live:** create and delete a throwaway domain and see its principal go; create a schema
  by hand in `dev` and see it listed, adopted, and removed.

## Calls Made in This Design

Not discussed with the owner; each can be changed at review:

1. A deleted domain's principal goes at once, with no waiting period.
2. Jobs and empty schemas of a deleted product are removed without asking.
3. Only Platform Admins see the page and decide.
4. New items are announced by a failing run, not by a notification of the platform's own.
5. Removals run in the workflow without a second approval on GitHub.
6. A table in a product's schema that no contract names is listed, even if it is only a
   staging table. Ignoring it silences it.

## Left to the Builder

File layout inside each layer, names of the response models, how the form receives the
found columns, and how the workflow scripts are split.
