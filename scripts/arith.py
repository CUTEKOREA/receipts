"""Arithmetic checks: recompute a figure the text states from numbers the text itself gives.

The agent writes {"expr": "(16511+7696+5410+4590)/35744*100", "stated": "94.5"} on a sentence.
The script evaluates the expression (numbers and + - * / ( ) only), requires every operand to appear
in the input text and `stated` to appear in the sentence, and compares at the precision `stated` is
written with. The agent picks the formula; the script decides whether the stated figure follows.
"""

import ast
import re
from decimal import Decimal, InvalidOperation, localcontext
from typing import Dict, Iterable, Optional, Set, Tuple

NUMBER_RE = re.compile(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])|(?<![\d.,])\d+(?:\.\d+)?")
# Unit constants an expression may use without the text stating them (percent, per mille, scales).
FREE_CONSTANTS = {Decimal(1), Decimal(100), Decimal(1000), Decimal(1000000), Decimal(1000000000)}
MAX_EXPR_CHARS = 400


SIGNED_RE = re.compile(r"(?<![\d.,])[-\u2212]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d|,\d)")


def signed_numbers_in(text: str) -> Set[Decimal]:
    """Numbers with their sign ("-3" and "is-3" are -3; "2020-2024" is two positive numbers)."""
    found = set()
    for match in SIGNED_RE.finditer(text):
        try:
            found.add(Decimal(match.group(0).replace(",", "").replace("\u2212", "-")))
        except InvalidOperation:
            continue
    return found


def numbers_in(text: str) -> Set[Decimal]:
    """Every number written in `text`, thousands separators removed (16,511 -> 16511)."""
    found = set()
    for match in NUMBER_RE.finditer(text):
        try:
            found.add(Decimal(match.group(0).replace(",", "")))
        except InvalidOperation:
            continue
    return found


def _evaluate(node: ast.AST, operands: list, source: str = "") -> Decimal:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, operands, source)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        # The literal as written: float() would turn 9007199254740993.0 into ...992.
        literal = ast.get_source_segment(source, node) or str(node.value)
        if "e" in literal.lower():
            raise ValueError("write numbers out in full, not as {}".format(literal))
        value = Decimal(literal)
        operands.append(value)
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _evaluate(node.operand, operands, source)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = _evaluate(node.left, operands, source)
        right = _evaluate(node.right, operands, source)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == 0:
            raise ValueError("division by zero")
        return left / right
    raise ValueError("only numbers and + - * / ( ) are allowed")


def evaluate(expr: str) -> Tuple[Decimal, list]:
    """Return (value, operands). Raises ValueError for anything but plain arithmetic."""
    if len(expr) > MAX_EXPR_CHARS:
        raise ValueError("expression longer than {} characters".format(MAX_EXPR_CHARS))
    source = expr.replace(",", "")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as error:
        raise ValueError("not an arithmetic expression ({})".format(error.msg))
    operands: list = []
    with localcontext() as context:
        # Enough digits that + - * are exact for any expression this long; only / rounds.
        context.prec = 2 * len(source) + 60
        return _evaluate(tree, operands, source), operands


def tolerance(stated: str) -> Decimal:
    """Half a unit in the last written place: "94.5" -> 0.05, "95" -> 0.5, "1e-20" -> 5e-21."""
    exponent = Decimal(stated.replace(",", "").strip()).as_tuple().exponent
    return Decimal(5).scaleb(exponent - 1)


def check(entry: Dict, sentence_text: str, document_numbers: Iterable[Decimal]) -> Dict:
    """Return the entry with status consistent | mismatch | invalid, plus computed/detail."""
    result = {"expr": entry.get("expr"), "stated": entry.get("stated")}
    expr, stated = entry.get("expr"), entry.get("stated")
    if not isinstance(expr, str) or not isinstance(stated, str) or not expr or not stated:
        return dict(result, status="invalid", computed=None, detail="expr and stated must be strings")
    stated_clean = stated.replace(",", "").strip()
    try:
        stated_value = Decimal(stated_clean)
    except InvalidOperation:
        return dict(result, status="invalid", computed=None, detail="stated is not a number")
    if not stated_value.is_finite() or stated_value not in signed_numbers_in(sentence_text):
        return dict(result, status="invalid", computed=None,
                    detail="stated {} is not written in the sentence".format(stated))
    try:
        value, operands = evaluate(expr)
    except (ValueError, ArithmeticError) as error:
        return dict(result, status="invalid", computed=None, detail=str(error))
    known = set(document_numbers)
    missing = [str(number) for number in operands if number not in known and number not in FREE_CONSTANTS]
    if missing:
        return dict(result, status="invalid", computed=None,
                    detail="operands not in the text or a verified quote: {}".format(", ".join(missing)))
    places = len(stated_clean.split(".", 1)[1]) if "." in stated_clean else 0
    try:
        with localcontext() as context:
            context.prec = 2 * MAX_EXPR_CHARS + 60
            shown = format(value.quantize(Decimal(1).scaleb(-(places + 2))), "f")
            status = "consistent" if abs(value - stated_value) <= tolerance(stated_clean) else "mismatch"
    except ArithmeticError:
        return dict(result, status="invalid", computed=None, detail="number too long to compare")
    return dict(result, status=status, computed=shown, detail=None)


def run_checks(sentence: Dict, document_numbers: Iterable[Decimal]) -> Optional[list]:
    entries = sentence.get("checks")
    if not entries:
        return None
    known = set(document_numbers)
    return [check(entry if isinstance(entry, dict) else {}, str(sentence.get("text") or ""), known)
            for entry in entries]
