# Domain Roles and Join Requests Design

**Date:** 2026-12-22
**Status:** Waiting for the owner's approval

## Why

The owner wants a person to ask to join a domain, and the domain's owner to let
them in. Joining is for working in the domain: a member creates data products and
data contracts there, and a Steward or Owner of that domain approves the contracts.

Four things in the platform today stand in the way:

1. **Being a member is not enough to create anything.** Creating needs the platform
   role Data Steward or Data Owner. Every new user is a Data Consumer, and only a
   platform admin changes that, through the API.
2. **The role follows the person into every domain.** A Data Steward of Risco who
   joins Vendas is a Steward there too, and nobody in Vendas decided it. The role
   kept per domain (`maintainer`, `member`) changes no permission.
3. **There are two owners.** The domain's registered owner (`domains.owner_id`) and
   the Data Owners who are members have different powers.
4. **Membership can read another domain's tables.** See Part A. This exists today,
   for Stewards and Owners. It must be closed before any member can create contracts
   and products.

## Decisions Made With the Owner (2026-12-22)

1. Every member of a domain creates and edits its products and contracts.
2. A contract goes through the approval of a **Steward or an Owner** of its domain.
3. A Steward of one domain is not a Steward of another: **the role is kept per
   domain.**
4. Whoever joins through a request starts as Member. The domain's Owner changes the
   role later.
5. The registered owner becomes a member with the Owner role, and only that concept
   remains. They also start reading the domain's tables.
6. A Steward does not approve a contract they submitted. An Owner may, since they
   answer for the domain.
7. Products are saved without approval, as today.
8. Approval of changes to a **published** contract is the next project, not this one.

## Goals

- A person outside a domain asks to join it from the Domains page, and sees the answer.
- The domain's Owners, or a platform admin, approve or reject in one place.
- A new member creates a product and a contract, and submits the contract, with no
  help from an admin.
- What a person may do in a domain depends only on their role in that domain.
- A contract hands out access to tables only after someone who answers for the domain
  approved it.

## Non-goals

- **Approval of changes to a published contract.** Until then a Member cannot edit a
  published contract, and Stewards and Owners edit it directly, as Stewards do today.
- **Approval of products.**
- **Emails or other notifications.** The menu shows how many requests wait.
- **Leaving a domain on one's own, or membership that expires.** Owners remove members.
- **Stopping a Steward or an Owner from approving a contract that names another
  domain's tables.** See Approaches, "Where to check the tables".

## Anti-goals

- **Nobody loses a permission on the day this ships**, except access that Part A
  removes on purpose.
- **No button that answers `403`.** What a person may not do is not shown.
- **No second copy of a rule.** The backend decides. The page shows what it allows.

## Approaches

**How a member gets the right to create**

| Option | Trade-off | |
|---|---|---|
| Every member creates | One step. Data Consumers who are members today gain the right | **Chosen** |
| The Owner picks who creates when approving | Control per person, one more decision per request, and a plain Member creates nothing | Rejected |
| Approving makes the person a Data Steward of the platform | No rule changes, but the role applies in every domain of theirs and outlives the membership | Rejected |

**Where the role lives**

| Option | Trade-off | |
|---|---|---|
| One role per domain: Member, Steward, Owner | Every permission check changes once. Each domain decides for itself | **Chosen** |
| Keep the platform role, and mark the domains where it applies | Less code, but nobody can be Steward in one domain and Owner in another | Rejected |

**Where to keep the requests**

| Option | Trade-off | |
|---|---|---|
| A table of their own | A few similar lines of code | **Chosen** |
| Reuse `access_requests` | It requires a product, a port and a contract, it expires, and each decision reconciles that port. None of it fits joining a domain | Rejected |

**Where to check the tables a port gives access to**

| Option | Trade-off | |
|---|---|---|
| In the reconcile, which makes every grant | One place, and later edits to the contract or product cannot get around it | **Chosen** |
| When the product is saved | The contract can change after the product was saved | Rejected |
| Ask Unity Catalog who owns each schema | The strongest check, and it would cover a careless approval too. It needs one more call per schema, and schemas made before the domain identities may still have the old owner | Follow-up |

## Part A: What a Contract Gives Access To

### The problem

