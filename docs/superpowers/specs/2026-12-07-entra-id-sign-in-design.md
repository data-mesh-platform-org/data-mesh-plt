# Signing In With Entra ID Design

**Date:** 2026-12-07
**Status:** Draft for the owner's review

## Why

The platform keeps its own accounts:
- an admin creates each user with a password, stored as a bcrypt hash;
- the backend issues its own JWTs (HS256, `JWT_SECRET_KEY`) and refresh tokens,
  stored in `iam.refresh_tokens`.

Databricks, where the data lives, knows people only through Entra ID.

That costs three things:

1. **Grants by email.** The access requests design
   (`2026-12-07-domain-identities-and-data-access-design.md`, B1) grants a person's
   Databricks principal. Today the only link between a platform user and a
   Databricks user is the email the admin typed. A typo or a different user
   principal name silently grants nobody.
2. **Passwords in the platform.** Hashes, a signing secret, refresh tokens,
   password changes: a second identity provider to secure, with no MFA and no
   conditional access.
3. **Not the project's focus.** The project exists to explore OIDC and federated
   identity. Its own sign-in is the one place that still does neither.

The owner approved making this a separate spec, released before Part B of the
access design.

## Goals

- People sign in with their Entra ID account (single tenant). MFA and conditional
  access come from Entra.
- The backend accepts **only Entra ID access tokens** issued for the platform's API.
  It issues no tokens and stores no passwords.
- Each platform user carries their immutable Entra object id (`oid`) and their user
  principal name (`upn`). Part B grants Databricks access to that name.
- Roles (`PLATFORM_ADMIN`, `DATA_OWNER`, `DATA_STEWARD`, `DATA_CONSUMER`) and domain
  memberships stay in the platform, managed on its pages as today.
- Existing users keep their roles, memberships and history: their first Entra
  sign-in links to their existing row.
- The app registrations are Terraform, at no cost (Entra ID Free).

## Non-goals

- **Roles from Entra** (app roles or groups mapped to platform roles). Roles stay
  in the platform.
- **Other tenants and social accounts.** People outside the tenant come in as Entra
  B2B guests.
- **Machine clients of the user API.** CI already calls `/internal` with GitHub
  OIDC (access design A4).
- **A local login for development.** Developers sign in with Entra on `localhost`
  too.

## Anti-goals

- **No account is merged by a guess.** Linking by email happens once per user, only
  when exactly one unlinked user has that email. Every later sign-in matches by
  `oid`.
- **No lockout.** The release that removes passwords ships only after every
  `PLATFORM_ADMIN` has linked their account. Fresh installs get their first admin
  from a bootstrap setting.
- **No tokens in local storage** beyond what MSAL keeps in session storage, its
  default for SPAs.

## Approaches

| Approach | Trade-off | Verdict |
|---|---|---|
| **SPA signs in with MSAL (authorization code + PKCE); the API validates Entra access tokens on every request** | Microsoft's standard for an SPA plus a protected API. No platform tokens, secret or refresh table; MSAL renews silently. Each request validates a JWT against Entra's cached keys | **Recommended** |
| SPA signs in with MSAL, then exchanges the Entra ID token for the platform's own JWT and refresh token | Smallest change to the backend. Keeps a signing secret and the refresh machinery, so a second token system remains | Rejected |
| Backend-for-frontend: the backend runs the code flow and holds tokens behind an httpOnly cookie | Recommended by the OAuth browser-apps BCP, with no tokens in the browser. Needs cross-site cookies between the Static Web App and the Container App (`SameSite=None`, CSRF protection); a larger change | Rejected for now; revisit if the frontend moves under the API's domain |

## Design

### 1. Entra app registrations (Terraform, `modules/identities`)

**`dmplt-api`:**
- exposes the delegated scope `access_as_user` under the identifier URI
  `api://dmplt-api`;
- `requested_access_token_version = 2`;
- single tenant.

