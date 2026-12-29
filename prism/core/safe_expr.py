# SPDX-License-Identifier: GPL-3.0-or-later
"""The small formulas a set file may hold ("0 <= hp <= max_hp"), worked out without running code.

Set files can come from anyone, so a formula is never handed to Python as it is: only numbers, the named
values, comparisons, and/or/not and plain arithmetic are allowed. Anything else is refused.
"""
from __future__ import annotations

import ast
from functools import lru_cache

_ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.Compare, ast.Eq, ast.NotEq,
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
            ast.RShift, ast.BitAnd, ast.BitOr, ast.Name, ast.Load, ast.Constant)
MAX_LENGTH = 500


class UnsafeExpression(ValueError):
    pass


@lru_cache(maxsize=512)
def _compiled(expr: str):
    if not isinstance(expr, str) or len(expr) > MAX_LENGTH:
        raise UnsafeExpression("not a short formula")
    try:
        tree = ast.parse(expr, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        raise UnsafeExpression(f"can't be read: {e}") from None
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise UnsafeExpression(f"{type(node).__name__} isn't allowed in a formula")
        if isinstance(node, ast.Constant) and (type(node.value) not in (int, float, bool) or abs(node.value) > 2 ** 64):
            raise UnsafeExpression("only ordinary numbers are allowed in a formula")
        if isinstance(node, ast.Name):
            names.add(node.id)
    return compile(tree, "<set formula>", "eval"), frozenset(names)


def names(expr: str) -> frozenset[str]:
    """The values a formula uses. Raises UnsafeExpression if it isn't a plain formula."""
    return _compiled(expr)[1]


def evaluate(expr: str, values: dict):
    """The formula's result for these values. Raises UnsafeExpression, or what the arithmetic raises."""
    code, used = _compiled(expr)
    return eval(code, {"__builtins__": {}}, {n: values[n] for n in used})  # noqa: S307  (checked above)
