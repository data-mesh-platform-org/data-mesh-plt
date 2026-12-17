-- =============================================================================
-- Access requests: a person or a domain asks to read an output port, the
-- producing domain's Data Owner decides for a limited time, and the platform
-- keeps Unity Catalog in step with the approved requests.
-- Atlas manages the transaction; do NOT add explicit BEGIN/COMMIT here.
-- =============================================================================

CREATE TABLE catalog.access_requests (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id        UUID NOT NULL REFERENCES catalog.data_products(id) ON DELETE CASCADE,
    port_name         TEXT NOT NULL,
    contract_id       UUID NOT NULL,
    role              TEXT NOT NULL DEFAULT 'read',
    -- The cascades are a fallback: deleting a user or a domain revokes its
    -- requests first, so Unity Catalog loses the grant before the row goes.
    grantee_user_id   UUID REFERENCES iam.users(id) ON DELETE CASCADE,
    grantee_domain_id UUID REFERENCES catalog.domains(id) ON DELETE CASCADE,
    status            TEXT NOT NULL CHECK (status IN
                        ('pending', 'approved', 'rejected', 'cancelled', 'revoked', 'expired')),
    reason            TEXT NOT NULL DEFAULT '',
    decision_note     TEXT NOT NULL DEFAULT '',
    -- The contract version whose terms of use were accepted; the text itself is
    -- in that version's immutable history.
    terms_version     TEXT,
    terms_accepted_at TIMESTAMPTZ,
    -- NULL: no expiry (Platform Admins only).
    expires_at        TIMESTAMPTZ,
    renews_id         UUID REFERENCES catalog.access_requests(id) ON DELETE SET NULL,
    requested_by      UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    decided_by        UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at        TIMESTAMPTZ,
    CHECK ((grantee_user_id IS NULL) <> (grantee_domain_id IS NULL))
);
-- One pending and one approved request per grantee and port: a renewal is
-- pending while the access it renews is still approved.
CREATE UNIQUE INDEX access_requests_live
    ON catalog.access_requests (product_id, port_name, status,
        COALESCE(grantee_user_id, grantee_domain_id))
    WHERE status IN ('pending', 'approved');
CREATE INDEX idx_access_requests_status ON catalog.access_requests (status);
CREATE INDEX idx_access_requests_grantee_user ON catalog.access_requests (grantee_user_id);
CREATE INDEX idx_access_requests_grantee_domain ON catalog.access_requests (grantee_domain_id);

-- What the last reconcile found for each principal and table. Keyed by principal,
-- not by request: one row says whether that principal reads that table, whatever
-- granted it (a request or membership of the producing domain).
CREATE TABLE catalog.access_grant_state (
    product_id  UUID NOT NULL REFERENCES catalog.data_products(id) ON DELETE CASCADE,
    port_name   TEXT NOT NULL,
    environment TEXT NOT NULL,
    securable   TEXT NOT NULL,
    principal   TEXT NOT NULL,
    result      TEXT NOT NULL CHECK (result IN
                  ('applied', 'waiting_for_table', 'no_databricks_principal', 'error')),
    detail      TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, port_name, environment, securable, principal)
);

-- One row per full reconcile pass or dry run, for the admin page.
CREATE TABLE catalog.access_reconcile_runs (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    dry_run     BOOLEAN NOT NULL,
    forced      BOOLEAN NOT NULL,
    stopped     BOOLEAN NOT NULL,
    stop_reason TEXT NOT NULL DEFAULT '',
    added       INT NOT NULL,
    removed     INT NOT NULL,
    waiting     INT NOT NULL,
    errors      INT NOT NULL,
    -- Product id to the grants on its tables whose principal the platform does
    -- not manage: [{securable, principal, privilege}].
    unmanaged   JSONB NOT NULL DEFAULT '{}'
);

GRANT SELECT, INSERT, UPDATE, DELETE
    ON catalog.access_requests, catalog.access_grant_state, catalog.access_reconcile_runs
    TO app_user;

-- Grants already applied in Unity Catalog outlive a rollback; remove them there.
-- ROLLBACK (run manually if needed):
-- DROP TABLE catalog.access_reconcile_runs, catalog.access_grant_state, catalog.access_requests;