Every member of a domain reads the tables of its products' output ports. The tables
come from the port's contract, whose servers are free text. Nothing checks that they
belong to the domain, or that anyone approved the contract. So a Steward or an Owner
can today write a draft contract that names `dev.folha_salarios`, use it in a product
of their own domain, and the next hourly pass gives the whole domain read access to
that table. Using another domain's published contract as an output does the same: the
API only warns. A throwaway test on the reconcile confirmed the grant.

A second problem lets a change slip past the approval. The reconcile reads the
**version history**, and a version is recorded when the draft is created. Editing the
draft under the same version does not update that record. The history, and the access
it gives, can therefore differ from the text that was approved.

### The rule

A port gives access to a table only when one of these holds:

1. The table is in **the product's own schema**, `<target>.<schema named after its
   repository>`, and the repository exists. Only the platform sets `repo_url`, and
   GitHub keeps the name unique. Without a repository the schema's name comes from the
   domain's and the product's names, and two domains can arrive at the same one.
2. The contract **names the table's catalog and schema itself**, it **belongs to the
   product's domain**, and the pinned version **is published**.

Otherwise nobody gets it: neither the domain's members nor the grantees of approved
requests. Members keep reading what their own product writes while its contract is
still a draft.

Grants that no longer pass the rule are removed by the next pass, as any other.

### Published versions

`catalog.contract_versions` gains `published BOOLEAN NOT NULL DEFAULT false`.

- Saving a `draft` replaces the row of its current version.
- Approving (`in_review` → `active`) writes the approved text in that row and sets
  `published`, in the same transaction.
- A version recorded while the contract is already published (an edit by a Steward or
  an Owner, or the GitHub sync) is born published.
- Publishing a version whose number exists unpublished replaces that row.
- A published row never changes. The trigger that rejects every `UPDATE` now rejects
  it only when the old row is published. `app_user` gets `UPDATE` on `yaml_content`,
  `published` and `created_by`.
- A draft version that was never approved stays unpublished, even after a later
  version of the contract is published.
- **Migration:** every version of a contract that is `active`, `deprecated` or
  `retired` becomes published, which keeps today's access. The others do not.

### Ports whose version is not published

- `access` of the output port is `not_requestable`, so the page offers no request.
  For the domain's own members it stays `own_domain`. An input port fed by such an
  output offers no request either.
- `POST .../access-requests` answers `409`: `This port's contract is not approved yet`.

### Create repository

`POST /data-products/{id}/repository` accepts any signed-in user today, and the
repository deploys as the domain's principal. It now takes the same people who edit
the product. The page already shows the button only to them.

## Part B: One Role per Domain

### Data

`catalog.domain_members.role` becomes `owner`, `steward` or `member`. The migration
drops the old `CHECK`, converts, and adds the new one:

| Today | Role in that domain |
|---|---|
| Registered owner of the domain (added as a member if they are not one) | `owner` |
| Member whose platform role is Data Owner | `owner` |
| Member whose platform role is Data Steward | `steward` |
| Any other member | `member` |

The migration changes `iam.users.role` and `domains.owner_id` in no way. The code stops
reading `owner_id`, and reads the platform role only as "is a platform admin". Going
back to the previous version therefore finds both as they were. A later migration
removes them.

### Platform role

The API shows `PLATFORM_ADMIN` or `USER`. `PATCH /users/{id}/role` accepts these two.
Until the cleanup migration, `USER` is stored as `DATA_CONSUMER`. The Entra ID design,
not built yet, creates people as `DATA_CONSUMER`: that becomes `USER`.

### Who does what in a domain

A platform admin does everything. **Bold** is new compared with today's equivalent role.

| | Member | Steward | Owner |
|---|---|---|---|
| Read the tables of the domain's products | yes | yes | yes |
| Create and edit products, create their repository | **yes** | yes | yes |
| Delete products | | | yes |
| Create contracts | **yes** | yes | yes |
| Read and edit drafts, submit for review | **yes** | yes | **yes** (read them already) |
| Withdraw or send back a contract in review | **their own** | yes | yes |
| Approve a contract | | **if someone else submitted it** | yes |
| Edit a published contract | | yes | **yes** |
| Invite people to read a draft | | yes | **yes** |
| Deprecate, reactivate, retire, delete contracts | | | yes |
| Ask for port access for the domain, or give it up | | yes | yes |
| Decide on port access, and revoke it | | | yes |
| Manage members and roles, decide on join requests | | | yes |
| Edit the domain's name and description | | | **yes** (only the registered owner today) |

