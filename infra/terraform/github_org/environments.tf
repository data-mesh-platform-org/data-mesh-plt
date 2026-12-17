# The environments domain-identities.yml runs in. Each is a federated credential
# subject of dmplt-admin (modules/identities), so these rules decide who can act
# as it: only main may deploy to either, and a change to an existing principal
# (domain-identities-review) waits for a reviewer. The repository is public, so
# protection rules are available on the free plan.

data "github_user" "identity_reviewer" {
  username = var.identity_reviewer
}

resource "github_repository_environment" "domain_identities" {
  repository  = var.platform_repository
  environment = "domain-identities"

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment" "domain_identities_review" {
  repository  = var.platform_repository
  environment = "domain-identities-review"

  reviewers {
    users = [data.github_user.identity_reviewer.id]
  }

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "domain_identities_main" {
  for_each       = { plan = github_repository_environment.domain_identities.environment, review = github_repository_environment.domain_identities_review.environment }
  repository     = var.platform_repository
  environment    = each.value
  branch_pattern = "main"
}
