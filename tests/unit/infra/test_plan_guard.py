"""The guard between the identity stack's plan and its apply: delete only for a
domain deleted in the platform that holds nothing, review every change to something
that exists, apply the rest on its own."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

STACK = Path(__file__).parents[3] / "infra/terraform/domain_identities"
sys.path.insert(0, str(STACK))

from plan_guard import classify, word  # noqa: E402

SP = "databricks_service_principal.domain"
POLICY = "databricks_service_principal_federation_policy.domain"
MEMBER = "databricks_group_member.domain"
ASSIGNMENT = "databricks_mws_permission_assignment.domain"
SCHEMA = "databricks_schema.domain"


def _change(address: str, *actions: str) -> dict:
    return {"address": address, "change": {"actions": list(actions)}}


def _plan(*changes: dict) -> dict:
    return {"format_version": "1.2", "resource_changes": list(changes)}


def test_delete_of_principal_is_blocked():
    verdict = classify(_plan(_change(f'{SP}["d1"]', "delete")))
    assert verdict.blocked == [f'{SP}["d1"]']


def test_replace_is_blocked():
    verdict = classify(_plan(_change(f'{POLICY}["d1"]', "delete", "create")))
    assert verdict.blocked == [f'{POLICY}["d1"]']
    verdict = classify(_plan(_change(f'{POLICY}["d1"]', "create", "delete")))
    assert verdict.blocked == [f'{POLICY}["d1"]']


def test_update_of_policy_needs_review():
    verdict = classify(_plan(_change(f'{POLICY}["d1"]', "update")))
    assert (verdict.blocked, verdict.review) == ([], [f'{POLICY}["d1"]'])


def test_rename_of_principal_needs_review():
    change = _change(f'{SP}["d1"]', "update")
    change["change"]["before"] = {"display_name": "dmplt-risco-dev"}
    change["change"]["after"] = {"display_name": "dmplt-riscos-dev"}
    verdict = classify(_plan(change))
    assert verdict.review == [f'{SP}["d1"]']


def test_creates_only_is_auto():
    verdict = classify(
        _plan(
            _change(f'{SP}["d2"]', "create"),
            _change(f'{POLICY}["d2"]', "create"),
            _change(f'{MEMBER}["d2"]', "create"),
            _change(f'{SP}["d1"]', "no-op"),
        )
    )
    assert verdict.blocked == verdict.review == []
    assert verdict.creates == [f'{SP}["d2"]', f'{POLICY}["d2"]', f'{MEMBER}["d2"]']


def test_no_changes_is_noop():
    verdict = classify(
        _plan(_change(f'{SP}["d1"]', "no-op"), _change("data.x", "read"))
    )
    assert verdict == ([], [], [], [], [])
    assert classify({"format_version": "1.2"}) == ([], [], [], [], [])
    assert word(verdict) == "noop"


def test_any_delete_blocks_even_with_creates():
    verdict = classify(
        _plan(
            _change(f'{SP}["d2"]', "create"),
            _change('databricks_mws_permission_assignment.domain["d1"]', "delete"),
        )
    )
    assert verdict.blocked == ['databricks_mws_permission_assignment.domain["d1"]']


def _removal(domain: str) -> list[dict]:
    """The plan's changes for a domain that leaves the stack."""
    return [
        *(
            _change(f'{resource}["{domain}"]', "delete")
            for resource in (SP, POLICY, MEMBER, ASSIGNMENT)
        ),
        *(
            _change(f'{SCHEMA}["{domain}/{catalog}/{layer}"]', "delete")
            for catalog in ("dev", "pre", "pro")
            for layer in ("bronze", "silver", "gold")
        ),
    ]


def test_a_removable_domain_goes_on_its_own():
    verdict = classify(_plan(*_removal("d1")), ["d1"])
    assert (verdict.blocked, len(verdict.removes)) == ([], 13)
    assert word(verdict) == "auto"


def test_a_domain_missing_without_a_recorded_deletion_is_blocked():
    verdict = classify(_plan(*_removal("d1"), *_removal("d2")), ["d1"])
    assert verdict.blocked == [c["address"] for c in _removal("d2")]
    assert word(verdict) == "blocked"


