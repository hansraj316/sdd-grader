"""Tests for PLAN-NO-OUTPUT-SANITIZATION pitfall.

Fires when a deployment plan describes a browser-facing application that
renders user-generated content (comments, profiles, messages, reviews,
user submissions) but contains no output encoding or XSS-prevention strategy.

Sources: OWASP A03:2021 Injection; OWASP XSS Prevention Cheat Sheet;
Tessl security checklist; Kiro production-readiness.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_no_output_sanitization
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-NO-OUTPUT-SANITIZATION"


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
    return [f.pitfall_id for f in _plan_no_output_sanitization(art, CATALOG)]


# ---------------------------------------------------------------------------
# FIRE cases — browser-facing app present, renders UGC, no sanitization
# ---------------------------------------------------------------------------


def test_fires_react_renders_user_comments_no_sanitization():
    """React SPA that renders user comments with no output encoding fires."""
    art = _plan("""
        # Deployment Plan

        ## Deploy to Production

        Deploy the React SPA to AWS CloudFront backed by S3.
        The application renders user comments on each post page.
        Backend API uses JWT authentication.
    """)
    assert PITFALL in _ids(art)


def test_fires_vue_displays_user_profiles_no_sanitization():
    """Vue app that displays user profiles with no XSS strategy fires."""
    art = _plan("""
        # Deployment Plan

        ## Release Steps

        1. Build the Vue SPA and push to S3.
        2. Deploy the Node.js API to ECS Fargate.
        3. The UI displays user profiles including bio and display name.
        4. Rate limiting is configured via API Gateway.
    """)
    assert PITFALL in _ids(art)


def test_fires_angular_renders_user_messages_no_sanitization():
    """Angular app that renders user messages with no output encoding fires."""
    art = _plan("""
        # Release Plan

        ## Deployment

        Deploy the Angular frontend and Express API to production.
        Chat feature renders user messages in real time.
        WebSocket connections are secured with TLS.
    """)
    assert PITFALL in _ids(art)


def test_fires_nextjs_shows_user_reviews_no_xss():
    """Next.js app that shows user reviews with no XSS prevention fires."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        The Next.js application is containerized with Docker.
        Deploy to Kubernetes using Helm chart.
        Product pages show user reviews and ratings.
        Expose via Ingress controller on port 443.
    """)
    assert PITFALL in _ids(art)


def test_fires_frontend_user_generated_content_no_escaping():
    """Frontend plan with user-generated content and no HTML escaping fires."""
    art = _plan("""
        # Deployment Plan

        ## Production Rollout

        Build and deploy the frontend application.
        The platform stores and displays user-generated content including
        forum posts and profile descriptions.
        Authentication uses OAuth 2.0 with JWT tokens.
    """)
    assert PITFALL in _ids(art)


def test_fires_spa_user_submission_no_sanitization():
    """SPA that renders user submissions with no sanitization fires."""
    art = _plan("""
        # Deployment Plan

        ## Deploy to Staging

        Deploy the SPA and backend API to AWS.
        The form builder feature renders user submissions back to reviewers.
        CORS is restricted to the app domain.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# SILENT cases — sanitization present, or trigger conditions not met
# ---------------------------------------------------------------------------


def test_silent_domPurify_mentioned():
    """Plan using DOMPurify for user content does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy to Production

        Deploy the React SPA to production.
        User comments are rendered through DOMPurify to prevent XSS.
        JWT authentication for all API endpoints.
    """)
    assert PITFALL not in _ids(art)


def test_silent_xss_prevention_mentioned():
    """Plan that explicitly addresses XSS does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Release Steps

        Deploy the Next.js application to Vercel.
        User reviews are displayed with XSS prevention via output encoding.
        SameSite cookies and CORS policy are enforced.
    """)
    assert PITFALL not in _ids(art)


def test_silent_jinja2_autoescape_mentioned():
    """Plan using Jinja2 autoescaping does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        Deploy Flask API and React frontend to production.
        All HTML rendering uses Jinja2 autoescape=True to prevent injection.
        The frontend displays user messages via JSX (auto-escaping by default).
    """)
    assert PITFALL not in _ids(art)


def test_silent_bleach_library_mentioned():
    """Plan using bleach library for HTML sanitization does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Production Deploy

        Deploy the React SPA and Django backend.
        User profile bios are sanitized with bleach before storage and render.
        S3 static hosting with CloudFront CDN.
    """)
    assert PITFALL not in _ids(art)


def test_silent_sanitize_mentioned():
    """Plan that mentions sanitization does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        Deploy the Vue frontend to Netlify.
        All user-generated content is sanitized before rendering.
        PostgreSQL database with RLS enabled.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_vocab():
    """Document with no deploy vocabulary does not fire."""
    art = _plan("""
        ## Overview

        This document describes a React application design.
        User comments are displayed on the product page.
        Architecture notes only — no CI/CD pipeline steps.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_browser_vocab():
    """Plan with no browser-facing app vocabulary does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        Deploy the gRPC service to Kubernetes.
        User data is processed by the pipeline service.
        No browser-facing endpoints are exposed.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_ugc_vocab():
    """Plan with browser vocab but no user-generated content vocab does not fire."""
    art = _plan("""
        # Deployment Plan

        ## Release Steps

        Deploy the React SPA to CloudFront.
        The API provides read-only product catalog data.
        No write endpoints accept user input.
    """)
    assert PITFALL not in _ids(art)


def test_silent_ugc_vocab_in_fenced_block():
    """UGC vocabulary inside a fenced code block does not trigger."""
    art = _plan("""
        # Deployment Plan

        ## Deploy Steps

        Deploy the React SPA and backend API.

        ```yaml
        # user_comments: rendered_on_product_page
        feature: comment-display
        ```

        Only static catalog data is served. No dynamic content is rendered.
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_plan_artifact():
    """Non-plan artifact does not fire even with browser vocab and UGC vocab."""
    art = _spec("""
        # Feature Spec

        ## Requirements

        FR-001: The system shall deploy a React SPA that displays user comments.
        FR-002: The frontend renders user-generated content.
        FR-003: Deploy steps should be automated via CI/CD.
    """)
    assert PITFALL not in _ids(art)
