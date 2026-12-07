-- The scaffold a data product's repository was created from: language, engine,
-- template and the dmplt-tech-scaffolds tag. Platform-only (never in the ODPS
-- export); NULL until the product's repository is scaffolded.
ALTER TABLE catalog.data_products ADD COLUMN implementation JSONB NULL;
