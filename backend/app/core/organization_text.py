"""Organization profile text shared by prompts and admin previews."""

from __future__ import annotations


def organization_block(name: str, description: str) -> str:
    """The organization profile that every agent reads."""
    lines: list[str] = []
    if name.strip():
        lines.append(f"Organization: {name.strip()}")
    if description.strip():
        lines.append(f"Organization description: {description.strip()}")
    return "\n".join(lines)
