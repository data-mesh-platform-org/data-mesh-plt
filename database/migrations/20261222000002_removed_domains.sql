-- Each domain deleted in the platform. The identity workflow removes a domain's
-- Databricks principal only when its deletion is recorded here: a domain that is
-- merely missing from the platform's answer keeps its principal.
CREATE TABLE catalog.removed_domains (
    -- The deleted domain's id, which names its principal in Databricks.
    id         UUID PRIMARY KEY,
    name       TEXT NOT NULL,
    removed_by UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    removed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- What its principal still owned at the last run (["schema dev.risco_x"]); the
    -- principal stays until it owns nothing.
    holds      JSONB NOT NULL DEFAULT '[]',
    -- When its principal was gone; NULL until then.
    cleared_at TIMESTAMPTZ
);

GRANT SELECT, INSERT, UPDATE ON catalog.removed_domains TO app_user;

-- ROLLBACK (run manually if needed; the principals not cleared yet stay in Databricks):
-- DROP TABLE catalog.removed_domains;
