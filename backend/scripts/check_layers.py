"""Check the backend import rules between layers.

Rules:
- core imports only core (no FastAPI, no database rows, no services).
- services never import the API layer or FastAPI.
- api never imports database models outside deps, and never imports adapters
  outside deps.
- data and adapters never import api or services.
- agents never import api or services.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"

ALLOWED = {
    ("api", "data"): {"api/deps.py"},
    ("api", "adapters"): {"api/deps.py"},
    ("api", "agents"): {"runtime.py"},
}

FORBIDDEN = {
    "core": {"api", "services", "data", "adapters", "agents", "workers"},
    "services": {"api", "agents"},
    "api": {"data", "adapters", "agents"},
    "data": {"api", "services", "agents", "workers"},
    "adapters": {"api", "services", "agents", "workers"},
    "agents": {"api", "services"},
}

THIRD_PARTY_FORBIDDEN = {
    "core": {"fastapi", "starlette"},
    "services": {"fastapi", "starlette"},
    "data": {"fastapi", "starlette"},
    "adapters": {"fastapi", "starlette"},
}


def layer_of(rel: str) -> str:
    return rel.split("/", 1)[0]


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def check() -> list[str]:
    problems: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        layer = layer_of(rel)
        if layer not in FORBIDDEN:
            continue
        for name in imports_of(path):
            if name == "app" or name.startswith("app."):
                target = name.split(".")[1] if "." in name else ""
                if target in FORBIDDEN[layer]:
                    if rel in ALLOWED.get((layer, target), set()):
                        continue
                    problems.append(f"{rel}: {layer} imports {name}")
            else:
                top = name.split(".")[0]
                if top in THIRD_PARTY_FORBIDDEN.get(layer, set()):
                    problems.append(f"{rel}: {layer} imports {name}")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("Layer violations:")
        print("\n".join(f"  {item}" for item in problems))
        return 1
    print("Layer check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
