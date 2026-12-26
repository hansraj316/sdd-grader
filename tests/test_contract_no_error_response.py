"""Tests for CONTRACT-NO-ERROR-RESPONSE (issue #417)."""

from __future__ import annotations

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _contract_no_error_response
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
HEAD = "openapi: 3.0.0\npaths:\n  /users:\n    get:\n      responses:\n"


def _run(raw: str, typ: ArtifactType = ArtifactType.CONTRACT):
    art = Artifact(path="c.yaml", type=typ, raw=raw, sections=parse_sections(raw))
    return _contract_no_error_response(art, CATALOG)


def test_fires_on_2xx_only() -> None:
    f = _run(HEAD + "        '200':\n          description: ok\n")
    assert len(f) == 1 and f[0].line == 5


def test_silent_with_error_or_default() -> None:
    for key in ("'404'", "4XX", "default", "500"):
        assert not _run(HEAD + f"        '200':\n          description: ok\n        {key}:\n          description: e\n")


def test_silent_non_openapi_fenced_wrong_type() -> None:
    assert not _run("# Contract\n- 200 -> csv\n")
    assert not _run("```yaml\n" + HEAD + "        '200':\n```\n")
    assert not _run(HEAD + "        '200':\n", ArtifactType.PLAN)
