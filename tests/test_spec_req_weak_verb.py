"""Tests for SPEC-REQ-WEAK-VERB (issue #418)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_req_weak_verb
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _spec(raw: str, typ: ArtifactType = ArtifactType.SPEC) -> Artifact:
    return Artifact(path="spec.md", type=typ, raw=raw, sections=parse_sections(raw))


def _run(*reqs: str, typ: ArtifactType = ArtifactType.SPEC):
    return _spec("# S\n\n## Requirements\n\n" + "\n".join(reqs) + "\n", typ)


def test_fires_nfr_support() -> None:
    f = _spec_req_weak_verb(
        _run("- NFR-001: The system shall support multiple currencies.", "- FR-002: The system shall log in users."),
        CATALOG,
    )
    assert len(f) == 1 and f[0].pitfall_id == "SPEC-REQ-WEAK-VERB" and f[0].line == 5


def test_fires_must_handle() -> None:
    f = _spec_req_weak_verb(
        _run("- FR-001: The system shall log in users.", "- FR-002: The API must handle errors."),
        CATALOG,
    )
    assert len(f) == 1 and f[0].line == 6


def test_silent_following_list() -> None:
    assert not _spec_req_weak_verb(
        _run("- FR-001: The system shall support the following currencies: USD, EUR.", "- FR-002: It shall log in users."),
        CATALOG,
    )


def test_silent_numeric() -> None:
    assert not _spec_req_weak_verb(
        _run("- FR-001: The system shall handle 500 req/s.", "- FR-002: It shall log in users."), CATALOG
    )


def test_silent_non_spec() -> None:
    assert not _spec_req_weak_verb(
        _run("- FR-001: The system shall support things.", "- FR-002: The API must handle errors.", typ=ArtifactType.PLAN),
        CATALOG,
    )


def test_silent_fenced() -> None:
    raw = "# S\n\n```\n- FR-001: shall support x.\n- FR-002: must handle y.\n```\n"
    assert not _spec_req_weak_verb(_spec(raw), CATALOG)


def test_guard_needs_two_ids() -> None:
    assert not _spec_req_weak_verb(_run("- FR-001: The system shall support multiple currencies."), CATALOG)
