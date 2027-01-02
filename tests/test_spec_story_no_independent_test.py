"""Tests for SPEC-STORY-NO-INDEPENDENT-TEST."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_story_no_independent_test
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _n(raw, t=ArtifactType.SPEC):
    raw = textwrap.dedent(raw).strip()
    art = Artifact(path="spec.md", type=t, feature_id="t", raw=raw, sections=parse_sections(raw))
    return len(_spec_story_no_independent_test(art, CATALOG))


def test_fires_without_line():
    assert _n("### User Story 1 - Login (Priority: P1)\n\nAs a user I log in.\n") == 1


def test_silent_with_line():
    assert _n("### User Story 1 - Login\n\n**Independent Test**: log in alone.\n") == 0


def test_only_offending_story_fires():
    raw = (
        "### User Story 1 - A\n\n**Independent Test**: ok\n\n"
        "### User Story 2 - B\n\nno test here\n"
    )
    assert _n(raw) == 1


def test_silent_fenced():
    assert _n("```\n### User Story 1 - X\n```") == 0


def test_silent_wrong_artifact():
    assert _n("### User Story 1 - X\n\nfoo", ArtifactType.PLAN) == 0
