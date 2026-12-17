"""Decides what the identity workflow may do with a Terraform plan.

The stack only ever adds domain principals. A plan that deletes or replaces
anything is refused outright: a principal owns its products' schemas, and an
empty or wrong domain list from the platform must never take them away. A plan
that changes something that already exists (a renamed domain renames its
principal) waits for a reviewer. A plan that only creates applies on its own.

    python plan_guard.py plan.json    # plan.json from `terraform show -json tfplan`

Prints one word (blocked, review, auto or noop), writes it to $GITHUB_OUTPUT as
`verdict`, and exits 1 when blocked. Standard library only.
"""

import json
import os
import sys
from pathlib import Path
from typing import NamedTuple


class Verdict(NamedTuple):
    blocked: list[str]
    review: list[str]
    creates: list[str]


def classify(plan: dict) -> Verdict:
    blocked: list[str] = []
    review: list[str] = []
    creates: list[str] = []
    for change in plan.get("resource_changes", []):
        actions = change.get("change", {}).get("actions", [])
        address = change.get("address", "?")
        if "delete" in actions:
            blocked.append(address)
        elif "update" in actions:
            review.append(address)
        elif "create" in actions:
            creates.append(address)
    return Verdict(blocked, review, creates)


def word(verdict: Verdict) -> str:
    if verdict.blocked:
        return "blocked"
    if verdict.review:
        return "review"
    if verdict.creates:
        return "auto"
    return "noop"


def main(path: str) -> int:
    verdict = classify(json.loads(Path(path).read_text(encoding="utf-8")))
    result = word(verdict)
    for address in verdict.blocked:
        print(f"refused: the plan deletes or replaces {address}", file=sys.stderr)
    for address in verdict.review:
        print(f"needs review: the plan changes {address}", file=sys.stderr)
    print(result)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with Path(github_output).open("a", encoding="utf-8") as out:
            out.write(f"verdict={result}\n")
    return 1 if result == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
