"""Tests for SPEC-REQ-TOO-LONG."""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _spec_req_too_long
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
LONG = " ".join(["word"] * 45)


def _n(raw, t=ArtifactType.SPEC):
    raw = textwrap.dedent(raw).strip()
    art = Artifact(path="spec.md", type=t, feature_id="t", raw=raw, sections=parse_sections(raw))
    return len(_spec_req_too_long(art, CATALOG))


def test_fires_on_long():
    assert _n(f"## Requirements\n\n- **FR-001**: The system shall {LONG}.") == 1


def test_silent_short():
    assert _n("## Requirements\n\n- **FR-001**: The system shall export a report.") == 0


def test_silent_bulleted_sublist():
    assert _n("## Requirements\n\n- **FR-001**: The system shall support:\n  - a\n  - b") == 0


def test_silent_fenced():
    assert _n(f"## Requirements\n\n```\nFR-001 shall {LONG}\n```") == 0


def test_silent_wrong_artifact():
    assert _n(f"## Requirements\n\n- FR-001 shall {LONG}", ArtifactType.PLAN) == 0
