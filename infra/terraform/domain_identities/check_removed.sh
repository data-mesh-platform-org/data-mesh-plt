#!/usr/bin/env bash
# Finds which deleted domains' principals and schemas can go: writes removals.json, the
# report report.sh sends once the plan is applied, and passes the domains to remove to
# the next steps as TF_VAR_removable_domains. Run in the stack's directory after init,
# before the plan. Needs PLATFORM_API_URL, TF_VAR_platform_token, DATABRICKS_HOST and
# an az session.
set -euo pipefail
curl -fsS -H "Authorization: Bearer ${TF_VAR_platform_token:?}" \
  "$PLATFORM_API_URL/api/v1/internal/domains" >domains.json
terraform show -json >state.json
DATABRICKS_TOKEN=$(az account get-access-token \
  --resource 2ff814a6-3304-4ab8-85cb-cd0e6f879c1d --query accessToken -o tsv)
echo "::add-mask::$DATABRICKS_TOKEN"
export DATABRICKS_TOKEN
python removable.py domains.json state.json >removals.json
removable=$(jq -c '[to_entries[] | select(.value.cleared) | .key]' removals.json)
echo "TF_VAR_removable_domains=$removable" >>"$GITHUB_ENV"
echo "deleted domains: $(jq length removals.json), removable: $(jq length <<<"$removable")"