The **bold** items of the Member and Steward columns arrive with Part C. The Owner's
arrive with Part B: a registered owner who is a Data Steward today becomes Owner, and
must not lose the editing of contracts in between. Everything else in Part B is today's
rule read from the new role, so it can be checked against it.

### Owners

- A domain can have several Owners. Every screen that shows "Owner" lists them.
- **A domain does not lose its last Owner** by a role change or a removal, whoever asks:
  `409`, `This is the domain's only Owner. Name another one first.` The check locks the
  domain's row, so two Owners cannot step down at the same time.
- Deleting a user still works when they are the only Owner. That domain, like one the
  GitHub sync creates, shows "No owner", and platform admins decide its requests.
- `POST /domains` keeps `owner_id`: that person becomes the first Owner, in the same
  transaction.
- `PUT /domains/{id}` no longer takes `owner_id`. Owners change in the member list.
- Domain responses lose `owner_id` and `owner_username`.

### Code

- `DomainRole` is a value object next to `UserRole`.
- `permissions.py` gives the caller's role in one domain, or in all of theirs with one
  query. It replaces `is_domain_member`, `member_domain_ids` and `may_manage_members`
  where the role matters.
- `contract_access.py` and `data_access.py` stay the only homes of their rules, and
  receive the domain role instead of the platform role.
- `GET /users/{id}/domains` returns `role` with each domain. The page derives from it
  what to offer.

### Screens

- **Domains:** the role select offers Member, Steward and Owner. The card badge and the
  filters follow the same names. "Maintainer" goes away.
- **Overview:** "without a maintainer" becomes "without an owner".
- **Profile:** "Platform admin" or "User", and the list of domains with the role in each.
- **Admin, edit domain:** loses the owner picker.

## Part C: Members Create, Stewards and Owners Approve

`catalog.data_contracts` gains `submitted_by UUID REFERENCES iam.users(id) ON DELETE SET
NULL`. It is set when the contract moves to `in_review`, and cleared on any other move. A
contract already in review when this ships has none, so any Steward may approve it.

| From | To | Who (besides an admin) |
|---|---|---|
| `draft` | `in_review` | Any member |
| `in_review` | `draft` | Whoever submitted it, Stewards, Owners |
| `in_review` | `active` | Owners, and Stewards other than whoever submitted it |
| Every other move | | Owners, as today |

- A Member edits every draft of the domain, not only their own.
- **Moving a contract to another domain** needs the right to edit it in both, as products
  already do.
- A Member who sends an edit to a published contract gets `403`: `Only a Steward or an
  Owner of this domain can change a published contract`. The page shows no Edit button.
- Someone in no domain, admins aside, sees no "New" action. The contract and product
  forms, opened by their address, say `You are not in any domain yet` and link to Domains.

The bar of a contract in review:

```
Awaiting review by a Steward or Owner of Risco.            [Approve] [Request changes]

the Steward who submitted it:
You submitted this. Another Steward or an Owner approves it.               [Withdraw]
```

## Part D: Asking to Join a Domain

### Data

```sql
CREATE TABLE catalog.domain_join_requests (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    domain_id     UUID NOT NULL REFERENCES catalog.domains(id) ON DELETE CASCADE,
    user_id       UUID NOT NULL REFERENCES iam.users(id) ON DELETE CASCADE,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
    reason        TEXT NOT NULL,
    decision_note TEXT NOT NULL DEFAULT '',
    decided_by    UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at    TIMESTAMPTZ
);
-- One pending request per person and domain.
CREATE UNIQUE INDEX domain_join_requests_pending
    ON catalog.domain_join_requests (domain_id, user_id) WHERE status = 'pending';
CREATE INDEX idx_domain_join_requests_user ON catalog.domain_join_requests (user_id);
```

### API

