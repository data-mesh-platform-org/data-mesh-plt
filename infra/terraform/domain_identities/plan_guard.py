"""Decides what the identity workflow may do with a Terraform plan.

A domain's schemas hold its data and its principal owns them, and an empty or wrong
domain list from the platform must never take them away. So every replace is refused,
and every delete except those of a removable domain: one deleted in the platform that
holds nothing (removable.py). A plan that changes something that already exists (a
renamed domain renames its principal) waits for a reviewer. A plan that only creates,
removes those domains or updates the stack's outputs applies on its own.

    python plan_guard.py plan.json '["<domain id>"]'

plan.json comes from `terraform show -json tfplan`; the ids default to none.

Prints one word (blocked, review, auto or noop), writes it to $GITHUB_OUTPUT as
`verdict`, and exits 1 when blocked. Standard library only.
"""

import json
import os
import sys
from collections.abc import Collection
from pathlib import Path
from typing import NamedTuple

# What the stack declares for each domain, and so all that may go with one.
_PER_DOMAIN = (
    "databricks_service_principal.domain",
    "databricks_service_principal_federation_policy.domain",
    "databricks_group_member.domain",
    "databricks_mws_permission_assignment.domain",
)
# Its bronze, silver and gold schemas, keyed "<domain id>/<catalog>/<layer>".
_SCHEMAS = "databricks_schema.domain"


class Verdict(NamedTuple):
    blocked: list[str]
    review: list[str]
    creates: list[str]
    removes: list[str]
    outputs: list[str]


def classify(plan: dict, removable: Collection[str] = ()) -> Verdict:
    may_go = {f'{resource}["{d}"]' for resource in _PER_DOMAIN for d in removable}
    schemas_may_go = tuple(f'{_SCHEMAS}["{d}/' for d in removable)
    blocked: list[str] = []
    review: list[str] = []
    creates: list[str] = []
    removes: list[str] = []
    for change in plan.get("resource_changes", []):
        actions = change.get("change", {}).get("actions", [])
        address = change.get("address", "?")
        goes = address in may_go or address.startswith(schemas_may_go)
        if actions == ["delete"] and goes:
            removes.append(address)
        elif "delete" in actions:
            blocked.append(address)
        elif "update" in actions:
            review.append(address)
        elif "create" in actions:
            creates.append(address)
    # A principal taken out of the state by hand leaves its client id in the output,
    # which only an apply corrects.
    outputs = [
        name
        for name, change in plan.get("output_changes", {}).items()
        if change.get("actions", ["no-op"]) != ["no-op"]
    ]
    return Verdict(blocked, review, creates, removes, outputs)


def word(verdict: Verdict) -> str:
    if verdict.blocked:
        return "blocked"
    if verdict.review:
        return "review"
    if verdict.creates or verdict.removes or verdict.outputs:
        return "auto"
    return "noop"


def main(path: str, removable: str = "[]") -> int:
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    verdict = classify(plan, json.loads(removable))
    result = word(verdict)
    for address in verdict.blocked:
        print(f"refused: the plan deletes or replaces {address}", file=sys.stderr)
    if verdict.blocked:
        print("what to do: infra/terraform/README.md, section 6", file=sys.stderr)
    for address in verdict.review:
        print(f"needs review: the plan changes {address}", file=sys.stderr)
    for address in verdict.removes:
        print(f"removes, its domain was deleted: {address}", file=sys.stderr)
    print(result)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with Path(github_output).open("a", encoding="utf-8") as out:
            out.write(f"verdict={result}\n")
    return 1 if result == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
