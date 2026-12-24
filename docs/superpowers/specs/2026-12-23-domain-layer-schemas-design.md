# Bronze, Silver and Gold Schemas per Domain Design

**Date:** 2026-12-23
**Status:** Approved by the owner on 2026-12-23. Delivery 1 is live since v0.8.0 and delivery 2 since v0.9.0, with the existing products moved. The layout (one schema per domain and layer, three layers), the names `b_`, `s_` and `g_`, and table names without the product were chosen by the owner on 2026-12-23.

## Why

Creating a domain creates its Databricks principal and nothing else. Schemas appear
later, one per product (`dev.riscos_scr_credito`), when each product's job first runs.

The owner wants a domain's schemas to exist as soon as the domain does, and is worried
about what happens as products multiply: a long list of schemas and tables that nobody
can find their way in.

The number of tables does not change with the layout. What changes is how many places
there are to look, and whether working tables are told apart from the ones meant for
others. With 5 domains and 50 products, today's layout gives 50 schemas per
environment; this one gives 15, and stays at 15 with 500 products.

## Goals

- A domain is born with three schemas in each catalog, with no manual step:

  | Layer | Schema | Holds | Read by |
  |---|---|---|---|
  | Bronze | `b_riscos` | data and files as they arrived | the domain only |
  | Silver | `s_riscos` | working tables of the domain's products | the domain only |
  | Gold | `g_riscos` | the tables of the domain's contracts | whoever is granted access |

- Existing domains get them on the first run.
- New products write there. The existing ones move.
- The platform shows the layer of every table of every domain, in one page.
- Deleting a domain still removes everything of it that holds no data, on its own.

## Non-Goals

- **Principals in `pre` and `pro`.** The schemas are created there, but no domain can
  write to them until those principals exist.
- **One catalog per domain.** See Approaches.
- **People reading bronze and silver through the platform.** Only the domain's
  principal works there.
- **Granting to groups** instead of to each person. See Limits to Watch.
- **Renaming schemas** when a domain is renamed.

## Must Never Happen

- **A table lost** because a domain or product was renamed, a list came back empty, or
  two products wrote to the same place.
- **Read access granted on a schema.** It would open every table in it, present and
  future. The platform grants `SELECT` on tables only, as today.
- **Bronze or silver opened to another domain.**

## Approaches

| | Example | Trade-off | Decision |
|---|---|---|---|
| **A. Schema per domain and layer** | `dev.g_riscos.scr_credito` | Few schemas, and working data is apart from published data. Changes where products write and how access is decided | **Chosen by the owner** |
| B. One schema per domain | `dev.riscos.gold_scr_credito` | Fewest schemas, but the layer is only a prefix, in one mixed list | Rejected |
| C. One catalog per domain | `riscos_dev.gold.scr_credito` | Cleanest to browse, and what Databricks recommends for a data mesh. Catalogs, storage, authoritative grants and "catalog = environment" would all be redone, and the environment would be in the name | Rejected for its cost today |
| Keep one schema per product and add the domain's | both | The long list stays, plus more schemas | Dropped: works against the reason for this |

## What the Standards Say

- **ODCS v3.2.0** has no notion of layers, and refuses unknown fields: a `layer` on a
  server fails its JSON Schema. A server applies to the whole contract, so one contract
  cannot have tables in two schemas. Both fit: a contract is always gold. A contract
  whose server is `dev` / `g_riscos` validates.
- **ODPS v1.1.0** says nothing about tables. A product reaches its table through the
  output port's `contractId`.
- **Neither asks for the product in a table's name.** The Databricks pages read do not
  either.
- **Databricks** recommends bronze, silver and gold schemas within each catalog. It also
  says schemas may organize data products; that is today's layout, and the one that
  grows with every product.
- **DAMA-DMBOK** is a paid book; only public summaries were read. They support three
  choices made here:
  - a lake without organization and metadata becomes a "data swamp", so tables without
    a contract carry a minimum description;
  - names should not carry the environment: only the catalog does, and schema and table
    are the same in the three (wording seen only in unofficial copies: check the book);
  - a steward and an owner answer for each domain's data, which the domain roles cover.

