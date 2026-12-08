variable "github_org" {
  type        = string
  default     = "data-mesh-platform-org"
  description = "GitHub organization that holds the platform and its product repositories."
}

variable "platform_repository" {
  type        = string
  default     = "data-mesh-plt"
  description = "The platform's repository; cd.yml passes its variables to the backend."
}

variable "scaffolds_ref" {
  type        = string
  description = <<-EOT
    Commit SHA of dmplt-tech-scaffolds the platform renders product repositories
    from (e.g. the commit of tag v2.0.0: git rev-parse v2.0.0^{commit}). A SHA,
    not a tag: the templates and their hooks run inside the backend, and a tag
    can be moved, while rulesets that would lock it need a paid plan for private
    repositories. A new scaffold version is a reviewed change of this value.
  EOT
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.scaffolds_ref))
    error_message = "scaffolds_ref must be a full 40-character commit SHA."
  }
}

variable "identity_reviewer" {
  type        = string
  default     = "GuhBrando"
  description = "GitHub login that approves changes to existing domain principals (environment domain-identities-review)."
}
