-- Each domain's Databricks identity: the client id the
-- identity workflow reports, per environment ({"dev": {"client_id": "..."}}), and
-- when the platform last asked for it. Both NULL until the first request.
ALTER TABLE catalog.domains
    ADD COLUMN databricks_identity JSONB NULL,
    ADD COLUMN identity_requested_at TIMESTAMPTZ NULL;

-- ROLLBACK (run manually if needed; the principals stay in Databricks):
-- ALTER TABLE catalog.domains DROP COLUMN databricks_identity, DROP COLUMN identity_requested_at;
