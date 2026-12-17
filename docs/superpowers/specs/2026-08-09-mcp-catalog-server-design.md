# MCP Catalog Server Design

**Date:** 2026-08-09 (first draft), revised 2026-12-15
**Status:** Draft, ready for implementation planning once the owner settles
[Decisions for the Owner](#decisions-for-the-owner)
**Protocol revision:** MCP `2026-07-28` (stateless), with the `initialize`
handshake revisions served for older clients
**SDK:** official `mcp` Python SDK 2.x, `2.3.0` at the time of writing
**Baseline:** `develop` at `bf85ee2`
**Related:** [ODCS adoption](2026-11-01-odcs-adoption-design.md),
[ODPS adoption](2026-11-24-odps-adoption-design.md),
[contract access layers](2026-11-26-contract-access-layers-design.md),
[domain identities and data access](2026-12-07-domain-identities-and-data-access-design.md),
[Entra ID sign-in](2026-12-07-entra-id-sign-in-design.md) (draft)

---

## What Changed Since the First Draft

The first draft (PR #27) was written against a catalog that no longer exists. Every
assumption it scoped the tool surface by has since changed:

| First draft (2026-08-09) | `develop` today | Consequence here |
|---|---|---|
| A product points at one contract (`data_contracts_id`) | Input and output ports, each with a contract and a version (ODPS plan 1); `data_contracts_id` dropped (ODPS plan 2) | `find_contract_implementations` becomes `find_contract_usage`, backed by `GET /data-contracts/{id}/ports` |
| No lineage | Ports carry `produced_by` (inputs) and `consumed_by` (outputs) | `get_product` shows one hop up and down |
| No version history | Immutable snapshots: `GET /data-contracts/{id}/versions` and `/versions/{v}/yaml` (ODCS plan 5) | New `list_contract_versions`; `get_contract_yaml` takes a `version` |
| No product document | `GET /data-products/{id}/odps`, ODPS `v1.1.0` (ODPS plan 3) | New `get_product_odps` and a resource template |
| A non-stakeholder consumer could not read a contract | Everyone reads published contracts; drafts only their domain and invited stakeholders (PR #67) | No special handling: the API filters, the server forwards |
| Products had a free-text description | ODPS `description`, `context` (instructions, constraints, verified statements) on products and output ports, written "for AI agents" (ODPS plan 2) | Tools and prompts surface `context`; it is the producer's own guidance to agents |
| SDK for `2026-07-28` in beta | `mcp` 2.0.0 released 2026-07-28; 2.3.0 on 2026-10-02 | Open question 3 of the first draft is closed: pin a stable 2.x |
| The platform issues its own HS256 JWTs | Still true, but the Entra ID sign-in design (draft) removes them, and `/auth/refresh` with them | Token handling is a pluggable provider, not a fixed env var pair |
| YAML endpoint without the stakeholder check | Fixed in PR #25, then replaced by the access layers | Nothing to do |

---

## Why

The catalog (contracts, products, ports, domains, version history) is reachable only
through the web UI and the REST API. An agent asked "which contracts does the
marketing domain publish", "what does `exposicao-credito` guarantee", "who consumes
this contract and what breaks if I remove a column" or "how should I use this
product" has no way in.

A **read-only MCP server** lets MCP clients (Claude Code, Claude Desktop, Cursor,
IDE agents) answer those questions with the caller's own identity. It is a thin
translation layer over the REST API: every rule the platform enforces keeps applying,
because the server is just another authenticated API client.

---

## Goals

- Discovery, contract content, product documentation, lineage one hop each way, and
  version history, for any MCP client, with no duplicated authorization logic.
- Surface each product's ODPS `context` (instructions, constraints, verified
  statements) so agents follow the producer's guidance instead of guessing.
- Zero new infrastructure and zero new cost in phase 1.
- All MCP SDK coupling in one module; tool logic in plain functions.
- Survive the Entra ID switch without a rewrite: the token source is pluggable.
- Leave a clean seam for a Streamable HTTP endpoint (phase 2).

## Non-goals

- **Any write.** No create, update, delete, status move, stakeholder invitation,
  repository creation, contract sync, or access request or decision. See
  [Calls Made by the Designer](#calls-made-by-the-designer), 1.
- **Reading data.** The server reads metadata only. It never queries Databricks or
  Unity Catalog, and never asks for or uses a person's data access.
- **Multi-hop lineage.** One hop up and down comes with `get_product`. A
  `get_lineage(depth)` tool waits for a lineage endpoint in the API; composing it
  from per-product reads would be N+1 calls in the agent loop.
- **Administration.** `/users`, `/internal/*`, `/admin/*`, domain identity
  retries, and the repository preview stay out.
- **Server-side filtering on the REST API** in phase 1 (see
  [Client-side filtering](#client-side-filtering)).
- **A hosted, multi-tenant endpoint** in phase 1.
- **Changes to the REST API.** The server is purely additive.

## Anti-goals

- **An empty list that means "failed".** A failed read is an error the model can
  see, never `[]` that it will read as "no contracts exist".
- **A service account or a shared token.** That would be the RBAC bypass this design
  exists to avoid.
- **Governance rules repeated in tool descriptions.** They live once, in resources.
- **The whole catalog in context.** List tools return summaries, capped and paged.

---

## Approaches

| Approach | Trade-off | Verdict |
|---|---|---|
| **One STDIO process per person, calling the REST API with that person's token** | No deployment, no TLS, no new authorization design; identity is the person's own. One network hop per call, irrelevant at agent latency | **Phase 1** |
| Streamable HTTP mounted on the FastAPI app at `/mcp` | One organization-wide endpoint. Needs the MCP authorization flow, which is natural only once the API validates Entra ID tokens | **Phase 2**, after Entra ID sign-in |
| Read Postgres directly | The database is in Azure and not reachable from a laptop; would reimplement `can_read`, membership and stakeholder checks | Rejected |

---

## Protocol Baseline (`2026-07-28`)

Verified against the SDK (see [Verified Facts](#verified-facts-2026-12-15)):

- **Stateless.** No `initialize` handshake and no `Mcp-Session-Id`: protocol version
  and client capabilities travel in `_meta` on every request. The server keeps no
  per-connection state, which is what makes the phase 2 mount cheap.
- **`server/discover`** advertises versions, capabilities and identity.
- **`resultType`** on every result. All tools here return `"complete"`; none needs
  `"input_required"`.
- **Cache hints.** `ttlMs` and `cacheScope` (`public` or `private`) on the cacheable
  methods: `server/discover`, `tools/list`, `prompts/list`, `resources/list`,
  `resources/templates/list`, `resources/read`.
- **No logging feature.** `logging/setLevel` exists only in the handshake revisions.
  The server logs to `stderr`.
- **Older clients.** SDK 2.x also serves `2024-11-05` through `2025-11-25` through
  the `initialize` handshake. Clients that have not moved to `2026-07-28` keep
  working; they ignore the cache hints.
- **Deterministic order.** Tools, resources and prompts are registered in a fixed
  order and listed in that order.

---

## Design

### 1. Architecture

```
┌──────────────────┐
│  MCP client      │   Claude Code / Claude Desktop / Cursor
└────────┬─────────┘
         │  JSON-RPC over stdin/stdout
         ▼
┌────────────────────────────────────────────────────────────┐
│  backend/mcp/server.py        ← ALL SDK coupling           │
│    MCPServer registration, cache hints, error mapping,     │
│    stdio run, stderr logging                               │
├────────────────────────────────────────────────────────────┤
│  backend/mcp/tools.py         ← pure async functions       │
│    (client, **kwargs) -> dict | str, no SDK, no transport  │
│  backend/mcp/projections.py   ← pure: API JSON -> outputs  │
├────────────────────────────────────────────────────────────┤
│  backend/mcp/client.py        ← CatalogClient (httpx)      │
│  backend/mcp/auth.py          ← TokenProvider              │
│  backend/mcp/config.py        ← its own env, nothing else  │
└────────┬───────────────────────────────────────────────────┘
         │  HTTPS, Authorization: Bearer <the person's token>
         ▼
┌────────────────────────────────────────────────────────────┐
│  Platform REST API /api/v1/...  (rules apply unchanged)    │
└────────────────────────────────────────────────────────────┘
```

Content files support the adapter and hold text, not logic: `descriptions.py`
(tool, resource and prompt texts), `prompts.py` (templates) and `reference/`.

**Import boundary.** `backend/mcp/` imports only the standard library, `httpx`, the
SDK and itself. It never imports `backend.infra`, `backend.interface` or
`backend.use_cases`: the server is a client of the platform, not an instance of it,
and must not read the platform's `.env`, database or secrets. A test enforces it.

**`CatalogClient`** wraps `httpx.AsyncClient` with one method per endpoint, an
internal `_raise_for_status` and no caching, like `backend/infra/github_client.py`.
It takes an optional `transport` so that tests pass `httpx.MockTransport` (the
repository's convention) and phase 2 passes `httpx.ASGITransport`.

```python
async def list_contracts(self) -> list[dict]
async def get_contract(self, contract_id: str) -> dict
async def get_contract_yaml(self, contract_id: str) -> str
async def list_contract_versions(self, contract_id: str) -> list[dict]
async def get_contract_version_yaml(self, contract_id: str, version: str) -> str
async def list_contract_ports(self, contract_id: str) -> list[dict]
async def list_products(self) -> list[dict]
async def get_product(self, product_id: str) -> dict
async def get_product_odps(self, product_id: str) -> str
async def list_domains(self) -> list[dict]
```

### 2. Endpoints Used

All under `/api/v1`, all `GET`, all with the person's bearer token.

| Endpoint | Who may read (enforced by the API) | Used by |
|---|---|---|
| `/data-contracts` | Published contracts (`active`, `deprecated`, `retired`) for everyone; drafts and `in_review` for Platform Admins, the domain's stewards and owners, and invited stakeholders | `search_contracts` |
| `/data-contracts/{id}` | Same rule; an unreadable draft answers `403` | `get_contract` |
| `/data-contracts/{id}/yaml` | Same rule | `get_contract_yaml` |
| `/data-contracts/{id}/versions` | Same rule | `list_contract_versions` |
| `/data-contracts/{id}/versions/{v}/yaml` | Same rule; the stored snapshot, verbatim | `get_contract_yaml(version)` |
| `/data-contracts/{id}/ports` | Any authenticated user (owner decision in the access layers spec: it lists only product and port names) | `find_contract_usage` |
| `/data-products` | Any authenticated user | `search_products` |
| `/data-products/{id}` | Any authenticated user | `get_product` |
| `/data-products/{id}/odps` | Any authenticated user | `get_product_odps` |
| `/domains` | Any authenticated user | `list_domains` |

A product's port shows its contract's title, status and version even when the
contract is a draft the caller cannot open. That is a deliberate decision of the
access layers spec ("Data product responses keep showing the contract summary of a
port"); the server inherits it and adds nothing.

### 3. Tool Surface

Nine tools, listed in this order. Every tool carries the annotations
`readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`,
`openWorldHint: false`. JSON tools declare an `outputSchema` and return structured
content plus the same JSON as text; YAML tools return text.

| # | Tool | Input | Backing call | Output |
|---|---|---|---|---|
| 1 | `search_contracts` | `query?`, `domain?`, `tier?` (1–4), `status?`, `limit` (default 20, max 100), `offset` (default 0) | `/data-contracts` | `{total, offset, items: [contract summary]}` |
| 2 | `get_contract` | `contract_id` | `/data-contracts/{id}` | The API response, unchanged, plus `web_url` |
| 3 | `get_contract_yaml` | `contract_id`, `version?` | `/yaml`, or `/versions/{v}/yaml` when `version` is given | ODCS `v3.2.0` YAML, verbatim |
| 4 | `list_contract_versions` | `contract_id` | `/versions` | `{contract_id, versions: [{version, created_at}]}`, newest first |
| 5 | `find_contract_usage` | `contract_id` | `/ports` | `{producers: [usage], consumers: [usage]}`; empty lists, not an error, when none |
| 6 | `search_products` | `query?`, `domain?`, `status?`, `limit`, `offset` | `/data-products` | `{total, offset, items: [product summary]}` |
| 7 | `get_product` | `product_id` | `/data-products/{id}` | Product projection (below), plus `web_url` |
| 8 | `get_product_odps` | `product_id` | `/odps` | ODPS `v1.1.0` YAML, verbatim |
| 9 | `list_domains` | `query?` | `/domains` | `[{id, name, description, owner, members: [{name, role}], contract_count}]` |

**Projections** (pure functions in `projections.py`, one per output shape):

- *Contract summary:* `id`, `title`, `version`, `status`, `tier`, `domain`, `owner`,
  `purpose` (the ODCS `description.purpose`, cut at 300 characters).
- *Usage:* `product_id`, `product_name`, `domain`, `product_status`, `port_name`,
  `version`. `role = output` goes to `producers`, `role = input` to `consumers`.
- *Product summary:* `id`, `name`, `domain`, `status`, `version`, `purpose`, and
  `outputs: [{name, contract_title, contract_version}]`.
- *Product:* `id`, `name`, `domain`, `status`, `version`, `type`, `description`
  (purpose, usage, limitations), `context`, `team`, `support`, `tags`;
  `input_ports` with `contract` and `produced_by`; `output_ports` with `contract`,
  `type`, `description`, `context`, `consumed_by`; `management_ports`; `repo_url`;
  `implementation`. Dropped as noise for an agent: `created_at`, `updated_at`,
  `warnings`, `custom_properties` and `authoritative_definitions` (both still in
  `get_product_odps`).
- *Domain:* identity fields (`identity_status`, `databricks_client_id`) are dropped.
  They are not secret, but they answer no catalog question.

`web_url` is `<PLATFORM_WEB_URL>/data-contracts/{id}` or `/data-products/{id}`, and is
omitted when `PLATFORM_WEB_URL` is unset. It is how a read-only server points the
person at the page where they can act (propose a change, request access).

**Search semantics.** Filters combine with AND. `domain` and `status` match exactly,
case-insensitive. `query` matches, case-insensitive, as a substring of `title`,
`owner`, `domain` and `purpose` for contracts, and of `name`, `domain` and
`purpose` for products; a `query` that is a UUID also matches `id` exactly. Results
are sorted by `title` (`name` for products), then `id`, so pages are stable.

**Descriptions** say when to call a tool, not only what it returns. Example:

```
search_contracts — Search the data mesh catalog for data contracts. Call it when the
person asks what data exists, what a domain publishes, or which contracts match a
tier or status. Returns summaries (id, title, version, status, tier, domain, owner,
purpose). Drafts appear only when the person may read them. For the full schema,
quality rules and SLAs, follow up with get_contract or get_contract_yaml; to see who
produces or consumes a contract, use find_contract_usage.
```

`get_product`'s description tells the model that `context.instructions`,
`context.constraints` and `context.verified_statements` are written by the producing
team for agents, and that it should follow them when answering about the product.

#### Client-side filtering

The list endpoints take no query parameters. The tools fetch the list and filter.
That is correct at today's size (tens to low hundreds of contracts and products).
**Trigger to revisit:** when `GET /data-contracts` or `GET /data-products` p95
passes ~500 ms, add `domain`, `tier`, `status` and `q` parameters to the endpoint and
push the filter down. Tool signatures do not change.

### 4. Resources

Resources are application-controlled: the host decides what enters the context.

| URI | Content | `cacheScope`, `ttlMs` |
|---|---|---|
| `datamesh://reference/tiers` | README section "Sistema de Tiers", verbatim | `public`, 1 h |
| `datamesh://reference/evolution-policy` | README section "Política de Evolução", verbatim | `public`, 1 h |
| `datamesh://reference/contract-lifecycle` | Contract statuses, who may move each one (the transition table), what "published" means, product statuses, and the standards in use (ODCS `v3.2.0`, ODPS `v1.1.0`) | `public`, 1 h |
| `datamesh://contracts/{contract_id}/odcs.yaml` | Template: the contract's current ODCS YAML | `private`, 60 s |
| `datamesh://contracts/{contract_id}/versions/{version}/odcs.yaml` | Template: one stored snapshot | `private`, 1 h (snapshots are immutable) |
| `datamesh://products/{product_id}/odps.yaml` | Template: the product's ODPS YAML | `private`, 60 s |

The reference resources are literal files under `backend/mcp/reference/`, in the
README's language. Drift tests catch divergence: the tiers and evolution-policy
files must equal the README sections; every row of `_TRANSITIONS` and every value of
`PUBLISHED_STATUSES` and `PRODUCT_STATUSES` must appear in `contract-lifecycle.md`;
and the standard versions must equal `ODCS_API_VERSION` and `ODPS_API_VERSION`.
Tests may import the backend; the server may not.

The templates duplicate tools on purpose: the tool is for the model deciding
mid-reasoning; the resource is for the person attaching a document up front.

### 5. Prompts

User-invoked templates. All four produce text for the person and never write.

| Prompt | Arguments | Behaviour |
|---|---|---|
| `review_contract` | `contract_id` | Reads the contract, its tier and the tiers and lifecycle references, then audits it against its tier: missing quality rules, absent SLA properties, under-specified semantics, team and support gaps |
| `draft_contract` | `domain`, `tier` | Walks the person through an ODCS `v3.2.0` contract at that tier's rigor. The result is YAML the person enters through the platform's contract form, where a steward proposes it and the domain's owner approves it |
| `impact_analysis` | `contract_id`, `change` (free text) | Reads the contract, its versions and its usage, then classifies the change by the evolution policy (MAJOR or MINOR, or forbidden as a silent semantic change) and lists the consuming products and their domains to notify |
| `use_product` | `product_id` | Reads the product and explains how to consume it: output ports and their contracts, the producer's `context` (instructions, constraints, verified statements), support channels, and the page where the person requests access |

### 6. Authentication

The server carries the person's own credentials and never elevates. A
`TokenProvider` supplies the bearer token:

```python
class TokenProvider(Protocol):
    async def token(self) -> str: ...      # the current access token
    async def renew(self) -> str | None: ...  # a new one after a 401, or None
```

`PLATFORM_AUTH` selects it:

| `PLATFORM_AUTH` | Source | `renew()` | When |
|---|---|---|---|
| `token` (default) | `PLATFORM_TOKEN`; optional `PLATFORM_REFRESH_TOKEN` | `POST /api/v1/auth/refresh` with `{"refresh_token": ...}`; the response holds a new `access_token` only (the refresh token does not rotate) | Today, while the platform issues its own JWTs |
| `command` | `PLATFORM_TOKEN_COMMAND`, run once at the first call | Runs the command again | After Entra ID sign-in, for example `az account get-access-token --scope api://dmplt-api/access_as_user --query accessToken -o tsv` |

Rules:

- On a `401`, the client calls `renew()` once and retries the request once. A second
  `401`, or `renew()` returning `None`, is a tool error telling the person how to
  sign in again for the configured provider.
- The command runs without a shell (`shlex.split`), with a 30 s timeout. Its trimmed
  `stdout` is the token. Only the exit code is logged, never its output.
- Today's access tokens live 15 minutes (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES`) and
  refresh tokens 7 days (`JWT_REFRESH_TOKEN_EXPIRE_DAYS`); without a refresh token
  the server fails mid-conversation. A refresh token sits in plain text in the
  client's config file. The setup guide says so, and that `POST /auth/logout`
  revokes it.
- When Entra ID sign-in ships, `/auth/refresh` answers `410`: `renew()` treats `410`
  like a failed refresh, and the error names `PLATFORM_AUTH=command`.
- No service account, no shared token, no new RBAC: a `DATA_CONSUMER` gets
  consumer answers, a `PLATFORM_ADMIN` admin answers.

### 7. Transport

**Phase 1, STDIO.** The client launches the server from a checkout of this repository:

```json
{
  "mcpServers": {
    "data-mesh": {
      "command": "uv",
      "args": ["run", "--extra", "mcp", "python", "-m", "backend.mcp"],
      "cwd": "/path/to/data-mesh-plt",
      "env": {
        "PLATFORM_API_URL": "https://<backend>.azurecontainerapps.io",
        "PLATFORM_WEB_URL": "https://<frontend>.azurestaticapps.net",
        "PLATFORM_AUTH": "token",
        "PLATFORM_TOKEN": "<access token>",
        "PLATFORM_REFRESH_TOKEN": "<refresh token>"
      }
    }
  }
}
```

Nothing but protocol frames may reach `stdout`: `backend/mcp/__main__.py` configures
`logging` to `stderr` before importing anything else.

**Phase 2, Streamable HTTP (deferred).** Recorded so the seam stays right:

- `MCPServer.streamable_http_app()` mounted at `/mcp` on the FastAPI app.
- Only after Entra ID sign-in: the platform API is then an OAuth resource server for
  Entra access tokens (`aud` = `dmplt-api`, `scp` = `access_as_user`). The `/mcp`
  endpoint validates tokens with the same validator, publishes Protected Resource
  Metadata (RFC 9728) naming the tenant's Entra issuer, and answers `401` with
  `WWW-Authenticate: Bearer resource_metadata=...`.
- Tools stay unchanged: `CatalogClient` gets `httpx.ASGITransport(app)` and forwards
  the caller's bearer in-process. The `/mcp` endpoint and the REST API are the same
  resource with the same audience, so this is not token passthrough to another
  service, and every router check still runs.
- Open work: Entra has no dynamic client registration, so each MCP client needs a
  pre-registered client id. Which clients support that decides whether phase 2 is
  worth building; there is no consumer STDIO cannot serve today.

### 8. Error Handling

Tool errors are tool results flagged `isError`, so the model can read them and
adapt. JSON-RPC errors are reserved for malformed requests and unsupported protocol
versions, which the SDK produces.

| Condition | Behaviour |
|---|---|
| Missing `PLATFORM_API_URL`, or the selected provider's variables | Exit at start with a message on `stderr`; the loop never starts |
| `401` | Renew once, retry once (above); then a "sign in again" error |
| `403` | Error with the API's `detail` (for a draft: "This contract is a draft. Only its domain and invited reviewers can read it."); no retry. The server adds nothing the API did not say |
| `404` | "Not found" error naming the id |
| `410` on `/auth/refresh` | As a failed refresh |
| `5xx`, network error, timeout | Error naming the failure; the model may retry |
| Invalid arguments (bad UUID, `tier` outside 1–4, `limit` over 100) | Rejected by the tool's `inputSchema` before the function runs |

Failures are never warn-only, unlike the GitHub integration: an empty answer would be
read as "nothing exists".

### 9. Configuration

Read from the process environment the MCP client supplies, by `backend/mcp/config.py`,
never from `backend/infra/config.py`:

| Variable | Required | Purpose |
|---|---|---|
| `PLATFORM_API_URL` | Yes | Base URL of the backend, without `/api/v1` |
| `PLATFORM_WEB_URL` | No | Base URL of the frontend, for `web_url` |
| `PLATFORM_AUTH` | No | `token` (default) or `command` |
| `PLATFORM_TOKEN` | With `token` | Access token |
| `PLATFORM_REFRESH_TOKEN` | No | Enables renewal with `token` |
| `PLATFORM_TOKEN_COMMAND` | With `command` | Command that prints an access token |
| `PLATFORM_TIMEOUT_SECONDS` | No | `httpx` timeout, default `15` |
| `MCP_LOG_LEVEL` | No | `stderr` log level, default `WARNING` |

**Dependency:** `mcp==2.3.0` (or the newest 2.x when planned) in a new `mcp` group
under `[project.optional-dependencies]`, so the platform install and the backend
image are unaffected. SDK 2.x brings `mcp-types`, `httpx2`, `starlette`, `uvicorn`
and `pyjwt[crypto]`; see [Risks](#risks-to-verify-first).

### 10. Logging

- `stderr` only, configured before any other import.
- A filter redacts `Authorization` values and anything token-shaped
  (`eyJ...` JWTs) in every record.
- Request lines log method, path and status, never bodies; nothing from `/auth/*`
  beyond the status.

---

## Validation

All unit tests, no network, `httpx.MockTransport` as in `test_github_client.py`.

- **`CatalogClient`:** each method's path and `Authorization` header; `401` then
  renew then retry exactly once; a second `401` raises; no renewal without a refresh
  token; `403`, `404`, `410` and `5xx` map to distinct errors; the `403` error keeps
  the API's `detail`.
- **Token providers:** `token` renewal body and response; `command` runs without a
  shell, honours the timeout, logs no output, and re-runs on `renew()`.
- **Tools and projections** (stubbed client): every filter alone and combined;
  `query` fields and case; UUID `query`; stable order and paging; `limit` cap;
  `find_contract_usage` splits by role and returns empty lists, not an error;
  `get_contract_yaml` with and without `version` returns the body verbatim;
  `get_product` keeps `context` on the product and on every output port; `web_url`
  present only with `PLATFORM_WEB_URL`; client errors propagate, never become `[]`.
- **API shape:** the projections run on fixtures built from the API's own Pydantic
  models (`DataContractResponseModel`, `DataProductResponseModel`,
  `PortUsageResponseModel`, `DomainWithMembersResponse`,
  `ContractVersionResponseModel`), so a renamed or removed field fails here and not
  in front of an agent. This is the test that would have caught `data_contracts_id`.
- **Server, through the SDK's in-process `Client`:** nine tools in a stable order
  across calls; non-empty descriptions and valid schemas; read-only annotations on
  every tool; every resource and template resolves; cache hints on every cacheable
  method; tool errors come back as `isError` results.
- **Reference drift:** as in [Resources](#4-resources).
- **Hygiene:** importing `backend.mcp.server` attaches no `stdout` handler; the
  redacting filter removes bearer values; `backend/mcp/` imports nothing from
  `backend.infra`, `backend.interface` or `backend.use_cases`.
- **Live, once, by hand:** Claude Code with the STDIO config above against the
  deployed API, as a consumer and as a steward: search, a draft the consumer cannot
  read (`403` message), usage, versions, ODPS, and each prompt.

---

## Component Touch List

```
backend/mcp/                        # new package
├── __init__.py
├── __main__.py                     # stderr logging first, then server.run()
├── server.py                       # MCPServer registration, cache hints, errors
├── tools.py                        # 9 pure async tool functions
├── projections.py                  # pure API-JSON -> tool-output functions
├── client.py                       # CatalogClient (httpx)
├── auth.py                         # TokenProvider: token, command
├── config.py                       # env for the MCP process only
├── descriptions.py                 # tool, resource and prompt texts
├── prompts.py                      # 4 prompt templates
└── reference/
    ├── tiers.md
    ├── evolution-policy.md
    └── contract-lifecycle.md

tests/unit/mcp/                     # new
├── test_client.py
├── test_auth.py
├── test_tools.py
├── test_projections_match_api.py
├── test_server.py
├── test_reference_drift.py
└── test_hygiene.py

pyproject.toml, uv.lock             # [project.optional-dependencies] mcp
docs/mcp-server.md                  # setup, tokens, client configs, troubleshooting
```

No migration. No change to routers, use cases, repositories, entities or the
frontend.

---

## Plans

Execution order; a later plan may assume the earlier ones shipped.

### MCP Plan 1 — STDIO server

Everything above with `PLATFORM_AUTH=token`: package, client, `token` provider, nine
tools, resources, four prompts, tests, `docs/mcp-server.md`, the `mcp` extra. Needs
nothing else first.

### MCP Plan 2 — `command` provider for Entra ID

The `command` provider, the `410` handling and the guide's Entra section. Ships after
Entra ID sign-in release 1. If Decision 2 picks the Azure CLI, the pre-authorization
of the Azure CLI client on `dmplt-api` is Terraform in `modules/identities`, in this
plan or in the Entra plan.

### MCP Plan 3 — Access tools (after PR #72 merges)

Read-only tools over the access requests API: `get_access_terms(product_id,
port_name)` (`GET /data-products/{id}/output-ports/{port}/access-terms`),
`get_product_access(product_id)` (`GET /data-products/{id}/access`) and
`list_my_access_requests(status?)` (`GET /access-requests`). The `use_product`
prompt then names the terms. Requesting, approving and revoking stay out.

### Phase 2 — Streamable HTTP

Its own design pass, after Entra ID sign-in and once there is a client that STDIO
cannot serve.

---

## Decisions for the Owner

1. **Plan 1 before Entra ID sign-in?** It needs a refresh token in the client config
   for up to 7 days. *Recommendation:* yes; the provider is small, and Plan 2
   replaces it.
2. **Entra path: Azure CLI or a dedicated public client?** The Azure CLI needs
   `dmplt-api` to pre-authorize it; a `dmplt-cli` public client (device code) needs a
   new app registration and MSAL with a token cache on disk. *Recommendation:* the
   Azure CLI: no new registration, and everyone provisioning the platform already
   uses `az`.
3. **Access tools (Plan 3) in scope?** *Recommendation:* yes, read-only, after PR #72.
4. **Reference resources in Portuguese** (verbatim README) or translated?
   *Recommendation:* verbatim; drift tests stay exact and models read Portuguese.

## Calls Made by the Designer

1. **Read-only.** A write tool lets an agent move a Tier 1 contract; the approval
   layers exist to make that a person's act. `draft_contract` and `web_url` keep most
   of the authoring value without a bypass.
2. **Through the API, not the database.** Unreachable from a laptop, and the API
   brings every rule for free.
3. **One SDK module.** SDK upgrades touch `server.py` only.
4. **Projections, not raw responses, for lists and products.** Fewer tokens; the raw
   documents stay one call away (`get_product_odps`, `get_contract`).
5. **`find_contract_usage` replaces `find_contract_implementations`.** It reads the
   API's usage endpoint instead of filtering every product.
6. **Pass the API's `403` detail through.** The API already decides what a refusal
   reveals; repeating it adds nothing, hiding it loses the reason.
7. **Literal reference files with drift tests**, not runtime reads of `README.md`,
   so the server works from any install and never reads the repository at runtime.
8. **Cache hints:** `public` only for content that is the same for every caller.

---

## Verified Facts (2026-12-15)

- **SDK releases (PyPI):** `2.0.0` on 2026-07-28, `2.1.0` on 2026-08-24, `2.2.0` on
  2026-09-07, `2.3.0` on 2026-10-02; the 1.x line continues (`1.30.0`). `2.3.0`
  requires Python `>=3.10`; the platform requires `>=3.12`.
- **Protocol versions in `mcp-types` 2.3.0:** handshake `2024-11-05`, `2025-03-26`,
  `2025-06-18`, `2025-11-25`; stateless `2026-07-28`, the newest.
- **Cacheable methods:** `server/discover`, `tools/list`, `prompts/list`,
  `resources/list`, `resources/templates/list`, `resources/read`; `cacheScope` is
  `public` or `private`; `MCPServer(cache_hints=...)` fills hints per method.
- **Logging:** `logging/setLevel` is defined only for the handshake revisions.
- **SDK surface:** `mcp.server.MCPServer` with `tool()`, `resource()`, `prompt()`
  (`title`, `description`, `annotations`, `structured_output`), `run("stdio")`,
  `streamable_http_app()`, `token_verifier` and `auth` settings for HTTP; the
  `mcp.client.Client` connects to an `MCPServer` in-process for tests.
- **Platform auth today:** `POST /auth/refresh` takes `{"refresh_token"}` and
  returns `{"access_token", "token_type"}`; defaults 15 minutes and 7 days.
- **Endpoints and rules:** as in [Endpoints Used](#2-endpoints-used), read from the
  routers and `backend/domain/contract_access.py` on `develop` at `bf85ee2`.

## Risks to Verify First

- **Dependency resolution.** `mcp==2.3.0` depends on `httpx2` (a separate
  distribution from `httpx`), `starlette` and `pyjwt[crypto]`. Check that
  `uv lock` resolves it next to `fastapi==0.137.2`, `starlette>=1.3.1` and
  `PyJWT>=2.13.0`; if not, pin the newest 2.x that does.
- **Clients in use.** Which versions of Claude Code, Claude Desktop and Cursor the
  team runs, and that each lists the tools, resources and prompts over the handshake
  or the stateless revision.
- **Windows.** The owner works on Windows: STDIO through `uv run` there, and the
  SDK's `pywin32` dependency on `win32`.
- **Entra (Plan 2).** That the tenant allows pre-authorizing the Azure CLI on
  `dmplt-api`, and that the token it returns has the `aud` and `scp` the Entra
  design validates.

## Repository Rules

Same as the other designs: branch from `develop`, PRs to `develop`, releases
squash-merge into `main`; `ruff check backend`; no Claude attribution in commits or
PR text.

## Left to the Builder

- Exact tool, resource and prompt wording, within the rules above.
- The `outputSchema` details.
- Whether `docs/mcp-server.md` is in Portuguese, like the README, or in English.
