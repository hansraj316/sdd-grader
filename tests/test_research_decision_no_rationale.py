"""Tests for PLAN-RESEARCH-DECISION-NO-RATIONALE (issue #416)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_research_decision_no_rationale
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _run(raw: str, typ: ArtifactType = ArtifactType.RESEARCH):
    art = Artifact(path="research.md", type=typ, raw=raw, sections=parse_sections(raw))
    return _plan_research_decision_no_rationale(art, CATALOG)


def test_fires_missing_alternatives() -> None:
    f = _run("## Auth\n**Decision**: Use JWT\n**Rationale**: stateless\n")
    assert len(f) == 1 and "Alternatives" in f[0].message and "Rationale" not in f[0].message


def test_fires_decision_alone() -> None:
    f = _run("## Auth\nDecision: Use JWT\n")
    assert len(f) == 1 and "Rationale" in f[0].message and "Alternatives" in f[0].message


def test_silent_complete() -> None:
    assert not _run(
        "## Auth\nDecision: Use JWT\nRationale: stateless\nAlternatives considered: sessions\n"
    )


def test_silent_no_decision() -> None:
    assert not _run("## Notes\nJust some research.\n")


def test_silent_fenced() -> None:
    assert not _run("```\nDecision: Use JWT\n```\n")


def test_silent_wrong_type() -> None:
    assert not _run("Decision: Use JWT\n", ArtifactType.SPEC)
