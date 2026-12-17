"""Tests for SPEC-NFR-COMPLIANCE-NO-STANDARD pitfall.

Fires when a spec requirement line asserts compliance/conformance without
naming a specific standard (PCI-DSS, GDPR, HIPAA, ISO NNNNN, WCAG, etc.).

Guard: spec artifact, ≥2 non-fenced FR-/NFR- lines.

Sources: IBM RQA verifiability; ISO/IEC/IEEE 29148:2018 §5.2.5(c); QVscribe.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_nfr_compliance_no_standard
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "SPEC-NFR-COMPLIANCE-NO-STANDARD"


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
    return [f.pitfall_id for f in _spec_nfr_compliance_no_standard(art, CATALOG)]


# ── fires cases ──────────────────────────────────────────────────────────────


def test_fires_compliant_no_standard():
    """'shall be compliant with applicable regulations' — no standard named → fires."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall allow users to log in.
        - NFR-001: The system shall be compliant with applicable regulations.
    """)
    assert PITFALL in _ids(art)


def test_fires_conform_no_standard():
    """'shall conform to regulatory requirements' — no standard named → fires."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall export data.
        - NFR-001: The system shall conform to regulatory requirements.
    """)
    assert PITFALL in _ids(art)


def test_fires_comply_no_standard():
    """'must comply with all regulations' — no standard named → fires."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall allow file uploads.
        - NFR-001: The system must comply with all applicable regulations.
    """)
    assert PITFALL in _ids(art)


def test_fires_compliance_noun_no_standard():
    """'regulatory compliance required' — no standard named → fires."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall process payments.
        - NFR-001: Regulatory compliance is required for all data handling.
    """)
    assert PITFALL in _ids(art)


def test_fires_aggregate_one_finding():
    """Multiple vague compliance lines produce a single aggregate finding."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall process payments.
        - NFR-001: The system shall be compliant with industry standards.
        - NFR-002: The system shall conform to regulatory requirements.
    """)
    findings = _spec_nfr_compliance_no_standard(art, CATALOG)
    assert len(findings) == 1
    assert findings[0].pitfall_id == PITFALL


# ── silent cases ─────────────────────────────────────────────────────────────


def test_silent_pci_dss_named():
    """'shall be PCI-DSS Level 1 compliant' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall process payments.
        - NFR-001: The system shall be PCI-DSS Level 1 compliant.
    """)
    assert PITFALL not in _ids(art)


def test_silent_gdpr_named():
    """'shall conform to GDPR' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall store user data.
        - NFR-001: The system shall conform to GDPR data subject rights requirements.
    """)
    assert PITFALL not in _ids(art)


def test_silent_hipaa_named():
    """'shall comply with HIPAA' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall store patient records.
        - NFR-001: The system shall comply with HIPAA Privacy Rule requirements.
    """)
    assert PITFALL not in _ids(art)


def test_silent_wcag_named():
    """'shall be WCAG 2.1 AA compliant' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall render a UI.
        - NFR-001: The system shall be WCAG 2.1 AA compliant.
    """)
    assert PITFALL not in _ids(art)


def test_silent_iso_27001_named():
    """'shall conform to ISO 27001' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall store customer data.
        - NFR-001: The system shall conform to ISO 27001 information security requirements.
    """)
    assert PITFALL not in _ids(art)


def test_silent_soc2_named():
    """'shall be SOC 2 Type II compliant' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall handle customer data.
        - NFR-001: The system shall be SOC 2 Type II compliant.
    """)
    assert PITFALL not in _ids(art)


def test_silent_nist_named():
    """'shall comply with NIST 800-53' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall store classified data.
        - NFR-001: The system shall comply with NIST 800-53 security controls.
    """)
    assert PITFALL not in _ids(art)


def test_silent_guard_fewer_than_two_req_lines():
    """Only 1 FR line (guard: ≥2 non-fenced FR-/NFR- lines not met) → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall be compliant with applicable regulations.
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_spec_artifact():
    """Check only applies to spec artifacts."""
    art = _plan("""
        ## Requirements

        - FR-001: The system shall process payments.
        - NFR-001: The system shall be compliant with applicable regulations.
    """)
    assert PITFALL not in _ids(art)


def test_silent_in_fenced_block():
    """Compliance lines inside a fenced code block are ignored."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall export data.
        - NFR-001: Performance shall be measured.

        ```
        NFR-002: The system shall be compliant with applicable regulations.
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_owasp_named():
    """'comply with OWASP Top 10' — standard named → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall handle authentication.
        - NFR-001: The system shall comply with OWASP Top 10 recommendations.
    """)
    assert PITFALL not in _ids(art)


def test_fires_app_word_not_silenced():
    """'The app shall be compliant' — 'app' is not a standard name → fires."""
    art = _spec("""
        ## Requirements

        - FR-001: The app shall process payments.
        - NFR-001: The app shall be compliant with applicable regulations.
    """)
    findings = _spec_nfr_compliance_no_standard(art, CATALOG)
    assert len(findings) == 1
    assert findings[0].pitfall_id == PITFALL


def test_silent_iso_iec_joint_designation():
    """'shall comply with ISO/IEC 27001:2022' — joint ISO/IEC designation → silent."""
    art = _spec("""
        ## Requirements

        - FR-001: The system shall store customer data.
        - NFR-001: The system shall comply with ISO/IEC 27001:2022.
    """)
    assert PITFALL not in _ids(art)
