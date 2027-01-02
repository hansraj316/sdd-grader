"""Tests for TASKS-STORY-PHASE-NO-LABEL."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _tasks_story_phase_no_label
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _n(raw, t=ArtifactType.TASKS):
    raw = textwrap.dedent(raw).strip()
    art = Artifact(path="tasks.md", type=t, feature_id="t", raw=raw, sections=parse_sections(raw))
    return len(_tasks_story_phase_no_label(art, CATALOG))


def test_fires_untagged_in_story_phase():
    assert _n("## Phase 3: User Story 1\n\n- [ ] T005 Build it\n") == 1


def test_fires_in_subheading():
    assert _n("## Phase 3: User Story 1\n\n### Implementation for User Story 1\n\n- [ ] T005 Build\n") == 1


def test_aggregate_single_finding():
    assert _n("## Phase 3: User Story 1\n\n- [ ] T005 A\n- [ ] T006 B\n") == 1


def test_silent_tagged():
    assert _n("## Phase 3: User Story 1\n\n- [ ] T005 [US1] Build it\n") == 0


def test_silent_setup_phase():
    assert _n("## Phase 1: Setup\n\n- [ ] T001 Init repo\n") == 0


def test_silent_after_story_phase_ends():
    assert _n("## Phase 3: User Story 1\n\n- [ ] T005 [US1] A\n\n## Phase 4: Polish\n\n- [ ] T009 Docs\n") == 0


def test_silent_fenced():
    assert _n("## Phase 3: User Story 1\n\n```\n- [ ] T005 Build\n```\n") == 0


def test_silent_wrong_artifact():
    assert _n("## Phase 3: User Story 1\n\n- [ ] T005 Build\n", t=ArtifactType.SPEC) == 0
