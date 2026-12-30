"""Project rules that no single behaviour test would notice being broken, read from the source itself."""
import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parents[1] / "src" / "hamsa_backend"
LOW_LEVEL = {"config", "schemas", "net", "errors"}  # everything may use these, so they may use nothing above them
HIGH_LEVEL = {"db", "jobs", "app"}
KEY_NAMES = ("key", "keys", "secret", "token")
LOGGERS = {"log", "logger", "logging"}


def imports(tree: ast.AST) -> set[str]:
    """Names of this package's own modules that a file imports."""
    found = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.level or (n.module or "").startswith("hamsa_backend")):
            module = (n.module or "").removeprefix("hamsa_backend").strip(".")
            found |= {module.split(".")[0]} if module else {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            found |= {a.name.split(".")[1] for a in n.names if a.name.startswith("hamsa_backend.")}
    return found


def logged_keys(tree: ast.AST) -> list[int]:
    """Lines where something named like a key is handed to a logger or to print."""
    lines = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        logs = (isinstance(f, ast.Name) and f.id == "print") or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in LOGGERS)
        words = {w for a in [*n.args, *(k.value for k in n.keywords)] for x in ast.walk(a) if isinstance(x, (ast.Name, ast.Attribute))
                 for w in (x.id if isinstance(x, ast.Name) else x.attr).lower().split("_")}
        if logs and words & set(KEY_NAMES):
            lines.append(n.lineno)
    return lines


FILES = sorted(SRC.rglob("*.py"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_source_keeps_the_project_rules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert not [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and "jev-latest" in str(n.value)], "the judging model is pinned"
    if path.stem in LOW_LEVEL:
        assert not imports(tree) & HIGH_LEVEL
    assert logged_keys(tree) == []


def test_the_rules_can_be_broken():
    assert imports(ast.parse("from .db import Store\nfrom . import jobs\nimport hamsa_backend.app\nfrom hamsa_backend.net import x")) == {"db", "jobs", "app", "net"}
    assert logged_keys(ast.parse("log.info('x %s', request.keys)\nprint(verdict_key)\nlog.error('job failed', name)\nlogging.debug(f'{pangram_token}')")) == [1, 2, 4]
    assert len(FILES) > 10
