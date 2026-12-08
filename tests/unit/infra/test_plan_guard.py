"""The guard between the identity stack's plan and its apply: never delete,
review every change to something that exists, apply new domains on its own."""

import json
import subprocess
import sys
from pathlib import Path

STACK = Path(__file__).parents[3] / "infra/terraform/domain_identities"
sys.path.insert(0, str(STACK))

from plan_guard import classify  # noqa: E402

SP = "databricks_service_principal.domain"
POLICY = "databricks_service_principal_federation_policy.domain"
MEMBER = "databricks_group_member.domain"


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
    assert verdict == ([], [], [])
    assert classify({"format_version": "1.2"}) == ([], [], [])


def test_any_delete_blocks_even_with_creates():
    verdict = classify(
        _plan(
            _change(f'{SP}["d2"]', "create"),
            _change('databricks_mws_permission_assignment.domain["d1"]', "delete"),
        )
    )
    assert verdict.blocked == ['databricks_mws_permission_assignment.domain["d1"]']


def _cli(tmp_path, plan: dict) -> tuple[subprocess.CompletedProcess, str]:
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - the guard script, run as the workflow does
        [sys.executable, str(STACK / "plan_guard.py"), str(plan_file)],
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
