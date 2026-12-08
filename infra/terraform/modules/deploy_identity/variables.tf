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
