"""Structural integrity of the pitfall catalog and lint dispatchers."""
from __future__ import annotations

import ast
import collections
import textwrap
import tomllib
from importlib import resources
from pathlib import Path

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine import lint
from sddgrade.model import Artifact, ArtifactType

LINT_SRC = Path(lint.__file__).read_text(encoding="utf-8")


def _dupes(items):
    return sorted(k for k, v in collections.Counter(items).items() if v > 1)


def test_pitfall_ids_unique_in_toml():
    # load_catalog() builds a dict, so a duplicate id silently overwrites the earlier entry.
    raw = (resources.files("sddgrade.rubric") / "pitfalls.toml").read_text(encoding="utf-8")
    ids = [e["id"] for e in tomllib.loads(raw)["pitfall"]]
    assert _dupes(ids) == []


def test_lint_top_level_functions_unique():
    tree = ast.parse(LINT_SRC)
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert _dupes(names) == []


def test_no_checker_called_twice_in_same_dispatcher():
    tree = ast.parse(LINT_SRC)
    offenders = {}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.name.endswith("_checks"):
            continue
        calls = [
            n.args[0].func.id
            for n in ast.walk(fn)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "extend"
            and n.args
            and isinstance(n.args[0], ast.Call)
            and isinstance(n.args[0].func, ast.Name)
        ]
        if d := _dupes(calls):
            offenders[fn.name] = d
    assert offenders == {}


def test_caching_strategy_reported_once_per_plan():
    raw = textwrap.dedent("""
        # Plan

        ## Deployment

        Deploy to Kubernetes with three replicas.
        The dashboard is read-heavy and serves hot data to millions of users.
    """).strip()
    art = Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    ids = [f.pitfall_id for f in lint._plan_checks(art, load_catalog())]
    assert ids.count("PLAN-MISSING-CACHING-STRATEGY") == 1
