output "catalog_names" { value = module.unity_catalog.catalog_names }
output "metastore_id" { value = module.unity_catalog.metastore_id }
output "deploy_dev_client_id" {
  description = "Application id of dmplt-deploy-dev; the github_org stack publishes it as DATABRICKS_DEV_CLIENT_ID."
  value       = module.deploy_identity_dev.application_id
}
output "domain_principals_group_id" {
  description = "Account id of dmplt-domain-principals-dev; the domain_identities stack adds each domain principal to it."
  value       = databricks_group.domain_principals_dev.id
}
output "databricks_account_id" {
  description = "Account id the domain_identities workflow targets; the github_org stack publishes it as DATABRICKS_ACCOUNT_ID."
  value       = var.databricks_account_id
  sensitive   = true
}
