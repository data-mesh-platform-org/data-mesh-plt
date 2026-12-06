locals {
  platform = data.terraform_remote_state.platform.outputs
}

# The identity product repositories deploy to the dev catalog as, through
# GitHub OIDC (dmplt-gh-workflows v2). No secret anywhere.
module "deploy_identity_dev" {
  source               = "../modules/deploy_identity"
  display_name         = "dmplt-deploy-dev"
  workspace_numeric_id = local.platform.workspace_numeric_id
  github_org_id        = 359737315 # data-mesh-platform-org
  audiences            = ["https://github.com/data-mesh-platform-org"]

  providers = {
    databricks.account = databricks.account
  }
}

module "unity_catalog" {
  source               = "../modules/unity_catalog"
  location             = local.platform.location
  workspace_id         = local.platform.workspace_id
  workspace_numeric_id = local.platform.workspace_numeric_id
  access_connector_id  = local.platform.access_connector_id
  storage_account_name = local.platform.storage_account_name
  container_names      = local.platform.container_names
  catalog_owner        = local.platform.admin_client_id
  devops_principal     = local.platform.devops_client_id
  deploy_principals    = { dev = module.deploy_identity_dev.application_id }

  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.workspace
  }
}
