# GitHub Actions variables the product scaffolds rollout needs, as code, so a new
# organization replicates them and nothing drifts. None is a secret.
#
# The App's Workflows permission is the one manual GitHub step: no provider
# manages a GitHub App's permissions (see ../README.md, section 5).

# The deploy identity every product repository authenticates as, through OIDC.
resource "github_actions_organization_variable" "databricks_dev_client_id" {
  variable_name = "DATABRICKS_DEV_CLIENT_ID"
  visibility    = "all"
  value         = data.terraform_remote_state.data_plane.outputs.deploy_dev_client_id
}

# Workspace URL the platform writes into every product's databricks.yml.
resource "github_actions_variable" "databricks_host" {
  repository    = var.platform_repository
  variable_name = "DATABRICKS_HOST"
  value         = data.terraform_remote_state.platform.outputs.workspace_url
}

# Scaffold version the platform renders.
resource "github_actions_variable" "scaffolds_ref" {
  repository    = var.platform_repository
  variable_name = "SCAFFOLDS_REF"
  value         = var.scaffolds_ref
}

# The Azure client id domain-identities.yml signs in as (dmplt-admin, through a
# federated credential on its environments; modules/identities). It is an account
# admin: a workspace-admin-only provisioner was not verified to be enough.
resource "github_actions_variable" "azure_identity_client_id" {
  repository    = var.platform_repository
  variable_name = "AZURE_IDENTITY_CLIENT_ID"
  value         = data.terraform_remote_state.platform.outputs.admin_client_id
}

# The platform verifies the OIDC tokens of its own workflows (backend/infra/
# github_oidc.py): the audience they request, and this repository's immutable id.
data "github_repository" "platform" {
  name = var.platform_repository
}

resource "github_actions_variable" "platform_oidc_audience" {
  repository    = var.platform_repository
  variable_name = "PLATFORM_OIDC_AUDIENCE"
  value         = data.terraform_remote_state.platform.outputs.backend_url
}

resource "github_actions_variable" "platform_repository_id" {
  repository    = var.platform_repository
  variable_name = "PLATFORM_REPOSITORY_ID"
  value         = tostring(data.github_repository.platform.repo_id)
}

# The Databricks account domain-identities.yml creates the domain principals in.
resource "github_actions_variable" "databricks_account_id" {
  repository    = var.platform_repository
  variable_name = "DATABRICKS_ACCOUNT_ID"
  value         = data.terraform_remote_state.data_plane.outputs.databricks_account_id
}

# The backend's managed identity: cd.yml passes it as AZURE_CLIENT_ID, so the
# Azure SDK signs in as it (Key Vault signing, Databricks). Set by hand before this
# stack existed, hence the import.
import {
  to = github_actions_variable.backend_identity_client_id
  id = "${var.platform_repository}:BACKEND_IDENTITY_CLIENT_ID"
}

resource "github_actions_variable" "backend_identity_client_id" {
  repository    = var.platform_repository
  variable_name = "BACKEND_IDENTITY_CLIENT_ID"
  value         = data.terraform_remote_state.platform.outputs.backend_identity_client_id
}
