variable "databricks_account_id" {
  type        = string
  sensitive   = true
  description = "Databricks Account ID (from the Account Console)."
}

variable "reader_user_names" {
  type        = list(string)
  default     = []
  description = "Account users (user names, usually emails) who read every catalog, as members of dmplt-readers. Kept in terraform.tfvars, which is not committed."
}

variable "tenant_id" {
  type        = string
  description = "Azure AD tenant ID — used to authenticate the Databricks providers via Azure CLI."
}
