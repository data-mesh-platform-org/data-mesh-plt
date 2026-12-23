"""The catalog as the migrations before the ODPS ports migration
(20261124000001_odps_ports_status_domain.sql) leave it, for tests that run the
later migrations and the SQL written against them on a throwaway Postgres.

Only the tables and constraints those migrations touch are built. Callers run inside a
transaction they roll back, as the other migration tests do.
"""

import os
from pathlib import Path

import pytest

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_database = pytest.mark.skipif(
    not DATABASE_URL, reason="TEST_DATABASE_URL is not set"
)

MIGRATIONS = Path(__file__).parents[2] / "database/migrations"
PLAN_1_SQL = MIGRATIONS / "20261124000001_odps_ports_status_domain.sql"
PLAN_2_SQL = MIGRATIONS / "20261124000002_odps_product_metadata.sql"
IMPLEMENTATION_SQL = MIGRATIONS / "20261205000001_data_products_implementation.sql"
DOMAIN_IDENTITY_SQL = MIGRATIONS / "20261207000001_domain_identity.sql"
ACCESS_REQUESTS_SQL = MIGRATIONS / "20261208000001_access_requests.sql"
PUBLISHED_VERSIONS_SQL = MIGRATIONS / "20261222000001_published_contract_versions.sql"
REMOVED_DOMAINS_SQL = MIGRATIONS / "20261222000002_removed_domains.sql"
DOMAIN_ROLES_SQL = MIGRATIONS / "20261223000001_domain_roles.sql"
DOMAIN_SCHEMAS_SQL = MIGRATIONS / "20261223000002_domain_schema_names.sql"
_HISTORY_SQL = MIGRATIONS / "20261101000005_contract_versions.sql"

BASE_DDL = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'admin') THEN
        CREATE ROLE admin;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
        CREATE ROLE app_user;
    END IF;
END $$;
CREATE SCHEMA catalog;
CREATE SCHEMA platform;
ALTER DEFAULT PRIVILEGES IN SCHEMA catalog GRANT ALL ON TABLES TO admin, app_user;

