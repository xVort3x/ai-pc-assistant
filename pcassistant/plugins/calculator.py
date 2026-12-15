"""Safe calculator: parses with `ast`, never eval()."""
from __future__ import annotations

import ast
import math
import operator as op
import re

from ..core import calcwords
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
        ast.FloorDiv: op.floordiv, ast.Mod: op.mod, ast.Pow: op.pow}
_UN = {ast.USub: op.neg, ast.UAdd: op.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "log": math.log10, "ln": math.log, "abs": abs, "round": round,
          "floor": math.floor, "ceil": math.ceil}
_CONSTS = {"pi": math.pi, "e": math.e}
_MAX_POW = 1000
_ALLOWED_CHARS = re.compile(r"^[\d\s+\-*/%^().,a-z×÷−]+$")


class CalcError(ValueError):
    pass


_X_MULT = re.compile(r"(?<=[\d)])\s*[xX]\s*(?=[\d(.])")


def normalize_x(q: str) -> str:
    """`5 x 3` and `5x3` mean multiplication. A lone leading 0 before the x (0x1F, hex) is left alone."""
    def fix(m: re.Match) -> str:
        s, i = m.string, m.start()
        if s[i:m.end()].lower() == "x" and i >= 1 and s[i - 1] == "0" and (i == 1 or not (s[i - 2].isalnum() or s[i - 2] == ".")):
            return m.group(0)
        return "*"
    return _X_MULT.sub(fix, q)


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
        return _UN[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > _MAX_POW or abs(a) > 1e6):
            raise CalcError("exponent too large")
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS \
            and not node.keywords and len(node.args) <= 2:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise CalcError("unsupported expression")


def evaluate(expr: str) -> float | int:
    src = normalize_x(expr).replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**").replace(",", ".")
    try:
        value = _eval(ast.parse(src.strip(), mode="eval"))
    except CalcError:
        raise
    except (SyntaxError, ZeroDivisionError, OverflowError, ValueError, TypeError, RecursionError, MemoryError) as e:
        raise CalcError(str(e)) from e
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise CalcError("not a finite number")
    return value


def format_number(v: float | int) -> str:
    if isinstance(v, int):
        return str(v)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return f"{v:.10g}"


def looks_like_math(q: str) -> bool:
    q = normalize_x(q.strip())
    if not q or not _ALLOWED_CHARS.match(q.lower()):
        return False
    has_digit = any(c.isdigit() for c in q) or any(c in q.lower() for c in ("pi",))
    has_op = any(c in q for c in "+-*/%^×÷−") or "(" in q
    return has_digit and has_op


class CalculatorPlugin(Plugin):
    name = "calculator"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        # A sum written in words reads as well as one written in symbols: "five times three".
        words = calcwords.to_expression(query)
        expr = words or query
        if not words and not looks_like_math(query):
            return []
        try:
            text = format_number(evaluate(expr))
        except CalcError:
            return []
        shown = query.strip().replace("-", "−")
        # The card with the answer, then the two things you can do with it — as in
        # the reference: Copy result, and Open in Calculator.
        equation = f"{shown.replace('*', '×')} = {text}"
        card = Result(title=shown, kind=Kind.CALC, action=ActionType.COPY_TEXT, target=text,
                      big_text=f"= {text}", score=1000.0, details={"equation": equation})
        copy = Result(title="Copy result", kind=Kind.QUICK, action=ActionType.COPY_TEXT, target=text,
                      score=999.0, details={"glyph": "copy", "shortcut": "Ctrl C"})
        open_calc = Result(title="Open in Calculator", kind=Kind.QUICK,
                           action=ActionType.OPEN_CALCULATOR, target=query.strip(),
                           score=998.0, details={"glyph": "calculator", "shortcut": "Ctrl Enter"})
        return [card, copy, open_calc]
