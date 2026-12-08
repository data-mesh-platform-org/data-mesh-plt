# Job clusters of product bundles (the Scala template) go through this policy:
# product principals may create clusters only through it (CAN_USE), and the
# policy bounds what each run can cost. It moved here from the deploy_identity
# module so that every domain principal reaches it through one group.
locals {
  cluster_policy_name    = "dmplt-product-jobs" # the product templates look it up by name
  cluster_spark_versions = ["17.3.x-scala2.13"]
  cluster_node_types     = ["Standard_D4ads_v5"] # the first is the default
  cluster_max_workers    = 2
}

resource "databricks_cluster_policy" "product_jobs" {
  provider = databricks.workspace
  name     = local.cluster_policy_name
  definition = jsonencode({
    cluster_type       = { type = "fixed", value = "job" }
    spark_version      = { type = "allowlist", values = local.cluster_spark_versions }
    node_type_id       = { type = "allowlist", values = local.cluster_node_types, defaultValue = local.cluster_node_types[0] }
    num_workers        = { type = "range", minValue = 0, maxValue = local.cluster_max_workers, defaultValue = 1 }
    data_security_mode = { type = "fixed", value = "SINGLE_USER" }
  })
}

# Authoritative: every principal that may use the policy is listed here.
resource "databricks_permissions" "product_jobs_policy" {
  provider          = databricks.workspace
  cluster_policy_id = databricks_cluster_policy.product_jobs.id

  access_control {
    group_name       = databricks_group.domain_principals_dev.display_name
    permission_level = "CAN_USE"
  }

  # Until dmplt-deploy-dev is retired, once every product deploys as its domain.
  access_control {
    service_principal_name = module.deploy_identity_dev.application_id
    permission_level       = "CAN_USE"
  }

  depends_on = [
    module.deploy_identity_dev,
    databricks_mws_permission_assignment.domain_principals_dev,
  ]
}

moved {
  from = module.deploy_identity_dev.databricks_cluster_policy.product_jobs
  to   = databricks_cluster_policy.product_jobs
}

moved {
  from = module.deploy_identity_dev.databricks_permissions.product_jobs_policy
  to   = databricks_permissions.product_jobs_policy
}
