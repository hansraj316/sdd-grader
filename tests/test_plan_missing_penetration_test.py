"""Tests for PLAN-MISSING-PENETRATION-TEST pitfall."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_penetration_test
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL_ID = "PLAN-MISSING-PENETRATION-TEST"


def _plan(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _findings(raw: str):
    art = _plan(raw)
    return _plan_missing_penetration_test(art, CATALOG)


# ---------------------------------------------------------------------------
# Fire cases
# ---------------------------------------------------------------------------

def test_fire_jwt_no_pen_test():
    """JWT mentioned in plan with no pen-test vocabulary → fires."""
    md = """\
    ## Deployment

    Deploy the API service to production.
    JWT is used for all API endpoint authentication.
    """
    findings = _findings(md)
    assert findings, "Should fire: JWT auth with no pen test mention"
    assert findings[0].pitfall_id == PITFALL_ID


def test_fire_payment_stripe_no_pen_test():
    """Stripe payment integration with no pen-test → fires."""
    md = """\
    ## Deployment Plan

    Release the e-commerce service to production.
    Stripe payment integration handles all card transactions.
    """
    findings = _findings(md)
    assert findings, "Should fire: payment integration with no pen test mention"
    assert findings[0].pitfall_id == PITFALL_ID


def test_fire_oauth_no_pen_test():
    """OAuth mentioned with no pen-test vocabulary → fires."""
    md = """\
    ## Release Process

    Deploy microservices to staging then production.
    OAuth 2.0 is used for third-party authentication flows.
    """
    findings = _findings(md)
    assert findings, "Should fire: OAuth with no pen test mention"
    assert findings[0].pitfall_id == PITFALL_ID


def test_fire_pii_no_pen_test():
    """PII handling mentioned with no pen-test → fires."""
    md = """\
    ## Deployment Steps

    Deploy the data processing pipeline to production.
    The service stores personal data including email and address.
    """
    findings = _findings(md)
    assert findings, "Should fire: PII handling with no pen test mention"
    assert findings[0].pitfall_id == PITFALL_ID


def test_fire_password_no_pen_test():
    """Password handling with no pen-test vocabulary → fires."""
    md = """\
    ## Production Deployment

    Deploy the user service to the production cluster.
    User passwords are hashed with bcrypt before storage.
    """
    findings = _findings(md)
    assert findings, "Should fire: password handling with no pen test mention"
    assert findings[0].pitfall_id == PITFALL_ID


# ---------------------------------------------------------------------------
# Silent cases (issue acceptance criteria)
# ---------------------------------------------------------------------------

def test_silent_annual_pen_test():
    """Annual penetration test by external vendor → silent."""
    md = """\
    ## Deployment

    Deploy authentication service to production.
    JWT is used for all API endpoints.
    Annual penetration test by external vendor is required before go-live.
    """
    assert not _findings(md), "Should be silent: pen test mentioned"


def test_silent_dast_scan():
    """DAST scan in CI pipeline → silent."""
    md = """\
    ## Release Process

    Deploy the payment service to production.
    Stripe payment integration handles all transactions.
    DAST scan runs in CI pipeline on every release branch.
    """
    assert not _findings(md), "Should be silent: DAST mentioned"


def test_silent_owasp_zap():
    """OWASP ZAP scan mentioned → silent."""
    md = """\
    ## Deployment

    Deploy to production environment.
    OAuth 2.0 authentication is used for API access.
    OWASP ZAP scans are run against staging before each release.
    """
    assert not _findings(md), "Should be silent: OWASP ZAP mentioned"


def test_silent_burp_suite():
    """Burp Suite scan mentioned → silent."""
    md = """\
    ## Deployment

    Deploy service to production.
    JWT authentication secures all API endpoints.
    Security team runs Burp Suite scans quarterly.
    """
    assert not _findings(md), "Should be silent: Burp Suite mentioned"


def test_silent_security_audit():
    """Security audit mentioned → silent."""
    md = """\
    ## Production Deployment

    Deploy user management service.
    Password reset flows are handled via email tokens.
    Annual security audit covers authentication and access controls.
    """
    assert not _findings(md), "Should be silent: security audit mentioned"


def test_silent_no_deploy_vocab():
    """Auth vocab present but no deployment vocabulary → silent (guard fails)."""
    md = """\
    ## Architecture Notes

    JWT is used for authentication between microservices.
    OAuth 2.0 handles third-party logins.
    """
    assert not _findings(md), "Should be silent: no deployment vocabulary"


def test_silent_no_auth_payment_vocab():
    """Deploy vocab present but no auth/payment/PII vocabulary → silent."""
    md = """\
    ## Deployment

    Deploy the static website to the CDN.
    Configure environment variables and DNS records.
    """
    assert not _findings(md), "Should be silent: no auth/payment/PII vocabulary"


def test_silent_fenced_auth_line():
    """Auth vocab only inside fenced code block → trigger excluded → silent."""
    md = """\
    ## Deployment

    Deploy to production environment.

    ```python
    # JWT token example
    token = jwt.encode(payload, secret)
    ```

    No changes to the existing security model in this release.
    """
    assert not _findings(md), "Should be silent: auth vocab only in fenced block"


def test_silent_pen_test_heading_only():
    """'pentest' in doc heading → silent."""
    md = """\
    ## Deployment

    Deploy authentication service to production.
    JWT is used for all API endpoints.

    ## Pentest Scope

    The red team will cover authentication and payment flows.
    """
    assert not _findings(md), "Should be silent: pentest in heading"


def test_pitfall_in_catalog():
    """Pitfall ID must be registered in the catalog."""
    assert PITFALL_ID in CATALOG, f"{PITFALL_ID} not found in catalog"


def test_pitfall_applies_to_plan():
    """Pitfall must apply to plan artifacts."""
    from sddgrade.model import ArtifactType
    p = CATALOG[PITFALL_ID]
    assert p.applies_to(ArtifactType.PLAN), "Pitfall should apply to plan artifacts"


def test_does_not_fire_for_spec():
    """Check does not fire for a spec artifact even with matching vocab."""
    raw = textwrap.dedent("""\
    ## Deployment

    Deploy to production.
    JWT is used for all API endpoints.
    """).strip()
    art = Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    findings = _plan_missing_penetration_test(art, CATALOG)
    assert not findings, "Should not fire for spec artifacts"
