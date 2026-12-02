"""Tests for PLAN-MISSING-ACCESSIBILITY-TESTING pitfall.

Fires when a browser-facing deployment plan (SPA/React/Vue/Angular/Next.js/Nuxt/frontend)
has no accessibility testing strategy (axe, pa11y, Lighthouse, screen reader, keyboard
navigation).

Sources: WCAG 2.1, Section 508, Tessl deployment checklist, ISO/IEC 25010 s4.1.5 Usability.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_accessibility_testing
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-ACCESSIBILITY-TESTING"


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
    return [f.pitfall_id for f in _plan_missing_accessibility_testing(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases
# ---------------------------------------------------------------------------


def test_fires_react_no_a11y():
    """React SPA plan with no accessibility testing strategy fires."""
    art = _plan("""
        # Deployment Plan

        ## Deployment

        Deploy the React frontend to Vercel.
        The SPA communicates with the backend API over HTTPS.
        CI pipeline runs lint and unit tests.
    """)
    assert PITFALL in _ids(art)


def test_fires_angular_no_a11y():
    """Angular app plan with no accessibility testing fires."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        1. Build the Angular frontend application.
        2. Push Docker image to ECR.
        3. Deploy to ECS Fargate cluster.
    """)
    assert PITFALL in _ids(art)


def test_fires_vue_no_a11y():
    """Vue frontend plan with no a11y strategy fires."""
    art = _plan("""
        # Infrastructure

        Deploy to AWS CloudFront.
        Vue frontend is built with Vite and hosted on S3.
        No WCAG testing planned.
    """)
    assert PITFALL in _ids(art)


def test_fires_nextjs_no_a11y_audit():
    """Next.js plan with no accessibility audit fires."""
    art = _plan("""
        ## Deployment Plan

        Deploy Next.js to Vercel edge runtime.
        Frontend uses SWR for data fetching.
        SSR pages render server-side.
    """)
    assert PITFALL in _ids(art)


def test_fires_spa_no_a11y():
    """Generic SPA deployment with no a11y testing fires."""
    art = _plan("""
        ## Deployment

        Deploy SPA to CDN.
        The SPA uses REST APIs for data.
        CSRF protection via SameSite cookies.
    """)
    assert PITFALL in _ids(art)


def test_fires_web_client_no_a11y():
    """Web client plan with no a11y testing fires."""
    art = _plan("""
        ## Production Setup

        Deploy web client to production.
        The web client fetches data from /api endpoints.
        CSP header set by Nginx.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Silent cases
# ---------------------------------------------------------------------------


def test_silent_axe_core():
    """axe-core in plan silences the check."""
    art = _plan("""
        ## Deployment

        Deploy React frontend to Vercel.
        Accessibility testing: jest-axe runs axe-core assertions on all pages.
        WCAG 2.1 AA compliance enforced in CI.
    """)
    assert PITFALL not in _ids(art)


def test_silent_pa11y():
    """pa11y mention silences the check."""
    art = _plan("""
        ## Deployment

        Deploy Angular app to EC2.
        pa11y CI runs on every pull request and blocks on errors.
        WCAG 2.1 Level AA is the target.
    """)
    assert PITFALL not in _ids(art)


def test_silent_lighthouse_audit():
    """Lighthouse audit mention silences the check."""
    art = _plan("""
        ## Deployment

        Deploy Next.js to Vercel.
        Lighthouse audit score gate: accessibility must be >= 90.
    """)
    assert PITFALL not in _ids(art)


def test_silent_accessibility_testing_phrase():
    """'accessibility testing' phrase silences the check."""
    art = _plan("""
        ## Deployment

        Deploy Vue frontend to S3/CloudFront.
        Accessibility testing: cypress-axe runs against each page in CI.
    """)
    assert PITFALL not in _ids(art)


def test_silent_a11y_audit():
    """'a11y audit' phrase silences the check."""
    art = _plan("""
        ## Deployment

        Deploy SPA to Netlify.
        a11y audit performed each sprint using Deque axe DevTools.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_vocab():
    """Plan without deploy vocabulary does not fire."""
    art = _plan("""
        ## Architecture

        The React components use Redux for state management.
        State is managed in a Flux store.
        Components communicate via event bus.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_browser_vocab():
    """Plan without browser-facing vocab does not fire."""
    art = _plan("""
        ## Deployment

        Deploy Python microservice to Kubernetes.
        gRPC endpoints serve internal services only.
        No web UI is provided.
    """)
    assert PITFALL not in _ids(art)


def test_silent_fenced_browser_vocab():
    """Browser vocab inside fenced code block does not trigger."""
    art = _plan("""
        ## Deployment

        Deploy backend to AWS.
        ```bash
        npm run build  # builds React app
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_screen_reader_testing():
    """'screen reader testing' phrase silences the check."""
    art = _plan("""
        ## Deployment

        Deploy frontend SPA to Vercel.
        Screen reader testing with VoiceOver performed before each release.
    """)
    assert PITFALL not in _ids(art)


def test_silent_automated_accessibility():
    """'automated accessibility' phrase silences the check."""
    art = _plan("""
        ## Production Deployment

        Deploy Angular app to GCP Cloud Run.
        Automated accessibility checks run via Deque in CI.
    """)
    assert PITFALL not in _ids(art)
