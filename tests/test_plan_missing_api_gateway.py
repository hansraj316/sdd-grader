"""Tests for PLAN-MISSING-API-GATEWAY pitfall.

Fires when a plan.md with deployment vocabulary AND microservices/service-mesh
vocabulary has no API gateway or ingress controller strategy anywhere in the
non-fenced text.

Source: Kiro production-readiness gate, Netflix/AWS microservices best practices,
        CNCF Cloud Native Landscape (Kong, Envoy, Traefik, Istio as standard ingress).
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_api_gateway
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-API-GATEWAY"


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
    return [f.pitfall_id for f in _plan_missing_api_gateway(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases — microservices vocab + deploy vocab, no gateway silence
# ---------------------------------------------------------------------------

def test_fires_microservices_no_gateway():
    """Plan describes microservices without any API gateway strategy."""
    art = _plan("""
        ## Deployment Plan
        Deploy the order management system to production this sprint.
        The system is built as microservices: user-service, order-service, payment-service.
        Each service will be deployed to Kubernetes.
        Services communicate over HTTP REST with retry logic.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_service_mesh_no_gateway():
    """Plan describes service mesh without mentioning API gateway."""
    art = _plan("""
        ## Deployment
        We will deploy our service mesh to production next week.
        The user-service will call order-service directly via service-to-service calls.
        No external entry point has been defined yet.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_sidecar_no_gateway():
    """Plan describes sidecar pattern without API gateway."""
    art = _plan("""
        ## Deployment Plan
        Deploy the platform to production on Monday.
        Each pod uses a sidecar for mTLS between services.
        Clients connect directly to individual service endpoints.
        No unified routing layer is planned.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_multiple_services_no_gateway():
    """Plan lists multiple services without naming an ingress."""
    art = _plan("""
        ## Release Plan
        Ship the platform to production in two weeks.
        We have multiple services: auth-service, catalog-service, checkout-service.
        Each service exposes its own public endpoint on a different port.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_distributed_system_no_gateway():
    """Plan describes distributed system architecture without gateway."""
    art = _plan("""
        ## Deployment
        Deploy distributed systems components to our production cluster.
        Services are deployed independently and scale horizontally.
        Inter-service calls are direct HTTP without a proxy layer.
    """)
    assert _ids(art) == [PITFALL]


def test_fires_linkerd_no_gateway():
    """Plan uses Linkerd for mesh but no API gateway."""
    art = _plan("""
        ## Deployment Plan
        We will deploy to production using Kubernetes with Linkerd for service mesh.
        Traffic between services is encrypted via Linkerd mTLS.
        External clients access services via NodePort — no gateway is configured.
    """)
    assert _ids(art) == [PITFALL]


# ---------------------------------------------------------------------------
# Silent cases — API gateway / ingress vocabulary present
# ---------------------------------------------------------------------------

def test_silent_kong():
    """Plan uses Kong as API gateway."""
    art = _plan("""
        ## Deployment Plan
        Deploy the microservices platform to production.
        Kong is the API gateway handling auth, rate-limiting, and routing.
        Traffic from external clients flows through Kong to backend services.
    """)
    assert _ids(art) == []


def test_silent_nginx_ingress():
    """Plan uses nginx ingress controller."""
    art = _plan("""
        ## Deployment Plan
        Deploy microservices to production on Kubernetes.
        The nginx ingress controller routes external traffic to services.
        TLS termination happens at the ingress layer.
    """)
    assert _ids(art) == []


def test_silent_aws_api_gateway():
    """Plan explicitly mentions AWS API Gateway."""
    art = _plan("""
        ## Deployment Plan
        Deploy the platform microservices to production.
        AWS API Gateway fronts all external-facing endpoints.
        Lambda and ECS services sit behind the gateway.
    """)
    assert _ids(art) == []


def test_silent_traefik():
    """Plan uses Traefik as ingress."""
    art = _plan("""
        ## Deployment
        Deploy the distributed system to production.
        Traefik handles ingress for all services in the cluster.
        Services are exposed via path-based routing through Traefik.
    """)
    assert _ids(art) == []


def test_silent_bff():
    """Plan uses BFF (Backend for Frontend) pattern."""
    art = _plan("""
        ## Deployment Plan
        Deploy microservices to production next sprint.
        The BFF aggregates calls from the mobile client to individual services.
        Backend for frontend handles auth and response shaping.
    """)
    assert _ids(art) == []


def test_silent_ingress_controller():
    """Plan mentions ingress controller generically."""
    art = _plan("""
        ## Deployment Plan
        Deploy to production on Kubernetes.
        Service mesh handles inter-service calls.
        An ingress controller routes traffic from the load balancer to pods.
    """)
    assert _ids(art) == []


def test_silent_envoy_gateway():
    """Plan uses Envoy as gateway."""
    art = _plan("""
        ## Deployment Plan
        Deploy microservices platform to production.
        Envoy gateway sits at the edge and routes to upstream services.
        mTLS is enforced between Envoy and each service.
    """)
    assert _ids(art) == []


def test_silent_reverse_proxy():
    """Plan mentions reverse proxy."""
    art = _plan("""
        ## Deployment Plan
        Deploy distributed system to production.
        A reverse proxy sits in front of all services.
        Traffic is load-balanced across service instances.
    """)
    assert _ids(art) == []


def test_silent_no_deploy_vocab():
    """Plan has microservices vocab but no deployment guard vocabulary."""
    art = _plan("""
        ## Architecture Overview
        The system is designed as microservices: user, order, and payment.
        Services communicate via REST and gRPC.
        This document describes design only, not operational concerns.
    """)
    assert _ids(art) == []


def test_silent_spec_artifact():
    """Check does not apply to spec artifacts."""
    art = _spec("""
        ## Requirements
        The system shall use microservices architecture.
        FR-001: The system shall deploy to production.
        No API gateway is mentioned here.
    """)
    assert _ids(art) == []


def test_silent_fenced_microservice_vocab():
    """Microservice vocab inside fenced code block does not trigger."""
    art = _plan("""
        ## Deployment Plan
        Deploy the platform to production.
        ```yaml
        # microservices manifest
        service: user-service
        ```
        The deployed app is a monolith with a single process and no distributed calls.
    """)
    assert _ids(art) == []


def test_silent_heading_only_trigger():
    """Microservice vocab only in headings does not trigger."""
    art = _plan("""
        ## Microservices Deployment
        Deploy the platform to production this sprint.
        All logic runs in a single process with no distributed components.
    """)
    assert _ids(art) == []
