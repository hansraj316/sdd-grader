"""Tests for PLAN-MISSING-CACHING-STRATEGY pitfall check.

Fires when a deployment plan describes read-heavy data access patterns
(database reads, frequent queries, high-traffic endpoints) but names no
caching strategy (ISO/IEC 25010 §8.4; Kiro performance readiness).
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_caching_strategy
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-CACHING-STRATEGY"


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
    return [f.pitfall_id for f in _plan_missing_caching_strategy(art, CATALOG)]


# ---------------------------------------------------------------------------
# FIRE cases
# ---------------------------------------------------------------------------

def test_fire_database_reads():
    """'database reads' with no cache vocab fires."""
    art = _plan("""
        ## Deployment

        The service runs on Kubernetes. It performs database reads on every
        API request to fetch user profiles.
    """)
    assert PITFALL in _ids(art)


def test_fire_read_heavy():
    """'read-heavy' with no cache vocab fires."""
    art = _plan("""
        ## Deployment

        The application is deployed as a Docker container. The workload is
        read-heavy, with most operations fetching product data from PostgreSQL.
    """)
    assert PITFALL in _ids(art)


def test_fire_high_traffic():
    """'high-traffic' with no cache vocab fires."""
    art = _plan("""
        ## Infrastructure

        The service handles high-traffic search requests backed by PostgreSQL.
        Deployed via Kubernetes Deployment with 3 replicas.
    """)
    assert PITFALL in _ids(art)


def test_fire_repeated_queries():
    """'repeated queries' with no cache vocab fires."""
    art = _plan("""
        ## Deployment

        docker-compose is used for local development. In production,
        repeated queries for user preferences hit the database on every page load.
    """)
    assert PITFALL in _ids(art)


def test_fire_frequently_accessed():
    """'frequently accessed' with no cache vocab fires."""
    art = _plan("""
        ## Deployment

        The service is containerized. Frequently accessed configuration
        data is retrieved from the database on each request.
    """)
    assert PITFALL in _ids(art)


def test_fire_data_retrieval():
    """'data retrieval' with no cache vocab fires."""
    art = _plan("""
        ## Infrastructure

        Kubernetes deployment with 2 replicas. The API relies on data retrieval
        from PostgreSQL for every dashboard render.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# SILENT cases
# ---------------------------------------------------------------------------

def test_silent_redis_present():
    """Redis mentioned → silent."""
    art = _plan("""
        ## Deployment

        The service runs on Kubernetes. Database reads for user profiles
        are served from a Redis cache with a 5-minute TTL.
    """)
    assert PITFALL not in _ids(art)


def test_silent_caching_mentioned():
    """'caching' keyword → silent."""
    art = _plan("""
        ## Infrastructure

        Kubernetes deployment. The read-heavy workload is handled via
        a caching layer in front of PostgreSQL.
    """)
    assert PITFALL not in _ids(art)


def test_silent_memcached():
    """Memcached present → silent."""
    art = _plan("""
        ## Deployment

        The service handles high-traffic requests. Frequently accessed
        product data is served from Memcached to reduce database load.
    """)
    assert PITFALL not in _ids(art)


def test_silent_elasticache():
    """ElastiCache → silent."""
    art = _plan("""
        ## Deployment

        Kubernetes on AWS. Database reads for session data are offloaded
        to AWS ElastiCache (Redis) with 10-minute TTL.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_vocab():
    """No deploy vocabulary → guard fails → silent."""
    art = _plan("""
        ## Overview

        The service performs database reads on every request to fetch
        user profiles. This is read-heavy.
    """)
    assert PITFALL not in _ids(art)


def test_silent_in_fenced_block():
    """Trigger in fenced code block → silent."""
    art = _plan("""
        ## Deployment

        docker-compose is used for local development. The following shows an example:

        ```sql
        SELECT * FROM products WHERE id = $1;
        database reads handled here
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_spec_artifact():
    """Spec artifact → check does not apply."""
    art = _spec("The system performs database reads on every request.")
    assert PITFALL not in _ids(art)


def test_silent_heading_line():
    """Trigger word in a heading line → silent."""
    art = _plan("""
        ## Deployment

        docker-compose is used for local development.

        ## High-Traffic Considerations

        The API endpoints use connection pooling via PgBouncer.
    """)
    assert PITFALL not in _ids(art)


def test_silent_cache_control():
    """Cache-Control header mention → silent."""
    art = _plan("""
        ## Deployment

        Kubernetes deployment. The API has high-traffic endpoints that return
        static assets with Cache-Control: max-age=86400 headers via CloudFront.
    """)
    assert PITFALL not in _ids(art)


def test_silent_write_through():
    """Write-through cache pattern → silent."""
    art = _plan("""
        ## Infrastructure

        Kubernetes with 3 replicas. The service uses database reads
        with a write-through caching pattern to keep data fresh.
    """)
    assert PITFALL not in _ids(art)
