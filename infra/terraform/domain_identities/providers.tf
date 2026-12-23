# Account-level Databricks, as whoever `az login` is: dmplt-admin in the workflow
# (azure/login through a federated credential, no secret), an account admin
# operator on a laptop.
provider "databricks" {
  alias           = "account"
  host            = "https://accounts.azuredatabricks.net"
  account_id      = var.databricks_account_id
  auth_type       = "azure-cli"
  azure_tenant_id = var.tenant_id
}

# The workspace, for the domains' schemas, as the same identity: dmplt-admin owns the
# catalogs, so it creates schemas in them and gives them to a principal.
provider "databricks" {
  alias           = "workspace"
  host            = local.platform.workspace_url
  auth_type       = "azure-cli"
  azure_tenant_id = var.tenant_id
}
