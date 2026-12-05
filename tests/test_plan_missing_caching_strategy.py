"""Tests for PLAN-MISSING-CACHING-STRATEGY pitfall.

Fires when a plan.md with deployment vocabulary AND read-heavy/hot-data vocabulary
(read-heavy, read-intensive, frequently accessed/queried, query-heavy, hot data/path,
database contention/bottleneck, N+1 queries, millions of reads) has no caching strategy
(Redis, Memcached, CDN, CloudFront, Fastly, Akamai, Varnish, cache-aside, cache-control,
read replica, materialized view, etc.) anywhere in the non-fenced text.

Source: Kiro production-readiness gate (caching for read-heavy services),
        AWS Well-Architected Framework — Performance Efficiency Pillar,
        Google SRE Book Chapter 15 (Data Integrity: caching),
        Redis Labs / Memcached documentation.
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
# Firing cases — read-heavy vocab + deploy vocab, no caching silence
# ---------------------------------------------------------------------------

def test_fires_read_heavy_no_cache():
    """Plan describes read-heavy workload with no caching strategy."""
    art = _plan("""
        ## Deployment Plan
        Deploy the product catalog service to production.
        The service has a read-heavy workload: approximately 95% of all
        requests are reads against the product database.
        Logging shipped to Datadog. No data tier changes in this sprint.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_hot_data_no_cache():
    """Plan mentions hot data with no caching layer defined."""
    art = _plan("""
        ## Release Plan
        Deploy the recommendation engine to production this sprint.
        Hot data (top-1000 products per category) is queried by every
        page load. Database is PostgreSQL on RDS.
        Monitoring: Prometheus + Grafana.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_query_heavy_no_cache():
    """Plan describes a query-heavy service with no cache strategy."""
    art = _plan("""
        ## Deployment Checklist
        Deploy the analytics dashboard service.
        The reporting layer is query-heavy; each dashboard view
        executes 10–20 aggregate queries against the data warehouse.
        Deployment via Helm to EKS.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_database_contention_no_cache():
    """Plan notes database contention risk with no caching mitigation."""
    art = _plan("""
        ## Production Deployment
        Release the user-profile service to production.
        Current load testing shows database contention on the users table
        during peak hours. Scaling plan: add one RDS read node.
        No application-layer caching configured.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_frequently_accessed_no_cache():
    """Plan mentions frequently accessed data with no caching defined."""
    art = _plan("""
        ## Deployment Plan
        Deploy the configuration service.
        Frequently accessed configuration objects are fetched on every
        request to the API. Each microservice calls the config service
        at startup and on each HTTP request.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_millions_of_reads_no_cache():
    """Plan cites millions of reads per day with no caching strategy."""
    art = _plan("""
        ## Release Plan
        Deploy the content delivery API to production.
        The API serves millions of reads per day from a single
        PostgreSQL primary. Deployment target: ECS Fargate, 4 tasks.
        Alerting configured in PagerDuty.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_n_plus_one_queries_no_cache():
    """Plan mentions N+1 queries with no caching mitigation."""
    art = _plan("""
        ## Deployment Plan
        Deploy the order history service to production.
        Known issue: N+1 queries when loading order line items.
        Mitigation: batch loading will be addressed in a later sprint.
        Deploy as-is with monitoring for slow queries.
    """)
    assert _ids(art) == [PITFALL]


# ---------------------------------------------------------------------------
# Silent cases — caching vocabulary present or no trigger
# ---------------------------------------------------------------------------

def test_silent_redis_present():
    """Plan mentions Redis — silenced."""
    art = _plan("""
        ## Deployment Plan
        Deploy the product catalog service with a read-heavy workload.
        Redis (AWS ElastiCache) is used as the caching layer.
        Product records are cached for 10 minutes (TTL 600s).
    """)
    assert _ids(art) == []


def test_silent_memcached_present():
    """Plan mentions Memcached — silenced."""
    art = _plan("""
        ## Release Plan
        Deploy the session service to production.
        The service has a read-intensive access pattern.
        Memcached stores session data with 24 h TTL.
    """)
    assert _ids(art) == []


def test_silent_cdn_present():
    """Plan mentions CDN — silenced."""
    art = _plan("""
        ## Deployment Plan
        Deploy the static asset service.
        Hot data (images and stylesheets) are served via CDN.
        Invalidation triggered on each deployment.
    """)
    assert _ids(art) == []


def test_silent_cloudfront_present():
    """Plan mentions CloudFront — silenced."""
    art = _plan("""
        ## Release Checklist
        Deploy the media API with read-heavy traffic patterns.
        CloudFront distribution sits in front of S3 and the API origin.
        TTL per path: 1 h for media, 1 min for API responses.
    """)
    assert _ids(art) == []


def test_silent_cache_aside_present():
    """Plan mentions cache-aside pattern — silenced."""
    art = _plan("""
        ## Deployment Plan
        Deploy the inventory service to production.
        The service is query-heavy: inventory levels are read on every
        purchase. Cache-aside pattern with 60 s TTL is used for
        frequently read inventory records.
    """)
    assert _ids(art) == []


def test_silent_read_replica_present():
    """Plan mentions read replica — silenced."""
    art = _plan("""
        ## Production Release
        Deploy the reporting service. The service has a read-heavy workload.
        A PostgreSQL read replica handles all SELECT queries from the API.
        Writes go to the primary. Failover via Patroni.
    """)
    assert _ids(art) == []


def test_silent_elasticache_present():
    """Plan mentions ElastiCache — silenced."""
    art = _plan("""
        ## Deployment Plan
        Release the product search service.
        Millions of reads per day from the search index.
        ElastiCache for Redis caches top-query results (TTL 5 min).
    """)
    assert _ids(art) == []


def test_silent_cache_ttl_present():
    """Plan mentions cache TTL — silenced."""
    art = _plan("""
        ## Release Plan
        Deploy the pricing engine to production.
        Hot data (price tables) has cache TTL of 30 seconds.
        Deployment: blue/green via ECS.
    """)
    assert _ids(art) == []


def test_silent_no_deploy_vocab():
    """Plan without deployment vocabulary — deploy guard prevents false positives."""
    art = _plan("""
        ## Architecture Notes
        The system has a read-heavy profile; product catalog data is
        frequently accessed by all client applications.
        This document describes design principles only.
    """)
    assert _ids(art) == []


def test_silent_no_read_heavy_vocab():
    """Plan with deployment vocabulary but no read-heavy trigger — no finding."""
    art = _plan("""
        ## Deployment Plan
        Deploy the notification service to production this sprint.
        The service sends email and SMS alerts on user actions.
        Deployment via Helm chart; monitored with Prometheus.
    """)
    assert _ids(art) == []


def test_silent_spec_artifact():
    """Spec artifact — check is plan-only, skips."""
    art = _spec("""
        ## Deployment Plan
        Deploy the read-heavy product catalog to production.
        No caching strategy defined.
    """)
    assert _ids(art) == []


def test_silent_fenced_read_heavy_keyword():
    """Read-heavy keyword inside a fenced code block is not a trigger."""
    art = _plan("""
        ## Deployment Plan
        Deploy the backend API to production.

        ```yaml
        # read-heavy workload configuration example
        replicas: 4
        ```

        The service handles moderate write traffic; reads are infrequent.
    """)
    assert _ids(art) == []


def test_silent_varnish_present():
    """Plan mentions Varnish — silenced."""
    art = _plan("""
        ## Release Plan
        Deploy the news feed service to production.
        Database contention is expected during peak traffic.
        Varnish reverse-proxy cache is configured in front of the API.
    """)
    assert _ids(art) == []
