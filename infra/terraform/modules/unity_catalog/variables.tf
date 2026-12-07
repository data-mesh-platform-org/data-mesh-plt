variable "location" { type = string }
variable "workspace_id" { type = string }
variable "workspace_numeric_id" {
  type        = number
  description = "Numeric Databricks workspace id for metastore assignment."
}
variable "access_connector_id" { type = string }
variable "storage_account_name" { type = string }
variable "container_names" {
  type        = map(string)
  description = "Map of catalog key (dev/pre/pro) to container name."
}
variable "catalog_owner" {
  type        = string
  description = "Principal (application/client id of dmplt-admin) that owns the catalogs."
}
variable "readers_group" {
  type        = string
  description = "Account group whose members read every catalog (dmplt-readers)."
}
variable "deploy_principals" {
  type        = map(string)
  default     = {}
  description = "Catalog key (dev/pre/pro) to the application id of the principal products deploy as there."
}
variable "devops_principal" {
  type        = string
  description = "Principal (application/client id of dmplt-devops) granted automation privileges."
}
