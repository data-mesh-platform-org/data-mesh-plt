import os

from dotenv import load_dotenv

load_dotenv()

DB_USER = os.getenv("DB_USER", "admin")
DB_PASSWORD = os.getenv("ADMIN_PASSWORD")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "data_mesh_plt")
DB_SSL_MODE = os.getenv("DB_SSL_MODE", "require")

_raw_cors = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
CORS_ORIGINS = [o.strip() for o in _raw_cors.split(",") if o.strip()]

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "15")
)
JWT_REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("JWT_REFRESH_TOKEN_EXPIRE_DAYS", "7"))

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "GuhBrando/dmplt-data-contract")

# GitHub App (preferred over GITHUB_TOKEN once all three are set). The App's
# private key stays in Azure Key Vault; only its versionless key identifier is
# configured here, e.g. https://dmplt-kv.vault.azure.net/keys/github-app
GITHUB_APP_CLIENT_ID = os.getenv("GITHUB_APP_CLIENT_ID", "")
GITHUB_APP_INSTALLATION_ID = os.getenv("GITHUB_APP_INSTALLATION_ID", "")
GITHUB_APP_KEY_VAULT_KEY_ID = os.getenv("GITHUB_APP_KEY_VAULT_KEY_ID", "")

# Product repositories are rendered from dmplt-tech-scaffolds at a pinned tag
# (cd.yml passes the repository variables; empty means the default).
SCAFFOLDS_REPO = (
    os.getenv("SCAFFOLDS_REPO") or "data-mesh-platform-org/dmplt-tech-scaffolds"
)
SCAFFOLDS_REF = os.getenv("SCAFFOLDS_REF") or "v2.0.0"
# Workspace URL written into every product's databricks.yml.
DATABRICKS_HOST = os.getenv("DATABRICKS_HOST", "")
# The backend's own identity, which is also its Databricks principal. Empty when
# running locally, where the developer's `az login` stands in for it.
AZURE_CLIENT_ID = os.getenv("AZURE_CLIENT_ID", "")
# Reusable workflows the products' CI callers point at.
CI_WORKFLOWS_REPO = "data-mesh-platform-org/dmplt-gh-workflows"

# The platform as an OIDC relying party for its own workflows (domain-identities.yml):
# the audience they request (the API's public URL) and data-mesh-plt's numeric id
# and name. Empty audience or id: the /internal endpoints answer 503.
PLATFORM_OIDC_AUDIENCE = os.getenv("PLATFORM_OIDC_AUDIENCE", "")
PLATFORM_REPOSITORY_ID = os.getenv("PLATFORM_REPOSITORY_ID", "")
PLATFORM_REPOSITORY = (
    os.getenv("PLATFORM_REPOSITORY") or "data-mesh-platform-org/data-mesh-plt"
)
# The workflow that creates each domain's Databricks principal, dispatched when a
# domain is created. The GitHub App needs Actions: write on that repository.
IDENTITY_WORKFLOW_REPO = os.getenv("IDENTITY_WORKFLOW_REPO") or PLATFORM_REPOSITORY
IDENTITY_WORKFLOW_FILE = os.getenv("IDENTITY_WORKFLOW_FILE") or "domain-identities.yml"

# A full access reconcile pass stops, applying nothing, when it would remove more
# than this share of the managed grants it found, or more than this many: a bug
# that empties the desired state must not revoke everyone. An admin reviews the
# dry run and forces it.
ACCESS_MAX_REMOVAL_RATIO = float(os.getenv("ACCESS_MAX_REMOVAL_RATIO") or "0.2")
ACCESS_MAX_REMOVALS = int(os.getenv("ACCESS_MAX_REMOVALS") or "50")