**`dmplt-web`:**
- SPA platform;
- redirect URIs: the Static Web App's URL and `http://localhost:5173`;
- API permission to `dmplt-api/access_as_user`, granted for the tenant
  (`azuread_service_principal_delegated_permission_grant`), so users see no
  consent prompt.

**Outputs flow to the apps** through the existing `cd.yml` variables:
- tenant id;
- `dmplt-web` client id → frontend `VITE_ENTRA_CLIENT_ID`, `VITE_ENTRA_TENANT_ID`;
- `dmplt-api` client id and identifier URI → backend `ENTRA_TENANT_ID`,
  `ENTRA_API_AUDIENCE`.

None is a secret.

### 2. Backend

**Token validation** (`backend/interface/security.py`, replacing the HS256 path):
- PyJWT with `PyJWKClient` on the tenant's JWKS (`https://login.microsoftonline.com/<tenant>/discovery/v2.0/keys`), cached;
- `iss` = `https://login.microsoftonline.com/<tenant>/v2.0`;
- `aud` = the API's client id;
- `scp` contains `access_as_user`;
- `exp`, `nbf`;
- `tid` = the tenant.

**Current user** (`get_current_user`): looks up `iam.users` by `oid`. If none is
found, it runs the link step below once, then caches nothing between requests.

**Link or create on first sign-in** (`backend/use_cases/auth/sign_in.py`):
1. **A user with this `oid` exists:** that user. If their `upn` changed in Entra,
   update it.
2. **Else, exactly one user without an `oid`** has the email equal
   (case-insensitive) to the token's `preferred_username` or `email` claim: link
   them. Set `entra_oid` and `entra_upn`, and log the link.
3. **Else, create a user:**
   - role `DATA_CONSUMER`;
   - name from the `name` claim;
   - email from `email`, or else from `preferred_username`.

   Exception: if no `PLATFORM_ADMIN` exists and the `upn` equals the setting
   `BOOTSTRAP_ADMIN_UPN`, the role is `PLATFORM_ADMIN` (fresh installs).
4. **Two unlinked users share the email:** refuse with `409`, "Ask an admin to
   resolve duplicate accounts for <email>". No guess.

**Removed in the same release** (the endpoints answer `410` for one release, then
disappear):
- `POST /auth/login`, `/auth/refresh`, `/auth/logout`;
- `PATCH /users/{id}/password`;
- `POST /users` with a password.

**Users endpoints** (admin):
- **Pre-register:** `POST /users` takes `{ "upn", "name", "role" }`. It creates a
  user with `entra_upn` set and no `oid`, so roles and domains can be assigned
  before the first sign-in. Step 2 of the link step also matches `entra_upn`.
- **Removing a user** stays as today. The access design revokes their grants first
  (its B2).

**Settings:** `ENTRA_TENANT_ID`, `ENTRA_API_AUDIENCE`, `BOOTSTRAP_ADMIN_UPN`.
`JWT_SECRET_KEY` and its expiry settings are removed from code, `cd.yml` and the
Key Vault.

**Swagger UI** (`/docs`): OAuth2 authorization code with PKCE, using the
`dmplt-web` client id and the API scope, so the API stays explorable.

### 3. Data model

Migration 1, in the same release:

```sql
ALTER TABLE iam.users
    ADD COLUMN entra_oid UUID UNIQUE,
    ADD COLUMN entra_upn TEXT;
CREATE UNIQUE INDEX users_entra_upn ON iam.users (lower(entra_upn))
    WHERE entra_upn IS NOT NULL;
```

Migration 2, one release later, once every active user has linked:

```sql
ALTER TABLE iam.users DROP COLUMN password_hash;
DROP TABLE iam.refresh_tokens;
```

Each migration has its rollback in comments, and `atlas.sum` is regenerated.

### 4. Frontend

- **Libraries:** `@azure/msal-browser` and `@azure/msal-react`, with the cache in
  session storage.
- **`AuthContext` becomes MSAL-backed.** `user` comes from `GET /users/me`, called
  after sign-in. `login` is `loginRedirect`, and `logout` is `logoutRedirect`.