| Endpoint | Who | |
|---|---|---|
| `POST /domains/{id}/join-requests` | Anyone signed in | `{ "reason": "…" }`, not blank, up to 500 characters |
| `GET /domain-join-requests?inbox=true` | Everyone | Pending requests the caller decides: of the domains they own, or all for an admin |
| `GET /domain-join-requests?mine=true` | Everyone | The caller's requests, newest first |
| `POST /domain-join-requests/{id}/approve` | Owner, admin | |
| `POST /domain-join-requests/{id}/reject` | Owner, admin | `{ "note": "…" }`, required |
| `POST /domain-join-requests/{id}/cancel` | Whoever asked | |

- `409` for a member: `You are already a member of this domain`. `409` with one pending:
  `You already asked to join this domain`. `404` for an unknown domain.
- A row carries the domain's name, and the person's name and email, since two people can
  share a name. Each list is one query.
- **Approving** changes the status and adds the person as `member` in one transaction. It
  then reconciles the domain's products, as adding by hand does. If the person is already
  a member, their role stays.
- A decision on a request that is no longer pending answers `409`: `This request changed
  meanwhile; reload it`.
- **Adding someone by hand** ("+ Add") closes their pending request as approved.
- After a rejection the person may ask again. A removed member may too.

### Screens

Domains, for someone outside:

```
Risco                         [No Access]
Risk models and exposure.
Owner    olga

[ Request to join ]

after asking:
Waiting for olga.               [Cancel]
```

```
Request to join Risco
  Why do you want to join?
  [ I will build the PD product            ]

  As a member you create products and contracts in Risco, and read its products'
  tables. A Steward or an Owner approves contracts before they are published.
  To only read data, request access to a port on the product's page.

                             [Cancel] [Send request]
```

A domain with no Owner says "Waiting for a platform admin".

Access requests, whose menu count adds both kinds:

```
Inbox 2 | Mine
To join a domain
  ana · ana@example.com        wants to join Risco
  I will build the PD product
  [Approve] [Reject]

To read data
  Exposicao · exposicao …
```

- The Inbox tab shows for admins and for Owners of at least one domain.
- A group with nothing in it is not shown. "Mine" has the same two groups, with the
  status and the note of a rejection.
- Approve acts at once. Reject asks for the reason, as port requests do.

## Testing

- **Part A:** the reconcile gives nothing for another domain's table, through a draft,
  through another domain's published contract, and through an old unapproved version of an
  approved contract. It still gives the product's own schema with a draft contract, and
  everything it gives today for a published contract of the domain. The approved text is
  what the history holds. A published row refuses `UPDATE` on a real Postgres.
- **Part B:** one table over platform role × member or not × registered owner or not ×
  action, comparing the old rule with the new one after the migration. The only
  differences allowed are listed in the test: what registered owners gain, and what
  Owners gain in the table above. The migration test covers each row of the conversion table.
- **Part C:** the transition table over domain role × submitted it or not × status.
- **Part D:** approve while someone else adds the person or decides, two pending requests
  at once, and each `409`.
- The new lists enter the N+1 tests.
- **On the local app:** a new user asks to join, the Owner approves, and the new Member
  creates a contract and submits it. The Steward approves it, and a product uses it.

## Delivery

Four pull requests to `develop`, in this order. Each works without the next.

1. **Part A.** It fixes something in production, so it is released first, by itself.
2. **Part B.**
3. **Part C.**
4. **Part D.**

Before Part A goes live, list the ports whose contract is a draft or belongs to another
domain, and the products with no repository: some of their readers may lose access. After the deploy, run a dry run on the Access
reconciliation page before the next hourly pass. A pass that would remove too much stops
by itself and waits for the admin.

Each migration carries its manual rollback, as the others do. Part B's turns `owner` and
`steward` into `maintainer`. The previous version then finds the platform roles and the
registered owners as they were. While Part B deploys, a page left open can break until it
is reloaded.

The backend migrates before the frontend deploys, as in every release.

The repository is public, and this document describes a gap that is open in production.
It is pushed only after Part A is released.

## Left to the Builder

- Names of modules, hooks and components, following the ones around them.
- How the page keeps the caller's roles, as long as it is one query and refreshes after a
  membership change.
- Whether the two inbox groups share a row component.
- Checking published contracts whose stored version differs from their current text, from
  before Part A. A one-off script is enough, and raising the contract's patch version fixes
  each.
