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
    databricks.account   = databricks.account
    databricks.workspace = databricks.workspace
  }
}

# The people who read every catalog. Not "account users": that built-in group
# also holds every service principal, so the deploy identity, which any
# workflow of the organization can use, would read pre and pro.
resource "databricks_group" "readers" {
  provider     = databricks.account
  display_name = "dmplt-readers"
}

data "databricks_user" "readers" {
  provider  = databricks.account
  for_each  = toset(var.reader_user_names)
  user_name = each.value
}

resource "databricks_group_member" "readers" {
  provider  = databricks.account
  for_each  = data.databricks_user.readers
  group_id  = databricks_group.readers.id
  member_id = each.value.id
}

# Every domain principal (stack domain_identities) takes its rights from this
# group: the workspace, the cluster policy, and USE_CATALOG + CREATE_SCHEMA on dev.
# The catalog grants and policy permissions are authoritative resources here, so
# the other stack only adds memberships, which never conflict.
resource "databricks_group" "domain_principals_dev" {
  provider     = databricks.account
  display_name = "dmplt-domain-principals-dev"
}

resource "databricks_mws_permission_assignment" "domain_principals_dev" {
  provider     = databricks.account
  workspace_id = local.platform.workspace_numeric_id
  principal_id = databricks_group.domain_principals_dev.id
  permissions  = ["USER"]
}

# The backend's managed identity, as a Databricks principal. MANAGE on every
# catalog lets it apply approved access requests and transfer schema ownership
# through the Unity Catalog REST API, with no account-admin right.
resource "databricks_service_principal" "backend" {
  provider       = databricks.account
  application_id = local.platform.backend_identity_client_id
  display_name   = "dmplt-backend"
}

resource "databricks_mws_permission_assignment" "backend" {
  provider     = databricks.account
  workspace_id = local.platform.workspace_numeric_id
  principal_id = databricks_service_principal.backend.id
  permissions  = ["USER"]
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
  readers_group        = databricks_group.readers.display_name
  domain_principals    = { dev = databricks_group.domain_principals_dev.display_name }
  backend_principal    = databricks_service_principal.backend.application_id
  # Absent until the platform stack exports it: no destination meanwhile.
  platform_url = try(local.platform.frontend_url, "")

  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.workspace
  }
}
