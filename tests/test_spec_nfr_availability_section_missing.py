"""Tests for SPEC-NFR-AVAILABILITY-SECTION-MISSING pitfall.

Fires when a spec has 3+ NFR-numbered lines but no availability/uptime/SLA
vocabulary anywhere in the document.

Distinct from SPEC-NFR-AVAILABILITY-UNMEASURED (which fires when availability IS
mentioned but without a numeric SLA).

Sources: ISO/IEC 25010:2023 §4.2; ISO 29148 §5.2.4; Canon Volere §17; Kiro.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_nfr_availability_section_missing
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "SPEC-NFR-AVAILABILITY-SECTION-MISSING"


def _spec(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _plan(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _ids(art: Artifact) -> list[str]:
    return [f.pitfall_id for f in _spec_nfr_availability_section_missing(art, CATALOG)]


# ── fires cases ──────────────────────────────────────────────────────────────


def test_fires_three_nfr_lines_no_availability():
    """3 NFR lines, no availability vocab → fires."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall respond in under 200ms at p99.
        - NFR-002: The system shall support 1000 concurrent users.
        - NFR-003: The system shall encrypt data at rest with AES-256.
    """)
    assert PITFALL in _ids(art)


def test_fires_many_nfr_lines_no_availability():
    """5 NFR lines, no availability vocab → fires."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall authenticate users via OAuth 2.0.
        - NFR-002: The system shall respond in under 500ms for 95% of requests.
        - NFR-003: The system shall store audit logs for 90 days.
        - NFR-004: The system shall encrypt all PII at rest.
        - NFR-005: The system shall support horizontal scaling.
    """)
    assert PITFALL in _ids(art)


def test_fires_nfr_lines_scattered():
    """NFR lines spread across sections, no availability → fires."""
    art = _spec("""
        ## Performance Requirements

        - NFR-001: Response time under 300ms at p95.

        ## Security Requirements

        - NFR-002: All traffic encrypted with TLS 1.3.
        - NFR-003: Authentication via OIDC only.
    """)
    assert PITFALL in _ids(art)


def test_fires_finding_at_line_1():
    """Finding is anchored at line 1."""
    art = _spec("""
        ## Requirements

        - NFR-001: Performance requirement one.
        - NFR-002: Performance requirement two.
        - NFR-003: Security requirement three.
    """)
    findings = _spec_nfr_availability_section_missing(art, CATALOG)
    assert len(findings) == 1
    assert findings[0].line == 1


def test_fires_no_other_pitfall_duplicated():
    """Check produces at most one finding."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall do X.
        - NFR-002: The system shall do Y.
        - NFR-003: The system shall do Z.
        - NFR-004: The system shall do W.
    """)
    findings = _spec_nfr_availability_section_missing(art, CATALOG)
    assert len(findings) == 1


# ── silent cases ─────────────────────────────────────────────────────────────


def test_silent_with_uptime_keyword():
    """'uptime' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The service shall achieve 99.9% uptime per month.
        - NFR-002: The system shall respond in under 200ms.
        - NFR-003: The system shall encrypt data at rest.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_availability_keyword():
    """'availability' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall maintain high availability.
        - NFR-002: The system shall authenticate users.
        - NFR-003: The system shall log all requests.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_sla_keyword():
    """'SLA' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The service SLA targets 99.95% monthly.
        - NFR-002: Response time under 500ms.
        - NFR-003: Encrypt at rest with AES-256.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_downtime_keyword():
    """'downtime' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: Planned downtime must not exceed 4 hours per year.
        - NFR-002: NFR-002: 1000 concurrent users supported.
        - NFR-003: NFR-003: Audit logs retained 90 days.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_service_level_keyword():
    """'service level' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall meet the service level agreed in the SLA document.
        - NFR-002: The system shall respond in under 200ms.
        - NFR-003: The system shall encrypt PII.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_fewer_than_three_nfr_lines():
    """Only 2 NFR lines → guard not met → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall respond in under 200ms.
        - NFR-002: The system shall encrypt data at rest.
        - FR-001: The system shall allow users to log in.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_zero_nfr_lines():
    """No NFR lines → guard not met → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall export tasks.
        - FR-002: The system shall filter exports by status.
        - FR-003: The system shall produce RFC 4180-compliant CSV.
    """)
    assert PITFALL not in _ids(art)


def test_silent_in_fenced_block():
    """NFR lines inside fenced block do not count toward the guard."""
    art = _spec("""
        ## Requirements

        - FR-001: Functional requirement.

        ```
        - NFR-001: Fenced NFR line 1.
        - NFR-002: Fenced NFR line 2.
        - NFR-003: Fenced NFR line 3.
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_spec_artifact():
    """Check only applies to spec artifacts."""
    art = _plan("""
        ## Requirements

        - NFR-001: The plan shall do X.
        - NFR-002: The plan shall do Y.
        - NFR-003: The plan shall do Z.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_mttr_keyword():
    """'MTTR' present → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: Mean Time To Recovery (MTTR) must not exceed 1 hour.
        - NFR-002: Response time under 200ms.
        - NFR-003: Encrypt at rest.
    """)
    assert PITFALL not in _ids(art)
