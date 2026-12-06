# Job clusters of product bundles (the Scala template) go through this policy:
# the deploy identity may create clusters only through it (CAN_USE), and the
# policy bounds what each run can cost.
resource "databricks_cluster_policy" "product_jobs" {
  provider = databricks.workspace
  name     = var.cluster_policy_name
  definition = jsonencode({
    cluster_type       = { type = "fixed", value = "job" }
    spark_version      = { type = "allowlist", values = var.cluster_spark_versions }
    node_type_id       = { type = "allowlist", values = var.cluster_node_types, defaultValue = var.cluster_node_types[0] }
    num_workers        = { type = "range", minValue = 0, maxValue = var.cluster_max_workers, defaultValue = 1 }
    data_security_mode = { type = "fixed", value = "SINGLE_USER" }
  })
}

resource "databricks_permissions" "product_jobs_policy" {
  provider          = databricks.workspace
  cluster_policy_id = databricks_cluster_policy.product_jobs.id

  access_control {
    service_principal_name = databricks_service_principal.deploy.application_id
    permission_level       = "CAN_USE"
  }

  depends_on = [databricks_mws_permission_assignment.workspace]
}
