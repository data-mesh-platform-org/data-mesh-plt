variable "platform_api_url" {
  type        = string
  description = "The platform API's public URL (repository variable PLATFORM_OIDC_AUDIENCE)."
}

variable "platform_token" {
  type        = string
  sensitive   = true
  description = "A GitHub Actions OIDC token of domain-identities.yml for the platform's audience; the platform answers the domain list only to that workflow."
}

variable "removable_domains" {
  type        = list(string)
  default     = []
  description = "Ids of the domains deleted in the platform whose principal and schemas hold nothing (removable.py). An id the platform does not list as deleted is ignored."
}

variable "databricks_account_id" {
  type        = string
  sensitive   = true
  description = "Databricks account id (repository variable DATABRICKS_ACCOUNT_ID)."
}

variable "tenant_id" {
  type        = string
  description = "Azure AD tenant of the Databricks account."
}

variable "github_owner_id" {
  type        = number
  default     = 359737315 # data-mesh-platform-org
  description = "Immutable id of the GitHub organization whose product repositories deploy as their domain."
}

variable "token_audience" {
  type        = string
  default     = "https://github.com/data-mesh-platform-org"
  description = "Audience the reusable workflows of dmplt-gh-workflows request (DATABRICKS_TOKEN_AUDIENCE)."
}

variable "domain_principals_group" {
  type        = string
  default     = "dmplt-domain-principals-dev"
  description = "Account group (data_plane) every domain principal takes its rights from."
}
