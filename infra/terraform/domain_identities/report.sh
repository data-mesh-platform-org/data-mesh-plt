#!/usr/bin/env bash
# Reports each domain principal's client id to the platform, from the stack's
# output: PUT $PLATFORM_API_URL/api/v1/internal/domains/<id>/identity. Idempotent,
# so every run reports every domain and a lost report heals on the next one.
# Needs PLATFORM_API_URL and PLATFORM_TOKEN; run in the stack's directory after init.
set -euo pipefail
terraform output -json identities | jq -c 'to_entries[]' | while read -r entry; do
  id=$(jq -r .key <<<"$entry")
  curl -fsS -X PUT \
    -H "Authorization: Bearer $PLATFORM_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$(jq -c .value <<<"$entry")" \
    "$PLATFORM_API_URL/api/v1/internal/domains/$id/identity"
  echo "reported $id"
done
