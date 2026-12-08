# The domain travels in the GitHub Actions OIDC token of every product repository
# (spec 2026-12-07-domain-identities-and-data-access-design.md, A2):
#
#   sub = repository_owner_id:359737315:repo_property_dmplt_domain:<domain id>:environment:dev
#
# Each domain principal has one Databricks federation policy matching that sub
# (stack domain_identities). The platform sets the property on the repositories it
# creates and opts each one in to the organization template; no other repository
# is affected.

# The domain's id (a UUID, unchanged by renames). Only organization actors (the
# platform's App, organization owners) may set it: a repository admin cannot move
# their repository to another domain.
resource "github_organization_custom_properties" "dmplt_domain" {
  property_name      = "dmplt_domain"
  value_type         = "string"
  required           = false
  values_editable_by = "org_actors"
  description        = "Id of the platform domain the repository's product belongs to. Set by the platform."
}

# Adds the property to the organization's OIDC tokens as repo_property_dmplt_domain.
# The GitHub provider has no resource for it, so the REST endpoint is called with
# the operator's gh (same token: export GITHUB_TOKEN="$(gh auth token)"). It does
# not detect a manual removal: re-run with -replace to restore it.
resource "terraform_data" "dmplt_domain_claim" {
  input = {
    org      = var.github_org
    property = github_organization_custom_properties.dmplt_domain.property_name
  }
  triggers_replace = [var.github_org, github_organization_custom_properties.dmplt_domain.property_name]

  provisioner "local-exec" {
    interpreter = ["bash", "-c"]
    command     = <<-EOT
      set -euo pipefail
      path="orgs/${self.input.org}/actions/oidc/customization/properties/repo"
      if ! gh api "$path" --jq '.[].custom_property_name' | grep -qx "${self.input.property}"; then
        gh api -X POST "$path" -f custom_property_name="${self.input.property}" > /dev/null
      fi
    EOT
  }

  provisioner "local-exec" {
    when        = destroy
    interpreter = ["bash", "-c"]
    command     = "gh api -X DELETE 'orgs/${self.input.org}/actions/oidc/customization/properties/repo/${self.input.property}' || true"
  }
}

# Applies only to repositories that opt in (use_default = false); data-mesh-plt and
# repositories the platform did not create keep their default subject.
resource "github_actions_organization_oidc_subject_claim_customization_template" "this" {
  include_claim_keys = ["repository_owner_id", "repo_property_dmplt_domain", "environment"]

  depends_on = [terraform_data.dmplt_domain_claim]
}