CREATE TABLE catalog.domains (
    id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE catalog.data_contracts (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title         TEXT  NOT NULL DEFAULT '',
    version       TEXT  NOT NULL DEFAULT '1.0.0',
    owner         TEXT  NOT NULL DEFAULT '',
    domain_id     UUID  NOT NULL REFERENCES catalog.domains(id) ON DELETE RESTRICT,
    tier          INT   NOT NULL DEFAULT 4,
    status        TEXT  NOT NULL DEFAULT 'draft'
                  CONSTRAINT chk_dc_status
                  CHECK (status IN ('draft', 'in_review', 'active', 'deprecated')),
    models        JSONB NOT NULL DEFAULT '{"fields":[]}',
    servicelevels JSONB NOT NULL DEFAULT '{"properties": []}',
    description   JSONB NOT NULL DEFAULT '{"purpose":"","usage":"","limitations":""}',
    team_members  JSONB NOT NULL DEFAULT '[]',
    support       JSONB NOT NULL DEFAULT '[]',
    servers       JSONB NOT NULL DEFAULT '[]',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE catalog.data_products (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name              TEXT NOT NULL,
    description       TEXT NOT NULL,
    data_contracts_id UUID NOT NULL,
    repo_url          TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (data_contracts_id)
        REFERENCES catalog.data_contracts(id) ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE platform.control_port_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    action_url TEXT NOT NULL
);
CREATE TABLE platform.control_ports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    control_port_type_id UUID NOT NULL REFERENCES platform.control_port_types(id),
    data_products_id UUID NOT NULL REFERENCES catalog.data_products(id) ON DELETE CASCADE
);

CREATE TYPE platform.port_role_type AS ENUM ('INPUT', 'OUTPUT', 'INTERNAL');
CREATE TYPE platform.binding_status AS ENUM ('ACTIVE', 'DISABLED');
CREATE TABLE platform.data_ports_type (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    type TEXT NOT NULL,
    connection_ref TEXT NOT NULL,
    schema_ref TEXT NOT NULL
);
CREATE TABLE platform.data_ports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    port_role platform.port_role_type NOT NULL,
    data_ports_type_id UUID NOT NULL REFERENCES platform.data_ports_type(id)
);
CREATE TABLE platform.product_port_binding (
    data_products_id UUID NOT NULL REFERENCES catalog.data_products(id),
    data_ports_id UUID NOT NULL REFERENCES platform.data_ports(id),
    status platform.binding_status NOT NULL,
    PRIMARY KEY (data_products_id, data_ports_id)
);
"""


async def before_plan_1(conn) -> None:
    """The schema as it stands just before 20261124000001_odps_ports_status_domain.sql."""
    await conn.execute(BASE_DDL)
    await conn.execute(_HISTORY_SQL.read_text(encoding="utf-8"))


async def run_plan_1(conn) -> None:
    await conn.execute(PLAN_1_SQL.read_text(encoding="utf-8"))


async def run_plan_2(conn) -> None:
    await conn.execute(PLAN_2_SQL.read_text(encoding="utf-8"))


async def run_implementation(conn) -> None:
    await conn.execute(IMPLEMENTATION_SQL.read_text(encoding="utf-8"))


async def run_domain_identity(conn) -> None:
    await conn.execute(DOMAIN_IDENTITY_SQL.read_text(encoding="utf-8"))


async def run_published_versions(conn) -> None:
    await conn.execute(PUBLISHED_VERSIONS_SQL.read_text(encoding="utf-8"))


async def migrated(conn) -> None:
    """The schema the code reads today: the ODPS migrations, the product's
    implementation column, the domain's Databricks identity, then the published
    contract versions."""
    await before_plan_1(conn)
    await run_plan_1(conn)
    await run_plan_2(conn)
    await run_implementation(conn)
    await run_domain_identity(conn)
    await run_published_versions(conn)


# The people tables, as the earlier migrations leave them. `migrated` leaves them
# out: the tests that need users build their own.
PEOPLE_DDL = """
CREATE SCHEMA iam;
CREATE TABLE iam.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    password_hash TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'DATA_CONSUMER'
        CONSTRAINT users_role_check CHECK (
            role IN ('PLATFORM_ADMIN', 'DATA_OWNER', 'DATA_STEWARD', 'DATA_CONSUMER')
        )
);
ALTER TABLE catalog.domains
    ADD COLUMN description TEXT NOT NULL DEFAULT '',
    ADD COLUMN owner_id UUID REFERENCES iam.users(id) ON DELETE SET NULL,
    ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE TABLE catalog.domain_members (
    domain_id UUID NOT NULL REFERENCES catalog.domains(id) ON DELETE CASCADE,
    user_id   UUID NOT NULL REFERENCES iam.users(id) ON DELETE CASCADE,
    role      TEXT NOT NULL DEFAULT 'member'
        CONSTRAINT chk_domain_member_role CHECK (role IN ('maintainer', 'member')),
    PRIMARY KEY (domain_id, user_id)
);
"""


async def before_domain_roles(conn) -> None:
    """The schema as it stands just before 20261223000001_domain_roles.sql."""
    await migrated(conn)
    await conn.execute(PEOPLE_DDL)


async def run_domain_roles(conn) -> None:
    await conn.execute(DOMAIN_ROLES_SQL.read_text(encoding="utf-8"))


async def run_access_requests(conn) -> None:
    await conn.execute(ACCESS_REQUESTS_SQL.read_text(encoding="utf-8"))


async def run_removed_domains(conn) -> None:
    await conn.execute(REMOVED_DOMAINS_SQL.read_text(encoding="utf-8"))


async def with_people(conn) -> None:
    """`migrated`, plus the users and the domain members, each with their role in the
    domain."""
    await before_domain_roles(conn)
    await run_domain_roles(conn)


async def run_domain_schemas(conn) -> None:
    await conn.execute(DOMAIN_SCHEMAS_SQL.read_text(encoding="utf-8"))


async def with_domains(conn) -> None:
    """The schema the domain repository reads: `with_people`, then the record of the
    deleted domains and the name of each domain's schemas."""
    await with_people(conn)
    await run_removed_domains(conn)
    await run_domain_schemas(conn)


async def with_access_requests(conn) -> None:
    """The schema the access requests code reads: `with_people`, then the access
    requests migration."""
    await with_people(conn)
    await run_access_requests(conn)
