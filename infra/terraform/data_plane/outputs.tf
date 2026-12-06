output "catalog_names" { value = module.unity_catalog.catalog_names }
output "metastore_id" { value = module.unity_catalog.metastore_id }
output "deploy_dev_client_id" {
  description = "Application id of dmplt-deploy-dev; the github_org stack publishes it as DATABRICKS_DEV_CLIENT_ID."
  value       = module.deploy_identity_dev.application_id
}
