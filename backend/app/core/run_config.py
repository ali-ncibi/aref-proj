"""Run config markers shared by the writers and readers of run history."""

from __future__ import annotations

from typing import Any

EVALUATION_FIELD = "evaluation"
EVALUATION_VALUE = "true"


def base_config(version: Any) -> dict[str, Any]:
    """The snapshot that every run made for an agent version starts from."""
    return {
        "model": version.model,
        "temperature": version.temperature,
        "max_tokens": version.max_tokens,
        "step_cap": version.step_cap,
        "agent_version": version.version,
    }


def evaluation_config(version: Any) -> dict[str, Any]:
    """The snapshot for a run that an evaluation made."""
    return {**base_config(version), EVALUATION_FIELD: True}


def is_evaluation(config: dict[str, Any] | None) -> bool:
    if not config:
        return False
    return config.get(EVALUATION_FIELD) is True
