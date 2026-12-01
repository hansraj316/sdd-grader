"""Tests for PLAN-MISSING-DATA-BACKUP-VERIFY pitfall.

Fires when a deployment plan mentions a backup strategy (backup, snapshot, pg_dump,
etc.) but provides no vocabulary for restore verification or recovery testing.

Sources: Kiro production-readiness (backup restore tested); NIST SP 800-34 Rev.1 §3.4.3;
CNCF Production Readiness Review checklist.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_data_backup_verify
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-DATA-BACKUP-VERIFY"


def _plan(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _spec(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _ids(art: Artifact) -> list[str]:
    return [f.pitfall_id for f in _plan_missing_data_backup_verify(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases
# ---------------------------------------------------------------------------


def test_fires_backup_no_restore_test():
    """Plan mentions daily backup but no restore-verification vocabulary."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service to production.

        ## Backup

        Daily backup to S3 with 30-day retention.
    """)
    assert PITFALL in _ids(art)


def test_fires_snapshot_no_recovery_test():
    """Plan mentions snapshot but no recovery testing."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy to Kubernetes cluster.

        We take daily snapshots of the database volume.
        Snapshots are retained for 7 days.
    """)
    assert PITFALL in _ids(art)


def test_fires_pg_dump_no_verify():
    """Plan mentions pg_dump but no backup verification."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the application to AWS.

        A pg_dump job runs nightly to S3.
    """)
    assert PITFALL in _ids(art)


def test_fires_velero_no_drill():
    """Plan mentions Velero backup but no restore drill."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Kubernetes deployment with Velero for cluster backup.
        Backups stored in GCS bucket.
    """)
    assert PITFALL in _ids(art)


def test_fires_restic_no_recovery_validation():
    """Plan uses restic backup but no recovery validation."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the microservice to production.
        Restic is used for filesystem backup of persistent volumes.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Silent cases
# ---------------------------------------------------------------------------


def test_silent_restore_test_present():
    """Plan mentions backup AND restore test — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service to production.

        ## Backup

        Daily backup to S3. Monthly restore test to staging validates backup integrity.
    """)
    assert PITFALL not in _ids(art)


def test_silent_recovery_test_present():
    """Plan mentions recovery test — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the application.

        Daily backup with automated recovery test run weekly.
    """)
    assert PITFALL not in _ids(art)


def test_silent_pitr_present():
    """Plan mentions PITR — restore verification implied."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Production deployment with RDS.

        Automated backups enabled with PITR and 7-day retention.
    """)
    assert PITFALL not in _ids(art)


def test_silent_restore_procedure_present():
    """Plan documents a restore procedure — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy to production environment.

        ## Backup Strategy

        Daily snapshot stored in S3.
        Restore procedure documented in runbook: restore from snapshot takes ~15 min.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_backup_vocab():
    """Plan has no backup vocabulary — different pitfall (PLAN-NO-BACKUP-STRATEGY)."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service using Docker Compose.
        PostgreSQL database on managed RDS.
        Monitoring via CloudWatch.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_vocab():
    """Document without deployment vocabulary — guard should prevent firing."""
    art = _plan("""
        # Architecture Notes

        We plan to use daily backup of the database.
        This is a pure design document.
    """)
    assert PITFALL not in _ids(art)


def test_silent_fenced_block_backup():
    """Backup mention inside fenced code block — should not trigger."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service to production.

        ```bash
        # run backup
        pg_dump mydb > backup.sql
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_heading_backup():
    """'backup' in a heading line only — heading exclusion prevents trigger."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service to production.

        ## Backup

        No further details here.
    """)
    assert PITFALL not in _ids(art)


def test_silent_spec_artifact():
    """Spec artifact — pitfall applies to plan only."""
    art = _spec("""
        # Spec

        ## Deployment

        Deploy the service. Daily backup to S3.
    """)
    assert PITFALL not in _ids(art)


def test_silent_dr_drill_present():
    """Plan mentions DR drill — counts as restore verification."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy to production.

        Daily backup to S3. DR drill conducted quarterly to verify restore capability.
    """)
    assert PITFALL not in _ids(art)
