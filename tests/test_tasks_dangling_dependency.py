"""Tests for TASKS-DANGLING-DEPENDENCY."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _tasks_dangling_dependency
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _n(raw, t=ArtifactType.TASKS):
    raw = textwrap.dedent(raw).strip()
    art = Artifact(path="tasks.md", type=t, feature_id="t", raw=raw, sections=parse_sections(raw))
    return len(_tasks_dangling_dependency(art, CATALOG))


def test_fires_on_undefined_ref():
    assert _n("""
        - [ ] T001 Set up project
        - [ ] T002 Build API (depends on T015)
    """) == 1


def test_fires_on_duplicate_id():
    assert _n("""
        - [ ] T001 Set up
        - [ ] T003 Build
        - [ ] T003 Test
    """) == 1


def test_single_aggregate_finding():
    assert _n("""
        - [ ] T001 Set up
        - [ ] T002 Build, blocked by T090
        - [ ] T002 Test, after T091
    """) == 1


def test_silent_valid_refs():
    assert _n("""
        - [ ] T001 Set up
        - [ ] T002 Build (depends on T001)
        - [ ] T003 Test, after T002
    """) == 0


def test_silent_forward_ref_defined_later():
    assert _n("""
        - [ ] T001 Build (depends on T002)
        - [ ] T002 Set up
    """) == 0


def test_silent_no_deps():
    assert _n("""
        - [ ] T001 One
        - [ ] T002 Two
    """) == 0


def test_silent_fenced():
    assert _n("""
        - [ ] T001 One
        - [ ] T002 Two
        ```
        - [ ] T003 X (depends on T099)
        ```
    """) == 0


def test_silent_wrong_artifact():
    assert _n("""
        - [ ] T001 Set up
        - [ ] T002 Build (depends on T015)
    """, ArtifactType.SPEC) == 0


def test_silent_single_task():
    assert _n("- [ ] T001 Only (depends on T009)") == 0
