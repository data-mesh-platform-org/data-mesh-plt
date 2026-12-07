# The identity product repositories deploy their Databricks Asset Bundles as.
#
# Databricks-managed (no Entra application, no secret). A federation policy lets
# a GitHub Actions OIDC token from this organization's repositories (claim
# repository_owner_id) be exchanged for a Databricks token. The reusable
# workflows in dmplt-gh-workflows request the audience listed here. See
# docs/superpowers/specs/2026-12-05-product-scaffolds-design.md, section 12.
resource "databricks_service_principal" "deploy" {
  provider     = databricks.account
  display_name = var.display_name
}

resource "databricks_mws_permission_assignment" "workspace" {
  provider     = databricks.account
  workspace_id = var.workspace_numeric_id
  principal_id = databricks_service_principal.deploy.id
  permissions  = ["USER"]
}

resource "databricks_service_principal_federation_policy" "github_actions" {
  provider             = databricks.account
  service_principal_id = tonumber(databricks_service_principal.deploy.id)
  policy_id            = "github-actions"
  description          = "GitHub Actions of the organization's repositories"
  oidc_policy = {
    issuer        = "https://token.actions.githubusercontent.com"
    audiences     = var.audiences
    subject_claim = "repository_owner_id"
    subject       = tostring(var.github_org_id)
  }
}
