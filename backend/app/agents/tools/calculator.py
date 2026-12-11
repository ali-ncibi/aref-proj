from __future__ import annotations

import ast
import re

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_ALLOWED = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.USub,
    ast.UAdd,
    ast.Load,
)


class CalculatorArgs(BaseModel):
    expression: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "An arithmetic expression with numbers, + - * / and parentheses. "
            "A percent means divide by 100, so 200 * 15% is 30."
        ),
    )


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = _eval(node.left)
        right = _eval(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == 0:
            raise ValueError("Cannot divide by zero.")
        return left / right
    raise ValueError("Only numbers, + - * /, parentheses and percentages are allowed.")


def calculate(expression: str) -> str:
    cleaned = _PERCENT.sub(r"(\1/100)", expression.strip())
    tree = ast.parse(cleaned, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError("Only numbers, + - * /, parentheses and percentages are allowed.")
    value = _eval(tree.body)
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.10g}"


def build_calculator_tool() -> BaseTool:
    return StructuredTool.from_function(
        func=calculate,
        name="calculator",
        description=(
            "Calculate an arithmetic expression. Use it for money, counts and simple math "
            "instead of doing the arithmetic yourself. Percent is supported, for example "
            "'1200 * 15%'. It does not run code."
        ),
        args_schema=CalculatorArgs,
    )
