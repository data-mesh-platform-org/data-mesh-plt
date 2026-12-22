-- =============================================================================
-- Which versions of a contract were published. The platform reads a port's tables
-- from the version it is pinned to, so a version must say whether anyone approved
-- it: a draft writes versions too, and the contract being published later says
-- nothing about the ones before.
-- Atlas manages the transaction; do NOT add explicit BEGIN/COMMIT here.
-- =============================================================================

ALTER TABLE catalog.contract_versions
    ADD COLUMN published BOOLEAN NOT NULL DEFAULT false;

-- A version not published yet follows its draft; from then on it never changes.
CREATE OR REPLACE FUNCTION catalog.reject_contract_version_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NOT OLD.published THEN
            RETURN NEW;
        END IF;
    ELSIF TG_OP = 'DELETE' THEN
        IF NOT EXISTS (
            SELECT 1 FROM catalog.data_contracts WHERE id = OLD.contract_id
        ) THEN
            RETURN OLD;
        END IF;
    END IF;
    RAISE EXCEPTION 'catalog.contract_versions rows are immutable (%)', TG_OP;
END $$;

-- The backend connects as admin on azure, which owns this table but gave its own
-- UPDATE away, and as app_user elsewhere. The backfill below needs it too.
GRANT UPDATE (yaml_content, published) ON catalog.contract_versions TO admin, app_user;

-- Every version of a published contract counts, so no port loses access here.
UPDATE catalog.contract_versions v
SET published = true
FROM catalog.data_contracts dc
WHERE dc.id = v.contract_id
  AND dc.status IN ('active', 'deprecated', 'retired');

-- =============================================================================
-- ROLLBACK (run manually if needed): restore the function of
-- 20261101000005_contract_versions.sql, then
-- REVOKE UPDATE (yaml_content, published) ON catalog.contract_versions FROM admin, app_user;
-- ALTER TABLE catalog.contract_versions DROP COLUMN published;
-- =============================================================================
