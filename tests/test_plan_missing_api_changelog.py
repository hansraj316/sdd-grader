"""Tests for PLAN-MISSING-API-CHANGELOG pitfall.

Fires when a deployment plan describes a versioned or breaking-change API (v1/v2,
deprecations, backward-compat notes) but provides no changelog or consumer migration
guide.

Sources: Semver.org; Google API Design Guide §Versioning; Zalando RESTful API Guidelines
#deprecation; Kiro consumer-notification gate.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_api_changelog
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-API-CHANGELOG"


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
    return [f.pitfall_id for f in _plan_missing_api_changelog(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases
# ---------------------------------------------------------------------------


def test_fires_v2_no_changelog():
    """Plan mentions v2 API but no changelog or migration guide."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy v2 of the payments service to Kubernetes.
        The v1 endpoint is still available temporarily.
        Update the load balancer to route to the new pods.
    """)
    assert PITFALL in _ids(art)


def test_fires_breaking_change_no_migration():
    """Plan announces a breaking change with no migration guide."""
    art = _plan("""
        # Deployment Plan

        ## Release

        This release introduces a breaking change to the user profile response schema.
        Deploy the updated service and run database migrations.
    """)
    assert PITFALL in _ids(art)


def test_fires_deprecation_no_policy():
    """Plan mentions deprecation of an endpoint but no deprecation notice or sunset."""
    art = _plan("""
        # Deployment

        Deploy version 3 of the billing API.
        The old deprecated endpoint will continue to work for now.
        Run the standard deployment checklist.
    """)
    assert PITFALL in _ids(art)


def test_fires_backward_compat_no_guide():
    """Plan mentions backward compat concern but no migration path."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        Deploy service to production. This version is not backward compatible
        with the previous release. All pods will be restarted rolling.
    """)
    assert PITFALL in _ids(art)


def test_fires_api_migration_no_guide():
    """Plan uses 'api migration' vocabulary but no migration guide."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        Deploy the api migration alongside the new backend service.
        Scale to 3 replicas in production.
    """)
    assert PITFALL in _ids(art)


def test_fires_major_version_no_changelog():
    """Plan references a major version bump with no changelog."""
    art = _plan("""
        # Deployment Plan

        ## Release

        This is a major version release. Deploy the updated microservice
        to production and update DNS.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Silent cases
# ---------------------------------------------------------------------------


def test_silent_changelog_present():
    """Plan has v2 vocabulary and a changelog reference — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        Deploy v2 of the payments API to production.
        See CHANGELOG.md for all breaking changes and migration steps.
    """)
    assert PITFALL not in _ids(art)


def test_silent_migration_guide_present():
    """Plan has breaking change and a migration guide reference."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        This release contains a breaking change to the response schema.
        Refer to docs/migration-guide.md for upgrade instructions.
        Deploy to staging first, then production.
    """)
    assert PITFALL not in _ids(art)


def test_silent_upgrade_guide_present():
    """Plan has v2 and an upgrade guide."""
    art = _plan("""
        # Deployment Plan

        ## Release

        Deploy v2 of the billing service.
        An upgrade guide has been published to the developer portal.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_version_vocab():
    """Plan has no versioning or breaking-change vocabulary — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the user service to AWS ECS with Fargate.
        Run database migrations and restart pods.
        Monitor error rates after deployment.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_guard():
    """Document has v2 vocabulary but no deploy-guard vocabulary — should not fire."""
    art = _plan("""
        # Notes

        The v2 API design is under review.
        Still in the planning and design phase.
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_breaking_noted():
    """Plan explicitly states non-breaking change — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        Deploy v2 of the search API to production.
        This is a non-breaking change; v1 clients are unaffected.
        Scale to 5 replicas.
    """)
    assert PITFALL not in _ids(art)


def test_silent_release_notes_present():
    """Plan has v2 and release notes — should not fire."""
    art = _plan("""
        # Deployment Plan

        ## Release

        Deploy v2 of the notification service.
        Full release notes are available at docs/release-notes.md.
    """)
    assert PITFALL not in _ids(art)


def test_silent_fenced_version_vocab():
    """Version vocabulary inside a fenced block should not trigger the check."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the service to production with the following config:

        ```yaml
        image: myapp:v2
        breaking_change: true
        ```

        No versioning changes in this release.
    """)
    assert PITFALL not in _ids(art)


def test_silent_spec_artifact():
    """Check only fires for plan artifacts, not spec."""
    art = _spec("""
        # Spec

        ## Deployment

        This v2 API spec contains a breaking change to user endpoints.
        No migration guide needed here.
    """)
    assert PITFALL not in _ids(art)


def test_silent_deprecation_policy_present():
    """Plan has deprecation vocab but also has a deprecation policy — silent."""
    art = _plan("""
        # Deployment Plan

        ## Deploy

        Deploy the deprecated v1 endpoint wrapper.
        The deprecation policy specifies a 6-month sunset window.
        Deploy to production cluster.
    """)
    assert PITFALL not in _ids(art)
