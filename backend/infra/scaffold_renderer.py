"""Renders a dmplt-tech-scaffolds template into the files of a product repository.

The scaffolds repository is read at a pinned ref (a tag) through the GitHub App,
extracted into a temporary directory and rendered with cookiecutter, with no
prompt. The template's hooks run here, as cookiecutter runs them: they come from
the organization's own repository, at the tag the platform is configured with.
"""

from __future__ import annotations

import asyncio
import io
import logging
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from cookiecutter.main import cookiecutter

if TYPE_CHECKING:
    from collections.abc import Mapping

    from backend.infra.github_client import GitHubClient

logger = logging.getLogger(__name__)


class ScaffoldError(RuntimeError):
    """The scaffold could not be read or rendered. Nothing was created on GitHub."""


def _extract(archive: bytes, dest: Path, ref: str) -> Path:
    """Extract the tarball safely and return its single top-level folder."""
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            tar.extractall(dest, filter="data")
    except tarfile.FilterError as exc:
        raise ScaffoldError(
            f"The scaffold at {ref} has an unsafe archive member: {exc}"
        ) from exc
    tops = [p for p in dest.iterdir() if p.is_dir()]
    if len(tops) != 1:
        raise ScaffoldError(f"The scaffold archive at {ref} has no single top folder")
    return tops[0]


def _render(
    archive: bytes, template_dir: str, context: dict[str, Any], ref: str
) -> dict[str, bytes]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        template = _extract(archive, root / "src", ref) / template_dir
        if not (template / "cookiecutter.json").is_file():
            raise ScaffoldError(f"The scaffold at {ref} has no template {template_dir}")
        # Keep cookiecutter's replay and clone caches inside the temp dir.
        config = root / "cookiecutter.yaml"
        config.write_text(
            yaml.safe_dump(
                {
                    "cookiecutters_dir": str(root / "cache"),
                    "replay_dir": str(root / "replay"),
                }
            ),
            encoding="utf-8",
        )
        try:
            project = Path(
                cookiecutter(
                    str(template),
                    no_input=True,
                    extra_context=context,
                    output_dir=str(root / "out"),
                    config_file=str(config),
                    accept_hooks=True,
                )
            )
        except Exception as exc:
            logger.warning(
                "Rendering %s at %s failed", template_dir, ref, exc_info=True
            )
            raise ScaffoldError(
                f"Could not render the scaffold {template_dir} at {ref}: {exc}"
            ) from exc
        return {
            path.relative_to(project).as_posix(): path.read_bytes()
            for path in sorted(project.rglob("*"))
            if path.is_file()
        }


class ScaffoldRenderer:
    def __init__(self, github: GitHubClient, repo: str, ref: str):
        self._github = github
        self._repo = repo
        self._ref = ref

    @property
    def ref(self) -> str:
        return self._ref

    async def render(
        self, template_dir: str, context: Mapping[str, Any]
    ) -> dict[str, bytes]:
        """The generated repository's files, keyed by POSIX path from its root."""
        try:
            archive = await self._github.download_tarball(self._repo, self._ref)
        except Exception as exc:
            raise ScaffoldError(
                f"Could not read the scaffold at {self._ref}: {exc}"
            ) from exc
        return await asyncio.to_thread(
            _render, archive, template_dir, dict(context), self._ref
        )
