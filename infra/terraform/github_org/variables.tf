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
  default     = "v2.0.0"
  description = "Tag of dmplt-tech-scaffolds the platform renders product repositories from."
}
