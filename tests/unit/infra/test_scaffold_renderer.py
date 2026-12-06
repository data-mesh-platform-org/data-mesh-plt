"""The scaffold renderer: download dmplt-tech-scaffolds at a ref, render a
template with cookiecutter, return the generated files."""

import io
import tarfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from backend.infra.scaffold_renderer import ScaffoldError, ScaffoldRenderer

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "scaffold"
TOP = "data-mesh-platform-org-dmplt-tech-scaffolds-1a2b3c4"


def _archive(extra: tarfile.TarInfo | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(FIXTURE / "fixture-template", arcname=f"{TOP}/fixture-template")
        if extra is not None:
            tar.addfile(extra, io.BytesIO(b"x"))
    return buffer.getvalue()


def _renderer(archive: bytes) -> ScaffoldRenderer:
    github = AsyncMock()
    github.download_tarball = AsyncMock(return_value=archive)
    return ScaffoldRenderer(
        github, "data-mesh-platform-org/dmplt-tech-scaffolds", "v2.0.0"
    )


async def test_renders_the_template_with_the_context():
    renderer = _renderer(_archive())
    files = await renderer.render(
        "fixture-template",
        {"repo_name": "dp-x-y", "ports": {"outputs": [], "inputs": []}},
    )
    assert set(files) == {"ports.txt", "description.txt", "tier.txt"}
    renderer._github.download_tarball.assert_awaited_once_with(
        "data-mesh-platform-org/dmplt-tech-scaffolds", "v2.0.0"
    )


async def test_nested_lists_in_ports_are_replaced_not_merged():
    files = await _renderer(_archive()).render(
        "fixture-template",
        {"repo_name": "dp-x-y", "ports": {"outputs": [{"port": "only"}], "inputs": []}},
    )
    assert files["ports.txt"].decode().split() == ["only"]


async def test_an_unsafe_member_is_refused():
    evil = tarfile.TarInfo("../evil")
    evil.size = 1
    with pytest.raises(ScaffoldError, match="unsafe"):
        await _renderer(_archive(evil)).render(
            "fixture-template", {"repo_name": "dp-x-y"}
        )


async def test_a_hook_failure_is_a_scaffold_error_naming_the_ref():
    with pytest.raises(ScaffoldError, match="v2.0.0"):
        await _renderer(_archive()).render("fixture-template", {"repo_name": "bad"})


async def test_a_missing_template_dir_is_named():
    with pytest.raises(ScaffoldError, match="scala-data-product"):
        await _renderer(_archive()).render("scala-data-product", {})


async def test_a_failed_download_is_a_scaffold_error_naming_the_ref():
    github = AsyncMock()
    github.download_tarball = AsyncMock(side_effect=RuntimeError("GitHub API 404"))
    renderer = ScaffoldRenderer(github, "acme/scaffolds", "v9")
    with pytest.raises(ScaffoldError, match="v9"):
        await renderer.render("fixture-template", {})


# Free text from the platform (names, purposes, contract tables) must reach the
# files verbatim: cookiecutter evaluates every context value as a Jinja template.
TEMPLATE_TEXT = [
    "{{ 7*7 }}",
    "{{ lipsum.__globals__['os'].getpid() }}",
    "Issue {#123}",
    "{% if true %}x{% endif %}",
    "Crédito \"EU\" \ ünïcode 🚀",
]


@pytest.mark.parametrize("text", TEMPLATE_TEXT)
async def test_free_text_is_rendered_verbatim_never_evaluated(text):
    files = await _renderer(_archive()).render(
        "fixture-template",
        {
            "repo_name": "dp-x-y",
            "description": text,
            "ports": {"outputs": [{"port": text}], "inputs": []},
        },
    )
    assert files["description.txt"].decode().rstrip("\n") == text
    assert files["ports.txt"].decode().strip() == text


async def test_a_choice_variable_takes_the_value_as_is():
    files = await _renderer(_archive()).render(
        "fixture-template", {"repo_name": "dp-x-y", "tier": "2"}
    )
    assert files["tier.txt"].decode().strip() == "2"
