#!/usr/bin/env bash
# Reports to the platform what the applied stack holds: each domain principal's
# client id (PUT .../internal/domains/<id>/identity), then, for each deleted domain,
# that its principal and schemas are gone or what keeps them
# (PUT .../internal/domains/<id>/removal, from check_removed.sh's removals.json).
# Idempotent, so every run reports every domain and a lost report heals on the next
# one. Needs PLATFORM_API_URL and
# PLATFORM_TOKEN; run in the stack's directory after the apply.
set -euo pipefail

put() { # <domain id> <what> <body>
  curl -fsS -X PUT \
    -H "Authorization: Bearer $PLATFORM_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$3" \
    "$PLATFORM_API_URL/api/v1/internal/domains/$1/$2"
}

# A deleted domain has no identity to report, even while its principal is kept.
terraform output -json identities |
  jq -c --slurpfile removals removals.json \
    'to_entries[] | select(.key | in($removals[0]) | not)' |
  while read -r entry; do
    id=$(jq -r .key <<<"$entry")
    put "$id" identity "$(jq -c .value <<<"$entry")"
    echo "reported $id"
  done

jq -c 'to_entries[]' removals.json | while read -r entry; do
  id=$(jq -r .key <<<"$entry")
  put "$id" removal "$(jq -c .value <<<"$entry")"
  if [ "$(jq -r .value.cleared <<<"$entry")" = "true" ]; then
    echo "removed $id"
  else
    echo "::warning::Deleted domain $id keeps its principal and schemas, which still hold: $(jq -r '.value.holds | join(", ")' <<<"$entry")"
  fi
done
