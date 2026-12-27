"""Tests for SPEC-GHERKIN-UI-COUPLED."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_gherkin_ui_coupled
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()


def _art(raw: str, t=ArtifactType.SPEC) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(path="spec.md", type=t, feature_id="t", raw=raw, sections=parse_sections(raw))


def _n(raw, t=ArtifactType.SPEC):
    return len(_spec_gherkin_ui_coupled(_art(raw, t), CATALOG))


def test_fires_on_click():
    assert _n("""
        Given a registered customer
        When I click the "Submit" button
        Then the order is created
    """) == 1


def test_fires_on_text_field():
    assert _n("""
        Given a user
        When I type "bob" into the username text field
        Then login succeeds
    """) == 1


def test_silent_declarative():
    assert _n("""
        Given a registered customer
        When the customer submits the order
        Then the order is created
    """) == 0


def test_silent_ui_word_in_quotes():
    assert _n("""
        Given a user
        When the user submits the form
        Then the message "Click here to retry" is shown
    """) == 0


def test_silent_without_gherkin():
    assert _n("Users click the button to submit.") == 0


def test_fenced_ignored():
    assert _n("""
        When the user submits
        Then ok
        ```
        When I click the button
        ```
    """) == 0


def test_not_on_plan():
    assert _n("""
        When I click the button
        Then ok
    """, ArtifactType.PLAN) == 0
