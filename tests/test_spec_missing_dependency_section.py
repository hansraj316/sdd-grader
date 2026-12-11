"""Tests for SPEC-MISSING-DEPENDENCY-SECTION pitfall."""
from __future__ import annotations

import textwrap

import pytest

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_missing_dependency_section
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "SPEC-MISSING-DEPENDENCY-SECTION"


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
    return [f.pitfall_id for f in _spec_missing_dependency_section(art, CATALOG)]


# ---------------------------------------------------------------------------
# Should FIRE
# ---------------------------------------------------------------------------

def test_fires_on_stripe():
    art = _spec("""
        ## Requirements
        FR-001: The system shall process payments via Stripe.
        FR-002: The system shall authenticate users.
        NFR-001: The system shall respond within 200ms.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_sendgrid():
    art = _spec("""
        ## Requirements
        FR-001: The system shall send transactional emails through SendGrid.
        FR-002: The system shall validate user credentials.
        NFR-001: The system shall maintain 99.9% uptime.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_twilio():
    art = _spec("""
        ## Requirements
        FR-001: The system shall send SMS notifications via Twilio.
        FR-002: The system shall enforce access controls.
        NFR-001: The system shall scale horizontally.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_auth0():
    art = _spec("""
        ## Requirements
        FR-001: Users shall authenticate through Auth0.
        FR-002: The system shall store user preferences.
        NFR-001: The system shall respond within 300ms.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_datadog():
    art = _spec("""
        ## Requirements
        FR-001: The system shall export metrics to Datadog.
        FR-002: The system shall enforce rate limiting.
        NFR-001: The system shall log all mutations.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_sentry():
    art = _spec("""
        ## Requirements
        FR-001: The system shall report errors to Sentry.
        FR-002: The system shall validate inputs.
        NFR-001: The system shall respond in under 500ms.
    """)
    assert PITFALL in _ids(art)


def test_fires_on_openai():
    art = _spec("""
        ## Requirements
        FR-001: The system shall generate summaries using OpenAI.
        FR-002: The system shall authenticate users.
        NFR-001: The system shall maintain audit logs.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Should NOT FIRE
# ---------------------------------------------------------------------------

def test_silent_with_external_dependencies_section():
    art = _spec("""
        ## Requirements
        FR-001: The system shall process payments via Stripe.
        FR-002: The system shall authenticate users.
        NFR-001: The system shall respond within 200ms.
        ## External Dependencies
        - Stripe: payment processing; SLA 99.99%; OAuth2; fallback: PayPal.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_third_party_services_section():
    art = _spec("""
        ## Requirements
        FR-001: The system shall send emails via SendGrid.
        FR-002: The system shall validate credentials.
        NFR-001: The system shall scale to 10k users.
        ## Third-Party Services
        SendGrid is used for all outbound email; fallback is Mailgun.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_external_integrations_section():
    art = _spec("""
        ## Requirements
        FR-001: Users shall authenticate via Auth0.
        FR-002: The system shall enforce RBAC.
        NFR-001: The system shall respond within 300ms.
        ## External Integrations
        Auth0 provides OIDC-based SSO; contract SLA 99.9%.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_external_service_names():
    art = _spec("""
        ## Requirements
        FR-001: The system shall allow users to log in.
        FR-002: The system shall validate input fields.
        NFR-001: The system shall respond in under 500ms.
    """)
    assert PITFALL not in _ids(art)


def test_silent_fewer_than_two_req_lines():
    art = _spec("""
        ## Requirements
        FR-001: The system shall process payments via Stripe.
    """)
    assert PITFALL not in _ids(art)


def test_silent_service_name_only_in_fenced_block():
    art = _spec("""
        ## Requirements
        FR-001: The system shall authenticate users.
        FR-002: The system shall validate inputs.
        NFR-001: The system shall respond in 200ms.
        ```python
        import stripe
        stripe.api_key = "sk_test_..."
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_spec_artifact():
    raw = textwrap.dedent("""
        ## Plan
        FR-001: Process payments via Stripe.
        FR-002: Authenticate users.
        NFR-001: Respond within 200ms.
    """).strip()
    art = Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_with_vendor_dependencies_section():
    art = _spec("""
        ## Requirements
        FR-001: The system shall send SMS via Twilio.
        FR-002: The system shall authenticate users.
        NFR-001: The system shall maintain uptime.
        ## Vendor Dependencies
        Twilio provides SMS; SLA 99.95%; fallback: direct carrier API.
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_third_party_apis_plural_section():
    """Plural 'Third-Party APIs' heading must silence the check (Codex P2 regression)."""
    art = _spec("""
        ## Requirements
        FR-001: The system shall process payments via Stripe.
        FR-002: The system shall authenticate users.
        NFR-001: The system shall respond within 200ms.
        ## Third-Party APIs
        - Stripe Payments API: SLA 99.99%; API key auth; fallback: Braintree.
    """)
    assert PITFALL not in _ids(art)
