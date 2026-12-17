# Account-level Databricks, as whoever `az login` is: dmplt-admin in the workflow
# (azure/login through a federated credential, no secret), an account admin
# operator on a laptop. Every resource here is an account object.
provider "databricks" {
  alias           = "account"
  host            = "https://accounts.azuredatabricks.net"
  account_id      = var.databricks_account_id
  auth_type       = "azure-cli"
  azure_tenant_id = var.tenant_id
}
