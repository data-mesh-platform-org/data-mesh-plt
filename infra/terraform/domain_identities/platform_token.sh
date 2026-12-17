#!/usr/bin/env bash
# Prints a GitHub Actions OIDC token for the platform's audience ($1). The job
# needs `permissions: id-token: write`. The platform accepts it only from
# domain-identities.yml on main.
set -euo pipefail
curl -fsS -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
  "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=$1" | jq -r .value
