variable "display_name" {
  type        = string
  description = "Display name of the deploy service principal (e.g. dmplt-deploy-dev)."
}

variable "workspace_numeric_id" {
  type        = number
  description = "Numeric Databricks workspace id the principal is assigned to."
}

variable "github_org_id" {
  type        = number
  description = "Numeric id of the GitHub organization whose repositories may deploy (gh api orgs/<org> --jq .id). An id, not a name, so a renamed or recreated organization cannot reuse it."
}

variable "audiences" {
  type        = list(string)
  description = "Token audiences the policy accepts; the reusable workflows request https://github.com/<org> through DATABRICKS_TOKEN_AUDIENCE."
}

variable "cluster_policy_name" {
  type        = string
  default     = "dmplt-product-jobs"
  description = "Policy the product templates look up by name (Scala job clusters)."
}

variable "cluster_spark_versions" {
  type        = list(string)
  default     = ["17.3.x-scala2.13"]
  description = "Databricks Runtimes product job clusters may run."
}

variable "cluster_node_types" {
  type        = list(string)
  default     = ["Standard_D4ads_v5"]
  description = "Node types product job clusters may use; the first is the default."
}

variable "cluster_max_workers" {
  type        = number
  default     = 2
  description = "Most workers a product job cluster may have."
}
