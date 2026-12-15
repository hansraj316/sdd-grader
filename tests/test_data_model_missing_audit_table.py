"""Tests for DATA-MODEL-MISSING-AUDIT-TABLE pitfall.

Fires when a data-model artifact has ≥3 entities but no entity whose name
suggests a dedicated audit log, change log, or activity log table.

Sources: GDPR Art.30; SOC 2 CC7.2; ISO 27001 A.12.4.3; CQRS event-sourcing.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _data_model_missing_audit_table
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "DATA-MODEL-MISSING-AUDIT-TABLE"


def _dm(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="data-model.md",
        type=ArtifactType.DATA_MODEL,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _ids(art: Artifact) -> list[str]:
    return [f.pitfall_id for f in _data_model_missing_audit_table(art, CATALOG)]


# ---------------------------------------------------------------------------
# Should FIRE
# ---------------------------------------------------------------------------


def test_fires_three_entities_no_audit():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
    """)
    assert PITFALL in _ids(art)


def test_fires_four_entities_no_audit():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### Payment
        | id | UUID | PK |
    """)
    assert PITFALL in _ids(art)


def test_fires_five_entities_no_audit():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### Cart
        | id | UUID | PK |
        ### Session
        | id | UUID | PK |
    """)
    assert PITFALL in _ids(art)


def test_fires_no_entity_named_log():
    """Entity named 'EventSource' should not silence the check."""
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### EventSource
        | id | UUID | PK |
    """)
    assert PITFALL in _ids(art)


def test_fires_entity_named_log_only():
    """Entity named 'Log' alone (no audit/change/activity qualifier) fires."""
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Log
        | id | UUID | PK |
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Should NOT FIRE
# ---------------------------------------------------------------------------


def test_silent_with_audit_log_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### AuditLog
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_change_log_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### ChangeLog
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_activity_log_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### ActivityLog
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_event_log_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### EventLog
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_audit_trail_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### AuditTrail
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_fewer_than_three_entities():
    """Only 2 entities — below the guard threshold."""
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_data_model_artifact():
    raw = textwrap.dedent("""
        ## Plan
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
    """).strip()
    art = Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_with_mutation_log_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### MutationLog
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_audit_record_entity():
    art = _dm("""
        # Data Model
        ### User
        | id | UUID | PK |
        ### Order
        | id | UUID | PK |
        ### Product
        | id | UUID | PK |
        ### AuditRecord
        | id | UUID | PK |
    """)
    assert PITFALL not in _ids(art)
