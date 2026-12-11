import pytest

from app.agents.tools.calculator import calculate


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + 3 * 4", "14"),
        ("(10 - 4) / 4", "1.5"),
        ("200 * 15%", "30"),
        ("50%", "0.5"),
        ("-5 + 2", "-3"),
        ("1200 * 3", "3600"),
    ],
)
def test_calculator_arithmetic(expression: str, expected: str) -> None:
    assert calculate(expression) == expected


@pytest.mark.parametrize(
    "expression",
    ["1 / 0", "2 ** 3", "abs(-2)", "__import__('os')", "1 +"],
)
def test_calculator_refuses_unsupported_input(expression: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        calculate(expression)
