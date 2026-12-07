# GitHub settings of the organization. Applied manually, like data_plane, with
# the operator's token: `export GITHUB_TOKEN="$(gh auth token)"`. Organization
# variables need the admin:org scope (`gh auth refresh -s admin:org`).
provider "github" {
  owner = var.github_org
}
