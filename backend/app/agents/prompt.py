"""System prompt assembly: organization profile, agent prompt and language rule."""

from __future__ import annotations

from app.agents.language import detect_language, language_rule
from app.agents.prompts import SYSTEM_DEFAULT


def organization_block(name: str, description: str) -> str:
    """The organization profile that every agent reads."""
    lines: list[str] = []
    if name.strip():
        lines.append(f"Organization: {name.strip()}")
    if description.strip():
        lines.append(f"Organization description: {description.strip()}")
    return "\n".join(lines)


def prompt_for(prompt: str | None, question: str, organization: str = "") -> str:
    """Add the organization profile, then the language rule last.

    The last line is what the model reads just before it writes, so the
    language rule stays at the end.
    """
    parts = [(prompt or SYSTEM_DEFAULT).strip()]
    if organization.strip():
        parts.append(organization.strip())
    parts.append(language_rule(detect_language(question)))
    return "\n\n".join(parts)
