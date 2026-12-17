"""mutmut hooks: split the mutants between CI shards, and run likely killers first.

mutmut starts a new pytest process for every mutant, and -x stops it at the first
failing test. The coverage run before mutmut records which test executed each
line (pytest --cov-context=test). The test files that executed the mutated line
run first, so a killed mutant stops after a few tests instead of partway through
the suite. Only the order changes: a surviving mutant still runs every test, so
the score is the one an unordered run gives.

A line executed only at import (module and class bodies, decorators, default
arguments) changes what every importer sees. Its mutants put first the test files
that execute any line of the module.

MUTMUT_SHARD="k/n" keeps the mutants whose stable hash falls in shard k (1..n) and
skips the others, so n CI jobs share the run.

mutmut imports this module for pre_mutation; the runner in pyproject.toml loads it
into pytest (-p mutmut_config) for pytest_collection_modifyitems.
"""

from __future__ import annotations

import os
import zlib
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pytest
    from mutmut import Context

FIRST_FILES = "MUTMUT_FIRST_TEST_FILES"


def pre_mutation(context: Context) -> None:
    shard = os.environ.get("MUTMUT_SHARD")
    if shard and not _in_shard(context, shard):
        context.skip = True
        return
    coverage = context.config.coverage_data or {}
    lines = coverage.get(str(Path(context.filename).absolute()), {})
    line = context.current_line_index + 1
    files = _test_files(lines.get(line, ())) or _test_files(
        test for tests in lines.values() for test in tests
    )
    # The test process inherits this environment from mutmut's worker.
    os.environ[FIRST_FILES] = os.pathsep.join(files)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    first = os.environ.get(FIRST_FILES)
    if not first:
        return
    rank = {path: i for i, path in enumerate(first.split(os.pathsep))}
    # A stable sort keeps each file's tests together and in their usual order.
    items.sort(key=lambda item: rank.get(item.nodeid.split("::", 1)[0], len(rank)))


def _in_shard(context: Context, shard: str) -> bool:
    index, count = (int(part) for part in shard.split("/"))
    mutant = context.mutation_id
    key = f"{context.filename}:{mutant.line}:{mutant.index}"
    return zlib.crc32(key.encode()) % count == index - 1


def _test_files(contexts: Iterable[str]) -> list[str]:
    """Test files named in coverage contexts, the ones with most tests first.

    A context is "<test node id>|<phase>"; the empty one is code run outside any
    test, at import.
    """
    counts = Counter(context.split("::", 1)[0] for context in contexts if context)
    return [path for path, _ in counts.most_common()]
