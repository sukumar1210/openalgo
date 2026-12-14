"""What a launcher's strategy is in the installed release, so a Run can tell a new release from a new strategy.

A release replaces the whole package, and most releases change nothing about a given strategy. Its
identity is only what says what it decides and risks: the entry module's code (comments and
docstrings aside), its declaration in the package's ``paper/paper_runs.json`` and its model's hash
in ``paper/RELEASE.json``. Code the entry module imports is runtime and is not compared: a release that
changes a strategy's rule there must say so in its declaration (any new or changed key counts).
Files are read, nothing is imported.
"""

from __future__ import annotations

import ast
import hashlib
import json
from importlib.util import find_spec
from pathlib import Path

#: Declaration keys that only say when monitors start counting.
MONITORING_KEYS = ("monitors_from", "limits_from")


class Unknown(Exception):
    """The strategy's identity could not be read. Never taken as "unchanged"."""


def _code_hash(source: str) -> str:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            if isinstance(getattr(body[0].value, "value", None), str):
                del body[0]
    return hashlib.sha256(ast.dump(tree).encode()).hexdigest()


def strategy_identity(script: Path) -> dict:
    """The identity of what the launcher at ``script`` runs in the installed release."""
    from research.script_replay import launcher_module

    try:
        package, *parts = launcher_module(script).split(".")
        root = Path(find_spec(package).submodule_search_locations[0])
        leaf = parts[-1]
        if not leaf.endswith("_adapter"):
            raise Unknown(f"{leaf} is not an adapter with a declaration")
        launcher = leaf.removesuffix("_adapter") + "_launcher"
        runs = json.loads((root / "paper" / "paper_runs.json").read_text())["runs"]
        (declared,) = [row for row in runs if row["launcher"] == launcher]
        release = json.loads((root / "paper" / "RELEASE.json").read_text())
        model = declared["model"]
        key = "artifact_sha256" if model == "alpha_a" else f"{model}_artifact_sha256"
        return {
            "code": _code_hash(root.joinpath(*parts).with_suffix(".py").read_text()),
            "declaration": {k: v for k, v in declared.items() if k not in MONITORING_KEYS},
            "model": release.get(key),  # None for a rule with no model artifact
        }
    except Unknown:
        raise
    except Exception as error:
        raise Unknown(f"{type(error).__name__}: {error}") from error
