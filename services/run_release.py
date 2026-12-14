"""What a launcher's strategy is in the installed release, so a Run can tell a new release from a new strategy.

A release replaces the whole package, and most releases change nothing about a given strategy. What
is compared, and nothing else: the entry module's code, its declaration in the package's
``paper/paper_runs.json``, its model's artifact hash, feature version and columns hash in
``paper/RELEASE.json``, and for a model whose rule is code (``RULE_MODULES``) those modules. Code
is compared without comments and docstrings. Other imported code is runtime and is not compared: a
release that changes a strategy there must say so in its declaration (any new or changed key
counts). Files are read, nothing is imported.

The hashes must not depend on the Python that computed them (``run_release_known`` holds some),
so they are taken over a dump of our own, not ``ast.dump``, whose output changes between versions.
"""

from __future__ import annotations

import ast
import hashlib
import json
from importlib.util import find_spec
from pathlib import Path

#: Declaration keys that only say when monitors start counting.
MONITORING_KEYS = ("monitors_from", "limits_from")
#: Models with no artifact: the modules of ``paper/`` that are the rule.
RULE_MODULES = {"d2": ("d2_rule", "d2_filter", "d2_sizing")}


class Unknown(Exception):
    """The strategy's identity could not be read. Never taken as "unchanged"."""


def _dump(node) -> str:
    """A syntax tree as text, leaving out empty fields, which is what differs between Pythons."""
    if isinstance(node, list):
        return "[" + ",".join(map(_dump, node)) + "]"
    if not isinstance(node, ast.AST):
        return repr(node)
    fields = (f"{k}={_dump(v)}" for k, v in ast.iter_fields(node) if v is not None and v != [])
    return f"{type(node).__name__}({','.join(fields)})"


def _code_hash(path: Path) -> str:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            if isinstance(getattr(body[0].value, "value", None), str):
                del body[0]
    return hashlib.sha256(_dump(tree).encode()).hexdigest()


def launcher_name(script: Path) -> str:
    """The launcher the declaration knows the script at ``script`` as, from the module it runs."""
    from research.script_replay import launcher_module

    leaf = (launcher_module(script) or "").split(".")[-1]
    if not leaf.endswith("_adapter"):
        raise Unknown(f"{script.name} does not run an adapter with a declaration")
    return leaf.removesuffix("_adapter") + "_launcher"


def strategy_identity(script: Path) -> dict:
    """The identity of what the launcher at ``script`` runs in the installed release."""
    from research.script_replay import launcher_module

    try:
        launcher = launcher_name(script)
        package, *parts = launcher_module(script).split(".")
        root = Path(find_spec(package).submodule_search_locations[0])
        runs = json.loads((root / "paper" / "paper_runs.json").read_text())["runs"]
        (declared,) = [row for row in runs if row["launcher"] == launcher]
        release = json.loads((root / "paper" / "RELEASE.json").read_text())
        model = declared["model"]
        prefix = "" if model == "alpha_a" else f"{model}_"
        return {
            "code": _code_hash(root.joinpath(*parts).with_suffix(".py")),
            "declaration": {k: v for k, v in declared.items() if k not in MONITORING_KEYS},
            # None for a rule with no model artifact
            "model": release.get(f"{prefix}artifact_sha256"),
            "features": release.get(f"{prefix}feature_version"),
            "columns": release.get(f"{prefix}columns_hash"),
            "rule": {
                m: _code_hash(root / "paper" / f"{m}.py") for m in RULE_MODULES.get(model, ())
            },
        }
    except Unknown:
        raise
    except Exception as error:
        raise Unknown(f"{type(error).__name__}: {error}") from error
