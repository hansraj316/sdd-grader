"""Unit tests for TASKS-MISSING-DEPLOYMENT-TASK pitfall."""

from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _tasks_missing_deployment_task
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "TASKS-MISSING-DEPLOYMENT-TASK"


def _tasks(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="tasks.md",
        type=ArtifactType.TASKS,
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


def ids(findings):
    return [f.pitfall_id for f in findings]


# ── fires ────────────────────────────────────────────────────────────────────


def test_fires_five_impl_tasks_no_deployment():
    """5 implementation tasks with no deployment task → fires."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing middleware
        - [ ] T03 [US2] Create user profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Wire up email notifications
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL in ids(findings)


def test_fires_ten_tasks_no_deployment():
    """10 implementation tasks with no deployment task → fires."""
    raw = "## Tasks\n\n"
    for i in range(1, 11):
        raw += f"- [ ] T{i:02d} [US1] Implement feature {i}\n"
    art = _tasks(raw)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL in ids(findings)


def test_fires_deploy_vocab_in_prose_only():
    """Deploy word in prose (not task line) does not silence the check."""
    art = _tasks("""
        ## Tasks

        Deployment will happen through the CI/CD pipeline.

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Wire up email notifications
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL in ids(findings)


def test_fires_deploy_vocab_in_heading_only():
    """Deploy mention in heading only (not T## task line) does not silence."""
    art = _tasks("""
        ## Deployment Plan

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Wire up email notifications
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL in ids(findings)


def test_fires_exactly_once():
    """Finding is emitted exactly once regardless of task count."""
    raw = "## Tasks\n\n"
    for i in range(1, 9):
        raw += f"- [ ] T{i:02d} [US1] Build feature {i}\n"
    art = _tasks(raw)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert ids(findings).count(PITFALL) == 1


# ── silent ───────────────────────────────────────────────────────────────────


def test_silent_fewer_than_five_tasks():
    """Only 4 T## tasks — threshold not met → silent."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_deploy_word():
    """A T## task line containing 'deploy' silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US1] Deploy the feature to staging environment
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_release_word():
    """A T## task with 'release' silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US1] Create release branch and tag v1.0.0
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_rollout():
    """A T## task with 'rollout' silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Gradual rollout to 10% of users
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_ship():
    """A T## task with 'ship' silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Ship the new API and notify consumers
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_launch():
    """A T## task with 'launch' silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Launch feature to production after sign-off
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_zero_tasks():
    """No T## tasks at all → threshold not met → silent."""
    art = _tasks("""
        ## Tasks

        No task items here yet.
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_wrong_artifact_type():
    """Spec artifact with T## lines → not a tasks artifact → silent."""
    content = "\n".join(
        f"- [ ] T{i:02d} [US1] Implement feature {i}" for i in range(1, 7)
    )
    art = _spec(content)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_fenced_tasks_not_counted_for_threshold():
    """Real tasks count < 5 when most are inside a fenced block → silent."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login
        - [ ] T02 [US1] Add hashing

        ```
        - [ ] T03 [US2] Create page
        - [ ] T04 [US2] Add migrations
        - [ ] T05 [US3] Wire notifications
        ```
    """)
    # Only 2 non-fenced T## tasks → threshold not met → silent
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_deployment_noun():
    """A T## task with 'deployment' (noun form) silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US1] Coordinate deployment with the ops team
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_deploying():
    """A T## task with 'deploying' (gerund form) silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US1] Finish deploying the feature to production
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)


def test_silent_task_with_roll_out_spaced():
    """A T## task with 'roll out' (space-separated) silences the check."""
    art = _tasks("""
        ## Tasks

        - [ ] T01 [US1] Implement login endpoint
        - [ ] T02 [US1] Add password hashing
        - [ ] T03 [US2] Create profile page
        - [ ] T04 [US2] Add database migrations
        - [ ] T05 [US3] Roll out the feature to production
    """)
    findings = _tasks_missing_deployment_task(art, CATALOG)
    assert PITFALL not in ids(findings)
