"""Data receipts: a value read from a JSON or CSV response instead of a quote from a page.

A receipt {"url": "<API query>", "data": {"path": [...], "value": "58503211.7"}, "stance": ...}
says: this query returns this value at this path. `verify.py` runs the query itself, walks the path
and compares. Path steps: a string is an object key (or a CSV column), an integer is a list index, and
an object such as {"partnerDesc": "United Kingdom"} picks the one list element (or CSV row) whose
fields equal those values. A filter that matches no element or several is an error, never a guess.
"""

import csv
import io
import json
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, List, Optional, Tuple

from arith import tolerance
from receipts_lib import normalise


class PathError(Exception):
    pass


def parse_table(text: str) -> Any:
    """JSON if it parses, else CSV as a list of row objects (header row = keys)."""
    try:
        return json.loads(text, parse_float=Decimal)  # keep 9007199254740993.0 exact
    except ValueError:
        pass
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except csv.Error as error:
        raise PathError("CSV could not be read ({})".format(error))
    if not rows:
        raise PathError("response is neither JSON nor CSV with a header row")
    return rows


def _literal(value: Any) -> str:
    """How the response wrote a value: true/false/null as JSON spells them, numbers as written."""
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    return str(value)


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool) or left is None or right is None:
        return _literal(left) == _literal(right)  # True is not 1, None is not "None"
    if left == right:
        return True
    try:
        return Decimal(str(left).replace(",", "")) == Decimal(str(right).replace(",", ""))
    except InvalidOperation:
        return normalise(str(left)) == normalise(str(right))


def walk(document: Any, path: List[Any]) -> Any:
    current = document
    for step_number, step in enumerate(path, 1):
        where = "step {} {}".format(step_number, json.dumps(step, ensure_ascii=False))
        if isinstance(step, bool):
            raise PathError("{}: not a key, index or filter".format(where))
        if isinstance(step, str):
            if not isinstance(current, dict) or step not in current:
                raise PathError("{}: no such key".format(where))
            current = current[step]
        elif isinstance(step, int):
            if not isinstance(current, list) or not -len(current) <= step < len(current):
                raise PathError("{}: no such index".format(where))
            current = current[step]
        elif isinstance(step, dict) and step:
            if not isinstance(current, list):
                raise PathError("{}: filter needs a list".format(where))
            matches = [
                item for item in current
                if isinstance(item, dict)
                and all(key in item and _same(item[key], value) for key, value in step.items())
            ]
            if len(matches) != 1:
                raise PathError("{}: {} elements match, need exactly 1".format(where, len(matches)))
            current = matches[0]
        else:
            raise PathError("{}: not a key, index or filter".format(where))
    if isinstance(current, (dict, list)):
        raise PathError("path ends at an object or list, not a value")
    return current


def compare(actual: Any, expected: str) -> bool:
    """Numbers compare at the precision `expected` is written with; text after normalisation."""
    if actual is None or isinstance(actual, bool):
        return _literal(actual) == expected.strip()
    expected_clean = expected.replace(",", "").strip()
    try:
        expected_number = Decimal(expected_clean)
        actual_number = Decimal(str(actual).replace(",", "").strip())
    except InvalidOperation:
        return normalise(str(actual)) == normalise(expected)
    if not (expected_number.is_finite() and actual_number.is_finite()):
        return False
    try:
        # Bounds from the short written value are exact; Decimal comparisons never round.
        with localcontext() as context:
            context.prec = len(expected_clean) + 10
            margin = tolerance(expected_clean)
            return expected_number - margin <= actual_number <= expected_number + margin
    except ArithmeticError:
        return False


def check(text: str, spec: Any) -> Tuple[str, Optional[str], Optional[str]]:
    """Return (status, actual value as text, detail) for a fetched response and a receipt's data spec."""
    if not isinstance(spec, dict) or not isinstance(spec.get("path"), list) or not spec["path"]:
        return "not_found", None, "data.path must be a non-empty list"
    if not isinstance(spec.get("value"), str) or not spec["value"].strip():
        return "not_found", None, "data.value must be a non-empty string"
    try:
        actual = walk(parse_table(text), spec["path"])
    except PathError as error:
        return "not_found", None, str(error)
    shown = _literal(actual)
    if compare(actual, spec["value"]):
        return "verified", shown, None
    return "not_found", shown, "value at path is {}, receipt says {}".format(shown, spec["value"])
