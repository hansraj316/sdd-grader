"""Tests for SPEC-NFR-THRESHOLD-NO-BOUND-DIRECTION (issue #420)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_nfr_threshold_no_bound_direction
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PAD = "FR-001: The system shall log in users.\n"


def _run(raw: str, typ: ArtifactType = ArtifactType.SPEC):
    art = Artifact(path="spec.md", type=typ, raw=raw, sections=parse_sections(raw))
    return _spec_nfr_threshold_no_bound_direction(art, CATALOG)


def test_fires() -> None:
    f = _run(PAD + "NFR-001: The API shall respond in 200 ms.\nNFR-002: Uploads shall be 50 MB.\n")
    assert len(f) == 2


def test_silent_with_comparator() -> None:
    raw = PAD + "\n".join(
        [
            "NFR-001: shall respond within 200 ms.",
            "NFR-002: shall respond \u2264 200 ms.",
            "NFR-003: shall sustain at least 1000 req/s.",
            "NFR-004: shall finish under 2 seconds.",
        ]
    )
    assert not _run(raw)


def test_silent_single_requirement_guard() -> None:
    assert not _run("NFR-001: The API shall respond in 200 ms.\n")


def test_silent_fenced_and_wrong_type() -> None:
    assert not _run(PAD + "```\nNFR-001: respond in 200 ms\n```\n")
    assert not _run(PAD + "NFR-001: respond in 200 ms\n", ArtifactType.PLAN)
