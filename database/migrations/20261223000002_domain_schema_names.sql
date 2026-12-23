-- =============================================================================
-- The domain's part of its schema names in Unity Catalog: schema_name 'riscos'
-- gives b_riscos, s_riscos and g_riscos. Set when the domain is created and kept
-- when it is renamed: contracts, jobs and consumers name those schemas, and
-- another name would be another schema.
-- The API sets it, so the previous version of the code cannot create a domain
-- after this runs. Everything else it does still works.
-- Atlas manages the transaction; do NOT add explicit BEGIN/COMMIT here.
-- =============================================================================

ALTER TABLE catalog.domains ADD COLUMN schema_name TEXT;

-- What backend.domain.naming.snake gives for each name.
UPDATE catalog.domains
SET schema_name = trim(BOTH '_' FROM regexp_replace(
    lower(regexp_replace(normalize(name, NFKD), '[̀-ͯ]', '', 'g')),
    '[^a-z0-9]+', '_', 'g'
));

-- Two domains with one name here would share their schemas. This stops on them:
-- rename one, then release again.
ALTER TABLE catalog.domains
    ALTER COLUMN schema_name SET NOT NULL,
    ADD CONSTRAINT domains_schema_name_key UNIQUE (schema_name),
    ADD CONSTRAINT chk_domain_schema_name
        CHECK (schema_name ~ '^[a-z0-9]+(_[a-z0-9]+)*$');

-- NULL for a domain deleted before this: it never had those schemas.
ALTER TABLE catalog.removed_domains ADD COLUMN schema_name TEXT;

-- =============================================================================
-- ROLLBACK (run manually if needed; the schemas stay in Databricks):
-- ALTER TABLE catalog.removed_domains DROP COLUMN schema_name;
-- ALTER TABLE catalog.domains DROP COLUMN schema_name;