@pytest.mark.parametrize("address", [f'{SP}["d1"]', f'{SCHEMA}["d1/dev/gold"]'])
def test_a_replace_is_blocked_even_for_a_removable_domain(address):
    plan = _plan(_change(address, "delete", "create"))
    assert word(classify(plan, ["d1"])) == "blocked"


def test_schemas_a_platform_without_schema_names_leaves_out_are_blocked():
    """An older version of the platform lists the domain, but not its schemas."""
    schemas = _removal("d1")[4:]
    assert word(classify(_plan(*schemas))) == "blocked"


@pytest.mark.parametrize(
    "address",
    [
        'databricks_service_principal.other["d1"]',
        'databricks_schema.domain["d1"]',
        'databricks_schema.domain["d10/dev/gold"]',
        'databricks_schema.other["d1/dev/gold"]',
        'module.x.databricks_service_principal.domain["d1"]',
        "databricks_service_principal.domain",
    ],
)
def test_nothing_else_goes_with_a_removable_domain(address):
    assert word(classify(_plan(_change(address, "delete")), ["d1"])) == "blocked"


def test_a_domain_deleted_and_created_again_is_auto():
    plan = _plan(*_removal("d1"), _change(f'{SP}["d9"]', "create"))
    assert word(classify(plan, ["d1"])) == "auto"


def test_a_removal_with_a_change_to_another_domain_waits_for_review():
    plan = _plan(*_removal("d1"), _change(f'{SP}["d2"]', "update"))
    assert word(classify(plan, ["d1"])) == "review"


def test_a_plan_that_only_updates_the_outputs_is_applied():
    """What `terraform state rm` leaves: the resources are gone, the output is not, and
    the report would send the platform a domain it no longer has."""
    plan = _plan(_change(f'{SP}["d2"]', "no-op"))
    plan["output_changes"] = {"identities": {"actions": ["no-op"]}}
    assert word(classify(plan)) == "noop"
    plan["output_changes"] = {"identities": {"actions": ["update"]}}
    assert word(classify(plan)) == "auto"


def test_an_output_change_does_not_hide_a_refused_delete_or_a_review():
    outputs = {"identities": {"actions": ["update"]}}
    deleted = _plan(_change(f'{SP}["d1"]', "delete")) | {"output_changes": outputs}
    assert word(classify(deleted)) == "blocked"
    renamed = _plan(_change(f'{SP}["d1"]', "update")) | {"output_changes": outputs}
    assert word(classify(renamed)) == "review"


def _cli(
    tmp_path, plan: dict, *removable: str
) -> tuple[subprocess.CompletedProcess, str]:
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - the guard script, run as the workflow does
        [sys.executable, str(STACK / "plan_guard.py"), str(plan_file), *removable],
        capture_output=True,
        text=True,
        env={"GITHUB_OUTPUT": str(output)},
        check=False,
    )
    return result, output.read_text(encoding="utf-8")


def test_cli_prints_the_word_and_writes_the_output(tmp_path):
    result, output = _cli(tmp_path, _plan(_change(f'{SP}["d2"]', "create")))
    assert (result.returncode, result.stdout.strip()) == (0, "auto")
    assert output == "verdict=auto\n"


def test_cli_fails_when_blocked(tmp_path):
    result, output = _cli(tmp_path, _plan(_change(f'{SP}["d1"]', "delete")))
    assert (result.returncode, result.stdout.strip()) == (1, "blocked")
    assert output == "verdict=blocked\n"
    assert f'{SP}["d1"]' in result.stderr
    assert "infra/terraform/README.md, section 6" in result.stderr


def test_cli_takes_the_removable_domains(tmp_path):
    result, output = _cli(tmp_path, _plan(*_removal("d1")), '["d1"]')
    assert (result.returncode, output) == (0, "verdict=auto\n")
    assert f'{SP}["d1"]' in result.stderr
    result, output = _cli(tmp_path, _plan(*_removal("d1")), "[]")
    assert (result.returncode, output) == (1, "verdict=blocked\n")
