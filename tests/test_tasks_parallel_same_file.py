"""Tests for TASKS-PARALLEL-SAME-FILE (issue #415)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _tasks_parallel_same_file
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _run(raw: str, typ: ArtifactType = ArtifactType.TASKS):
    art = Artifact(path="tasks.md", type=typ, raw=raw, sections=parse_sections(raw))
    return _tasks_parallel_same_file(art, CATALOG)


def test_fires_same_file_both_parallel() -> None:
    f = _run(
        "## Phase 1\n- [ ] T010 [P] Add model in src/models/user.py\n"
        "- [ ] T011 [P] Add validators to src/models/user.py\n"
    )
    assert len(f) == 1 and f[0].line == 3 and "T010" in f[0].message and "T011" in f[0].message


def test_silent_without_p() -> None:
    assert not _run(
        "## Phase 1\n- [ ] T010 [P] Edit src/a.py\n- [ ] T011 Edit src/a.py\n"
    )


def test_silent_different_phases() -> None:
    assert not _run(
        "## Phase 1\n- [ ] T010 [P] Edit src/a.py\n## Phase 2\n- [ ] T011 [P] Edit src/a.py\n"
    )


def test_silent_different_files() -> None:
    assert not _run("## Phase 1\n- [ ] T010 [P] Edit src/a.py\n- [ ] T011 [P] Edit src/b.py\n")


def test_silent_fenced() -> None:
    assert not _run(
        "## Phase 1\n```\n- [ ] T010 [P] Edit src/a.py\n- [ ] T011 [P] Edit src/a.py\n```\n"
    )


def test_silent_wrong_type() -> None:
    assert not _run(
        "## Phase 1\n- [ ] T010 [P] Edit src/a.py\n- [ ] T011 [P] Edit src/a.py\n",
        ArtifactType.SPEC,
    )
