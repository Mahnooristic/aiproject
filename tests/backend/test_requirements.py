"""A clean `pip install -r backend/requirements.txt` must be enough to start the API."""
from __future__ import annotations

import ast
import re
import sys
from importlib.metadata import packages_distributions, requires
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPTIONAL = {"paddleocr"}  # imported in a try block, documented as optional
OWN = {"app", "ai_engine", "database", "tests", "reference_pdfplumber"}
DEV_ONLY = {"reportlab", "xlwt"}  # dataset generator


def _name(requirement: str) -> str:
    return re.split(r"[\s\[<>=!~;#]", requirement.strip(), maxsplit=1)[0].lower().replace("_", "-")


def test_every_imported_package_is_declared():
    declared = {_name(ln) for ln in (ROOT / "backend/requirements.txt").read_text().splitlines()
                if ln.strip() and not ln.startswith("#")}
    # FastAPI's own dependencies (starlette, ...) come with it
    declared |= {_name(r) for d in list(declared) if d in ("fastapi", "pymongo") for r in requires(d) or [] if "extra ==" not in r}
    dists = packages_distributions()
    missing = {}
    for folder in ("backend/app", "backend/scripts", "ai_engine", "database"):
        for f in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
                for top in {n.split(".")[0] for n in names} - set(sys.stdlib_module_names) - OPTIONAL - OWN - DEV_ONLY:
                    if not {_name(d) for d in dists.get(top, [top])} & declared:
                        missing.setdefault(top, str(f.relative_to(ROOT)))
    assert not missing, missing
    assert "email-validator" in declared  # used through pydantic's EmailStr, so never imported by name
