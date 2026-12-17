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
variable "domain_principals" {
  type        = map(string)
  default     = {}
  description = "Catalog key (dev/pre/pro) to the group whose members (the domain principals) create their products' schemas there."
}
variable "backend_principal" {
  type        = string
  default     = ""
  description = "Application id of the backend's managed identity; MANAGE on every catalog, to apply access grants. Empty: no grant."
}
variable "platform_url" {
  type        = string
  default     = ""
  description = "The platform's web address; Catalog Explorer's Request access sends people to its products. Empty: no destination."
}
