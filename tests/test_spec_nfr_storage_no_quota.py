"""Tests for SPEC-NFR-STORAGE-NO-QUOTA pitfall check.

Fires when a normative requirement mentions storage or data volume without
a numeric quota or size limit (Canon Volere Scale/Meter/Must;
ISO 29148 §5.2.5(i); QVscribe QV-104).
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_nfr_storage_no_quota
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "SPEC-NFR-STORAGE-NO-QUOTA"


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
    return [f.pitfall_id for f in _spec_nfr_storage_no_quota(art, CATALOG)]


# ---------------------------------------------------------------------------
# FIRE cases — storage/data-volume claim with no numeric limit
# ---------------------------------------------------------------------------

def test_fire_storage_capacity():
    """'storage capacity' with no number fires."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall provide adequate storage capacity for all users.
    """)
    assert PITFALL in _ids(art)


def test_fire_data_volume():
    """'data volume' with no number fires."""
    art = _spec("""
        ## Requirements

        - NFR-002: The system must handle large data volumes efficiently.
    """)
    assert PITFALL in _ids(art)


def test_fire_disk_usage():
    """'disk usage' with no number fires."""
    art = _spec("""
        ## Non-Functional Requirements

        - NFR-003: The system shall minimise disk usage across all services.
    """)
    assert PITFALL in _ids(art)


def test_fire_database_size():
    """'database size' with no number fires."""
    art = _spec("""
        ## Requirements

        - NFR-004: The system shall manage database size within operational limits.
    """)
    assert PITFALL in _ids(art)


def test_fire_file_storage():
    """'file storage' with no number fires."""
    art = _spec("""
        ## Requirements

        - NFR-005: The platform shall provide secure file storage for uploaded documents.
    """)
    assert PITFALL in _ids(art)


def test_fire_object_storage():
    """'object storage' with no number fires."""
    art = _spec("""
        ## Requirements

        - NFR-006: The system must use object storage for media assets.
    """)
    assert PITFALL in _ids(art)


def test_fire_multiple_lines():
    """Two storage claims without numbers → two findings."""
    art = _spec("""
        ## Requirements

        - NFR-007: The system shall provide sufficient storage capacity.
        - NFR-008: The database size shall remain manageable under normal load.
    """)
    assert _ids(art).count(PITFALL) == 2


# ---------------------------------------------------------------------------
# SILENT cases — numeric quota or size present silences the check
# ---------------------------------------------------------------------------

def test_silent_storage_capacity_with_gb():
    """Explicit GB quota → silent."""
    art = _spec("""
        ## Requirements

        - NFR-001: The system shall provide storage capacity of up to 500 GB per tenant.
    """)
    assert PITFALL not in _ids(art)


def test_silent_data_volume_with_tb():
    """Explicit TB target → silent."""
    art = _spec("""
        ## Requirements

        - NFR-002: The system must handle data volumes up to 10 TB.
    """)
    assert PITFALL not in _ids(art)


def test_silent_file_storage_with_mb():
    """Per-file MB limit → silent."""
    art = _spec("""
        ## Requirements

        - NFR-003: The platform shall provide file storage with a maximum upload size of 100 MB.
    """)
    assert PITFALL not in _ids(art)


def test_silent_storage_quota_keyword():
    """'quota' keyword → silent."""
    art = _spec("""
        ## Requirements

        - NFR-004: The system shall enforce a storage quota per user account.
    """)
    assert PITFALL not in _ids(art)


def test_silent_per_user_storage():
    """'per user' phrase → silent."""
    art = _spec("""
        ## Requirements

        - NFR-005: The system shall provide blob storage per user with defined limits.
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_normative_line():
    """Non-normative prose line (no shall/must/NFR-) → silent."""
    art = _spec("""
        ## Background

        The platform uses object storage for all media assets and large files.
    """)
    assert PITFALL not in _ids(art)


def test_silent_in_fenced_block():
    """Storage claim inside a fenced code block → silent."""
    art = _spec("""
        ## Requirements

        ```
        NFR-006: The system shall provide adequate storage capacity.
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_plan_artifact():
    """Plan artifact → check does not apply."""
    art = _plan("NFR-001: The system shall provide adequate storage capacity.")
    assert PITFALL not in _ids(art)


def test_silent_data_retention_keyword():
    """'data retention' keyword → silent."""
    art = _spec("""
        ## Requirements

        - NFR-007: The system shall manage disk usage according to data retention policies.
    """)
    assert PITFALL not in _ids(art)


def test_silent_digit_on_line():
    """Any digit on the line → silent."""
    art = _spec("""
        ## Requirements

        - NFR-008: The system shall support file storage for up to 1,000,000 files.
    """)
    assert PITFALL not in _ids(art)


# ---------------------------------------------------------------------------
# Bug-fix regression tests (#389, #390)
# ---------------------------------------------------------------------------

def test_silent_encryption_data_at_rest():
    """'data at rest' in an encryption NFR must NOT fire (bug #389: false positive)."""
    art = _spec("""
        ## Requirements

        - NFR-010: The system shall encrypt data at rest with AES-256.
    """)
    assert PITFALL not in _ids(art)


def test_silent_data_at_rest_with_tls():
    """'data at rest' paired with TLS → silent (encryption context, not storage volume)."""
    art = _spec("""
        ## Requirements

        - NFR-011: The system shall protect data at rest and in transit using TLS 1.3.
    """)
    assert PITFALL not in _ids(art)


def test_silent_storage_capacity_with_kb():
    """Explicit KB quota → silent (bug #390: KB missing from silence regex)."""
    art = _spec("""
        ## Requirements

        - NFR-012: The device shall provide storage capacity of 512 KB per session.
    """)
    assert PITFALL not in _ids(art)


def test_silent_storage_capacity_with_kib():
    """Explicit KiB quota → silent (bug #390: KiB missing from silence regex)."""
    art = _spec("""
        ## Requirements

        - NFR-013: The firmware shall use at most 256 KiB of flash storage.
    """)
    assert PITFALL not in _ids(art)


def test_fire_storage_capacity_no_number_still_fires():
    """Plain 'storage capacity' with no number still fires after the bug fixes."""
    art = _spec("""
        ## Requirements

        - NFR-014: The system shall provide adequate storage capacity.
    """)
    assert PITFALL in _ids(art)