## Design

Four deliveries, each released on its own, in this order.

### Delivery 1: Schemas Are Born With the Domain

Nothing writes to the new schemas yet, so this one is safe alone.

**The names.** Each schema is the layer's letter and the domain: `b_`, `s_` or `g_`, then
`riscos`. `catalog.domains` keeps the domain's part in `schema_name`: unique, not null, set
at creation from the name's slug with `-` as `_`, and **never changed**. Renaming "Riscos" keeps
`g_riscos`, because contracts, jobs and consumers name it. In Terraform a new name
would also replace the schema. In Catalog Explorer, which sorts by name, the schemas come
grouped by layer, then by domain. The migration fills existing domains with the same rule
as `slugify`, and the integration test compares the two on accented names.

`catalog.removed_domains` gains it too, copied by the statement that records the
deletion.

A new domain is refused when its `schema_name` belongs to another domain, renamed or not,
or to a deleted one whose schemas are still there. The message names that domain.

**The list.** `GET /internal/domains` also returns `schema_name`, for live and removed
domains.

**The stack.** `domain_identities` gains a workspace-level provider, signed in as today
(`dmplt-admin`, which owns the catalogs), and one `databricks_schema` per domain, catalog
and layer, keyed `<domain id>/<catalog>/<layer>`:

- `owner`: the domain's principal in `dev`; the default (`dmplt-admin`) in `pre` and
  `pro`, until those principals exist.
- `force_destroy = false`, so Databricks refuses to delete one that is not empty.
- `comment`: what the layer is for, without the domain's name, so a rename changes
  nothing here.

**Why the principal owns them**, instead of receiving grants:

- `databricks_grants` on a schema is authoritative, and would strip the `USE_SCHEMA`
  the platform gives to approved readers.
- The reconciler removes any `USE_SCHEMA` of a domain principal it did not decide.

Ownership needs no grant, so neither applies. It is also how it works today.

**Deleting a domain.** `removable.py` keeps a principal that owns a schema, and now every
principal owns three. It changes to:

- take the domain's layer schemas from the stack's state, in the three catalogs;
- count one as held only when something is in it: a table, view, volume, function or
  model. The report says what: `schema dev.g_riscos (3 tables)`;
- keep treating any other schema or job as today.

**The guard.** `plan_guard.py` also lets a removable domain's nine schemas go. Any other
delete, and every replace, stays blocked.

**The workflow** keeps its triggers and its report. "Identity ready" now also means the
schemas exist, since the report comes after the apply.

**Screen.** The new domain form shows the three names before saving, and says they do not
change later. The domain's panel lists them.

### Delivery 2: Products Write by Layer

**Names:**

| Table | Location | Example |
|---|---|---|
| Of a contract | `<env>.g_<domain>.<contract table>` | `dev.g_riscos.scr_credito` |
| Working table | `<env>.s_<domain>.<table>` | `dev.s_riscos.operacoes` |
| Raw table or files | `<env>.b_<domain>.<name>` | `dev.b_riscos.arquivos_bcb` |
| Output port without a contract | `<env>.s_<domain>.<port>` | `dev.s_riscos.resumo` |