- **`lib/api.ts`** gets the bearer from `acquireTokenSilent` for the API scope. It
  falls back to `acquireTokenRedirect` when interaction is required. A `401` sends
  the user to sign in.
- **Login page:** one button, "Sign in with Microsoft", plus the message from a
  `409` link refusal when there is one.
- **Profile page:** the password section goes. It shows the account's UPN and "Signed
  in with Microsoft Entra ID".
- **Users page:** "Add user" asks for UPN, name and role (pre-register). The
  password fields go. Each user shows "Linked" or "Not signed in yet".
- Each changed component keeps or gains its tests (MSAL mocked).

### 5. The Databricks principal

`databricks_principal(user)` (used by the access design, B1) returns `entra_upn`.
It falls back to the email only for users never linked.

Guests are B2B users whose UPN contains `#EXT#`. For them it returns the name
Databricks shows for them, to be verified (Risks).

## Failure Modes

| Failure | Handling |
|---|---|
| Entra unreachable at sign-in | Microsoft's page shows the error; the platform shows nothing broken |
| JWKS fetch fails | Cached keys keep working; with none cached, `503` "Sign-in is unavailable" |
| Token for another audience or tenant | `401` |
| Duplicate unlinked emails | `409` with the message above; an admin merges or deletes one |
| A user's UPN changes in Entra | Updated on their next sign-in; the next reconcile moves their grants (access design, B5) |

## Rollout

1. Terraform: the two app registrations and the delegated grant. Then the
   variables in `cd.yml`.
2. **Release 1:** Entra sign-in, link step, migration 1, password endpoints
   answering `410`, new Users/Profile/Login pages.
3. **The owner signs in:** the existing admin account links by email. Check every
   `PLATFORM_ADMIN` shows "Linked".
4. **Release 2:**
   - migration 2;
   - the `410` endpoints removed;
   - `JWT_SECRET_KEY` deleted from the Key Vault and `cd.yml`.

## Validation

- **Backend unit tests.** The token validator, against a test key pair and a fake
  JWKS:
  - issuer, audience, scope, tenant, expiry;
  - an unknown key id.

  The link step, table-driven:
  - linked;
  - link by email;
  - link by pre-registered UPN;
  - create;
  - bootstrap admin;
  - duplicate refusal;
  - UPN change.

  The removed endpoints answer `410`.
- **Migration test** on Docker Postgres.
- **Frontend:** `npm test`, `npm run lint`, `npm run build`, with MSAL mocked.
- **Live:**
  1. Sign in as the owner; the account links.
  2. A new tenant user signs in and becomes a consumer.
  3. Pre-register a user, who links on first sign-in.
  4. A token for another app is refused.
  5. Swagger "Authorize" works.

## Calls Made by the Designer

1. MSAL in the SPA, with the API validating Entra tokens directly (approach 1).
2. Single tenant; outsiders as B2B guests.
3. Roles stay in the platform. Entra proves who someone is, not what they may do.
4. Just-in-time creation as `DATA_CONSUMER` for unknown tenant users, who can only
   read published contracts. Pre-registration lets admins prepare roles before the
   first sign-in.
5. Linking by email happens once and only with one unambiguous match.
6. Passwords go in two releases, so nobody is locked out.
7. No local login for development: `localhost` is a redirect URI of `dmplt-web`.

## Risks to Verify First

- The Databricks `user_name` of a B2B guest in Azure Databricks (UPN with `#EXT#`
  or their email).
- `azuread` provider support for the tenant-wide delegated grant without an admin
  consent click, with the Terraform identity's directory permissions.
- MSAL's redirect flow on the Static Web App, including deep links after sign-in.

## Repository Rules

Same as the access design: branch from `develop`, PRs to `develop`,
`ruff check backend`, SQL migrations with `atlas.sum`, everything in Terraform, no
Claude attribution.

## Left to the Builder

- Module layout of the MSAL setup in the frontend.
- The wording of the Login, Profile and Users texts.
- The JWKS cache lifetime.
