output "application_id" {
  description = "Client id the workflows authenticate as (organization variable DATABRICKS_DEV_CLIENT_ID)."
  value       = databricks_service_principal.deploy.application_id
}