- **No name carries the product**: the owner finds it cluttered, and no standard asks for
  it. Each table records its product instead, in the property `dmplt.product` (the
  product's id); a volume, which has no properties, in its comment.
- **In gold** two contracts cannot want one name: a contract's title is unique in its
  domain, and the table is named after it. Two domains may use the same title: their
  tables are in different schemas. If another product takes the contract over, consumers
  keep reading the same name.
- **In silver and bronze** nothing keeps two products from choosing one name. So before
  writing, the templates' helper reads who the table belongs to and **stops the job** when
  it is another product's, naming that product. Nothing is written.
- A contract that declares a Databricks server for an environment keeps deciding the
  location there, as today.

**The contract says where its table is.** `servers` is optional in ODCS, and a contract
without it leaves the reader to know the convention. The form of a **new** contract
comes with one Databricks server per environment, filled with the domain's gold schema,
which the person can change or remove. No other field records the layer: a tag would
repeat the schema's name, and a custom property would mean something only to this
platform. Existing contracts are not touched, since changing `servers` makes a new
version.

**Two products, one table.** Today the platform only warns when a product publishes a
contract another one already publishes. Both would now write to the same gold table, so
**Create repository** answers `409`, naming the other product, when an output's location
is already an output of a product with a repository.

**Access.** A product's own schema proved whose a table was. In a shared schema the
contract does:

| Table is in | Opens to approved readers |
|---|---|
| gold of the product's domain | when the port's contract belongs to that domain |
| bronze or silver of any domain | never |
| gold of another domain | never |
| any other schema, named by a contract's server | as today |

Own-domain members keep reading their products' ports. A product still needs a
repository, as today.

**What the repository receives.** `ports.json` gains the bronze and silver schemas per
environment and the product's id. An older template ignores them.

**Templates** (`dmplt-tech-scaffolds`, Python and Scala):

- a helper gives the full name of a working table or volume from its layer and short
  name, so nobody types a schema, records the product on it, and refuses one that is
  another product's or that records none;
- each table written gets a comment: product, and contract with version in gold, or a
  one-line description in silver and bronze. The helper requires the description;
- they stop creating schemas in shared environments. A missing one fails with a message
  that points to the domain's identity. The personal `sandbox` still creates its own,
  `<schema>_<you>`.

**Existing products** move once, in this order. There are few, no job is scheduled, and
data can be loaded again, so there is no period with two conventions:

1. Release the platform.
2. `scr-credito`: a PR changes its output to gold and its volume to bronze. Merge, then
   run the job.
3. Run the access reconciliation. A Platform Admin reviews a dry run first and forces it
   if the removal limit stops the pass.
4. `exposicao-cartoes`: a PR changes its input and its output. Merge, then run the job.
5. Any other product with a repository, the same way. `dp-risco-exposicao-credito` stays
   as it is, as decided in the scaffolds design.

Between steps 1 and 4, `exposicao-cartoes` may be unable to read `scr-credito`. Each run
costs compute, so **the owner authorizes each one**.

**"Move to domain identity"** transferred a product's schema to its domain. The domain
now owns its schemas from the start, so if no repository still deploys as the
organization, the action goes away.

### Delivery 3: Close the Old Layout

1. The old product schemas are dropped, one by one, after the owner confirms each.
2. `CREATE_SCHEMA` on `dev` is taken from `dmplt-domain-principals-dev`. From then on no
   product can add a schema, so the list stays short.

**Changes to the drift design** (`2026-12-22-databricks-drift-design.md`, delivery 3, not
planned yet): a layer schema of a live domain has an owner; a table in bronze or silver
has one when its recorded product is live; what a deleted product leaves is tables, so
it always waits for a decision.

### Delivery 4: The Tables Page

One page, every domain, three columns. The environment is chosen at the top.

```
Tables   [dev v]

Riscos
 Bronze                        Silver                          Gold
 b_riscos                      s_riscos                        g_riscos
 arquivos_bcb                  operacoes                       scr_credito
 Files · product scr-credito   Product scr-credito             Contract v1.0.0 · product scr-credito
```

- **Gold** comes from the contracts and products the platform already has. Each table
  links to its contract.
- **Bronze and silver** have no contract, so the platform does not know them. They come
  from the daily inventory of the drift design (its delivery 3), which this delivery
  waits for. The page says when the inventory was taken. Descriptions come from the
  tables' comments.
- **The product** comes from what the table records. One that records none shows as
  "No product".
- **Who sees what:** everyone sees gold, as with published contracts; an unpublished
  contract's table shows only to those who can read the contract. Bronze and silver show
  only to the domain's members and to Platform Admins. The page lists names, never data,
  and gives no access.

On a phone the columns stack.

## What Can Go Wrong

| Failure | What happens |
|---|---|
| A schema with that name already exists | The apply fails and names it; the domain shows "Identity failed". An operator imports or renames it, then retries |
| The stack runs before the new backend is up | The list has no `schema_name`: no schema is planned. The next run creates them |
| The backend is rolled back after schemas exist | The plan would delete them, and the guard blocks it |
| Two products pick one name in silver or bronze | The second job stops before writing. Code that writes without the helper is not protected |
| A deleted domain still has tables | Its schemas and principal stay, and the run says what is in them |
| Two domains whose names give one `schema_name` | The second is refused at creation |
| A job drops a layer schema by mistake | Its tables are lost, as with a product's schema today, but for the whole domain. The next run creates it again, empty; Databricks can recover managed tables for 7 days |

## Limits to Watch

From the Azure Databricks limits page, 2026-12-16:

| Limit | Value | Can be raised |
|---|---|---|
| Privileges on a table | 1,000 | yes |
| Privileges on a schema | 4,000 | yes |
| Tables or volumes in a schema | 10,000 each | yes |
| Schemas in a catalog | 10,000 | yes |
| Tables in the metastore | 1,000,000 | no |
| Saved jobs in the workspace | 12,000 | no |

The first two come first. The platform grants to each person, so each reader takes one
privilege on the table and one on the schema, and all of a domain's readers now share one
gold schema. Granting to groups solves it, and is also what DAMA recommends. The access
design rejected groups per port because the backend would need account rights; reopen
that when a domain passes about 500 readers.

## Cost

No new Azure resource and no SQL warehouse. An empty schema costs nothing. The only spend
is one run of each product that moves.

## Verify First

1. That `dmplt-admin` can create a schema owned by a service principal, and that this
   principal can then create tables and volumes in it with only `USE_CATALOG`.
2. That the catalog's owner lists every table, volume, function and model in a schema it
   does not own. If not, `removable.py` could call a full schema empty. Databricks would
   still refuse to delete it.
3. That a schema and its principal are destroyed in that order.
4. That a table's property survives an overwrite of the table, in Python and in Scala. If
   not, the helper writes it again each time.

## Tests

- **Schema names:** accents, renaming, and a name taken by a live, a renamed and a deleted
  domain; the migration against `slugify`.
- **Guard:** a removable domain's schemas may go; the same deletes without a record, and
  every replace, are blocked.
- **`removable.py`:** empty layers, one with a table, one with only a volume, a full one
  in `pre`, an old product schema, an API error.
- **Locations:** one case per row of the names table, plus a renamed domain, a suffixed
  repository, and a contract that declares its server.
- **Access:** one case per row of the access table.
- **Create repository:** `409` for a location already taken.
- **Templates' helper:** a new table, the product's own, another product's, and one that
  records no product.
- **New contract form:** servers filled with the domain's gold schema, and refilled when
  the domain changes only if the person has not edited them.
- **Tables page:** a member, an outsider and an admin each see what the rules say.
- **Live:** create a throwaway domain and see nine schemas; delete it and see them go;
  write a silver table and check that another domain's reader cannot open it.

## Calls Made in This Design

Not discussed with the owner; each can be changed at review:

1. Schemas are created in the three catalogs, although only `dev` can be written today.
2. A domain's schema names never change, even when it is renamed.
3. People of the domain do not read bronze and silver through the platform. The group
   `dmplt-readers` still reads every catalog until it is retired.
4. An output port without a contract goes to silver.
5. Existing products move by loading data again, not by moving tables.
6. A description is required for silver and bronze tables.
7. Products lose the right to create schemas.
8. Only members of a domain see the names of its bronze and silver tables.

## Left to the Builder

File layout, names of functions and response fields, the shape of the new part of
`ports.json`, the wording of messages, and how the integration test covers the migration.
