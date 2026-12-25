"""Tests for SPEC-STORY-TECHNICAL-ACTOR (issue #419)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_story_technical_actor
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _run(raw: str, typ: ArtifactType = ArtifactType.SPEC):
    art = Artifact(path="spec.md", type=typ, raw=raw, sections=parse_sections(raw))
    return _spec_story_technical_actor(art, CATALOG)


def test_fires_developer() -> None:
    assert len(_run("As a developer, I want a cache layer so that queries are faster\n")) == 1


def test_fires_system_one_per_story() -> None:
    f = _run("As the system, I want to retry jobs so that x\nAs a backend, I want y\n")
    assert len(f) == 2


def test_silent_end_user() -> None:
    assert not _run("As an admin, I want to ban users\nAs a logged-in shopper, I want to pay\n")


def test_silent_body_text() -> None:
    assert not _run("The developer guide says I want nothing.\n")


def test_silent_fenced() -> None:
    assert not _run("```\nAs a developer, I want x\n```\n")


def test_silent_wrong_type() -> None:
    assert not _run("As a developer, I want x\n", ArtifactType.PLAN)
