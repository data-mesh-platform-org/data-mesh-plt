# One Databricks service principal per platform domain, keyed by the domain's id,
# for the dev environment, and the domain's bronze, silver and gold schemas in every
# catalog. A product repository deploys as its domain's principal:
# the platform puts the domain's id in the repository's custom property dmplt_domain,
# GitHub puts it in the Actions OIDC subject, and each principal's federation policy
# accepts exactly that subject. No secret anywhere.
#
# Its rights come from a group, so it never writes the authoritative catalog grants
# or cluster policy permissions of data_plane.
#
# A domain leaves the stack only when the platform lists it as deleted and its
# principal and schemas hold nothing (removable.py). One that still holds something
# stays as it is. One that is just missing from the list would be destroyed here, and the
# workflow refuses that plan (plan_guard.py). prevent_destroy cannot tell these
# apart: it takes only a literal.

locals {
  platform = data.terraform_remote_state.platform.outputs
  domains = {
    for d in jsondecode(data.http.domains.response_body) : d.id => d
    # A platform that does not know deletions yet lists no `removed`.
    if !(try(d.removed, false) && contains(var.removable_domains, d.id))
  }

  # A catalog per environment (data_plane).
  catalogs = ["dev", "pre", "pro"]
  layers = {
    bronze = {
      prefix  = "b"
      comment = "Bronze: data and files as they arrived. For the domain only."
    }
    silver = {
      prefix  = "s"
      comment = "Silver: working tables of the domain's products. For the domain only."
    }
    gold = {
      prefix  = "g"
      comment = "Gold: the tables of the domain's data contracts. Read access is asked for in the platform."
    }
  }
  schemas = {
    for s in flatten([
      for id, d in local.domains : [
        for catalog in local.catalogs : [
          for layer, l in local.layers : {
            key     = "${id}/${catalog}/${layer}"
            domain  = id
            catalog = catalog
            name    = "${l.prefix}_${d.schema_name}"
            comment = l.comment
          }
        ]
      ]
      # Null for a domain deleted before domains had schemas; missing from a platform
      # that does not know them yet.
      if try(d.schema_name, null) != null
    ]) : s.key => s
  }
}

data "http" "domains" {
  url             = "${var.platform_api_url}/api/v1/internal/domains"
  request_headers = { Authorization = "Bearer ${var.platform_token}" }

  lifecycle {
    postcondition {
      condition     = self.status_code == 200
      error_message = "The platform did not list its domains (HTTP ${self.status_code}); nothing is planned."
    }
  }
}

data "databricks_group" "domain_principals" {
  provider     = databricks.account
  display_name = var.domain_principals_group
}

resource "databricks_service_principal" "domain" {
  provider     = databricks.account
  for_each     = local.domains
  display_name = "dmplt-${each.value.slug}-dev"
}

resource "databricks_service_principal_federation_policy" "domain" {
  provider             = databricks.account
  for_each             = local.domains
  service_principal_id = tonumber(databricks_service_principal.domain[each.key].id)
  policy_id            = "github-actions-dev"
  description          = "GitHub Actions of the domain's product repositories, environment dev"
  oidc_policy = {
    issuer        = "https://token.actions.githubusercontent.com"
    audiences     = [var.token_audience]
    subject_claim = "sub"
    subject       = "repository_owner_id:${var.github_owner_id}:repo_property_dmplt_domain:${each.key}:environment:dev"
  }
}

resource "databricks_group_member" "domain" {
  provider  = databricks.account
  for_each  = local.domains
  group_id  = data.databricks_group.domain_principals.id
  member_id = databricks_service_principal.domain[each.key].id
}

# The group's workspace assignment is not enough: the OIDC token exchange refuses a
# principal that is not itself assigned to the workspace.
resource "databricks_mws_permission_assignment" "domain" {
  provider     = databricks.account
  for_each     = local.domains
  workspace_id = local.platform.workspace_numeric_id
  principal_id = databricks_service_principal.domain[each.key].id
  permissions  = ["USER"]
}

# Where the domain's products keep their tables. The principal owns its schemas in dev,
# so it needs no grant there: databricks_grants would be authoritative and strip the
# USE_SCHEMA the platform gives approved readers. In pre and pro no domain has a
# principal yet, so whoever applies owns them.
resource "databricks_schema" "domain" {
  provider     = databricks.workspace
  for_each     = local.schemas
  catalog_name = each.value.catalog
  name         = each.value.name
  comment      = each.value.comment
  owner        = each.value.catalog == "dev" ? databricks_service_principal.domain[each.value.domain].application_id : null

  # Databricks refuses to delete one that is not empty.
  force_destroy = false

  # The workspace knows the principal before it owns a schema, and still does while its
  # schemas are deleted.
  depends_on = [databricks_mws_permission_assignment.domain]
}
