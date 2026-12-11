"""Public list prices in USD per 1 million tokens.

Update this table when a model or its price changes. A model that is not
listed gives no cost, and the reports show a dash for it.
"""

from __future__ import annotations

# (name part, (input price, output price)) in USD per 1M tokens.
PRICES: tuple[tuple[str, tuple[float, float]], ...] = (
    ("mistral-small", (0.1, 0.3)),
    ("mistral-medium", (0.4, 2.0)),
    ("mistral-large", (2.0, 6.0)),
    ("gpt-4o-mini", (0.15, 0.6)),
    ("gpt-4o", (2.5, 10.0)),
    ("gpt-4.1-mini", (0.4, 1.6)),
    ("gpt-4.1", (2.0, 8.0)),
    ("claude-haiku", (0.8, 4.0)),
    ("claude-sonnet", (3.0, 15.0)),
)


def estimate_cost(
    model: str | None, prompt_tokens: int, completion_tokens: int
) -> float | None:
    """The cost of one run, or None when the model has no listed price."""
    if not model:
        return None
    name = model.lower()
    match: tuple[str, tuple[float, float]] | None = None
    for part, price in PRICES:
        if part in name and (match is None or len(part) > len(match[0])):
            match = (part, price)
    if match is None:
        return None
    input_price, output_price = match[1]
    return (prompt_tokens * input_price + completion_tokens * output_price) / 1_000_000
