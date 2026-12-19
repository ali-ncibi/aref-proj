"""Check the backend import rules between layers.

Rules:
- core imports only core (no FastAPI, no database rows, no services).
- services never import the API layer or FastAPI; they reach the agent
  runtime only through the app/agents package root, never its submodules.
- api never imports database models outside deps, and never imports adapters
  outside deps.
- data and adapters never import api or services.
- agents never import api or services.
- main.py is the assembly root and is exempt.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"

ALLOWED = {
    ("api", "data"): {"api/deps.py"},
    ("api", "adapters"): {"api/deps.py"},
}

FORBIDDEN = {
    "core": {"api", "services", "data", "adapters", "agents", "workers"},
    "services": {"api"},
    "api": {"data", "adapters", "agents"},
    "data": {"api", "services", "agents", "workers"},
    "adapters": {"api", "services", "agents", "workers"},
    "agents": {"api", "services"},
}

# Import prefixes a layer may not touch; the package root stays importable so
# its __init__ can act as the public facade.
SUBMODULE_FORBIDDEN = {
    "services": ("app.agents.",),
}

# Root-level files and the layer they belong to; None means exempt (assembly).
ROOT_LAYERS: dict[str, str | None] = {"main.py": None}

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
            if node.module == "app":
                # `from app import agents` must not evade the layer rules.
                found.update(f"app.{alias.name}" for alias in node.names)
    return found


def check() -> list[str]:
    problems: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        if rel in ROOT_LAYERS:
            layer = ROOT_LAYERS[rel]
            if layer is None:
                continue
        else:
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
                    continue
                for prefix in SUBMODULE_FORBIDDEN.get(layer, ()):
                    if name.startswith(prefix):
                        problems.append(f"{rel}: {layer} imports {name}; use the package root")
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
