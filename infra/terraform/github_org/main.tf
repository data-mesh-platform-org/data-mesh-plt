# GitHub Actions variables the product scaffolds rollout needs, as code, so a new
# organization replicates them and nothing drifts. None is a secret. See
# docs/superpowers/specs/2026-12-05-product-scaffolds-design.md, section 12.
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
