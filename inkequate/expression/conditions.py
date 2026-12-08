"""Single-variable sign conditions with principal-real-square-root semantics.

The teaching scenario is the classic rewrite of a radicand ``x * x`` inside a
square root into a bare ``x``.  For the *principal* real square root,

    sqrt(x * x) = sqrt(x**2) = |x|,

so the verdict depends on the single-variable condition supplied for the
current comparison:

* ``x > 0`` / ``x >= 0`` — ``sqrt(x*x)`` and ``x`` agree on the condition
  domain, so the pair is ``equivalent``;
* ``x < 0`` / ``x <= 0`` — the forms differ; a numeric witness that satisfies
  the condition and makes **both** expressions real-valued (``x = -1`` gives
  ``1`` versus ``-1``) proves ``different``;
* if no admissible number makes both expressions evaluable as real numbers
  (for instance ``sqrt(x)`` under ``x < 0``), the pair is returned as
  ``review`` — "leave for further review" — rather than guessing a verdict.

A condition is always scoped to one comparison call.  Frozen classroom cards
keep the revisions (and optional condition snapshots) they were attached with;
running the same check under another condition only changes that new run.
"""

from dataclasses import dataclass
from decimal import Decimal, getcontext
from fractions import Fraction
import math
import re

from .expr import OutsidePolynomial, multiply, polynomial

getcontext().prec = 60

OPS = ("=", "!=", ">", ">=", "<", "<=")

_OP_ALIASES = {
    "=": "=", "==": "=", "eq": "=", "equal": "=", "等于": "=", "＝": "=",
    "!=": "!=", "<>": "!=", "ne": "!=", "noteq": "!=", "不等于": "!=", "≠": "!=",
    ">": ">", "gt": ">", "greater": ">", "大于": ">", "＞": ">",
    ">=": ">=", "ge": ">=", "gte": ">=", "大于等于": ">=", "不小于": ">=", "≥": ">=",
    "<": "<", "lt": "<", "less": "<", "小于": "<", "＜": "<",
    "<=": "<=", "le": "<=", "lte": "<=", "小于等于": "<=", "不大于": "<=", "≤": "<=",
}

_KEYWORD_CONDITIONS = {
    "positive": ("x", ">", Fraction(0)),
    "strictlypositive": ("x", ">", Fraction(0)),
    "negative": ("x", "<", Fraction(0)),
    "strictlynegative": ("x", "<", Fraction(0)),
    "nonnegative": ("x", ">=", Fraction(0)),
    "nonpositive": ("x", "<=", Fraction(0)),
    "zero": ("x", "=", Fraction(0)),
    "nonzero": ("x", "!=", Fraction(0)),
}

_FULLWIDTH = str.maketrans({"＞": ">", "＜": "<", "≥": ">=", "≤": "<=",
                            "＝": "=", "≠": "!=", "　": " "})

_NUMBER = r"[+-]?\d+(?:/\d+)?(?:\.\d+)?"


class ConditionError(ValueError):
    """The supplied condition cannot be understood or applied."""


class NotEvaluable(ConditionError):
    """A tree contains a symbol/shape that has no numeric value here."""


class NonReal(ConditionError):
    """A real-valued evaluation is impossible (for example a negative radicand)."""


class UndefinedValue(ConditionError):
    """Evaluation is undefined (for example division by zero)."""


class RootUnresolved(ConditionError):
    """A root cannot be reduced through the supported square pattern."""


def format_fraction(value):
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def json_number(value):
    value = Fraction(value)
    if value.denominator == 1:
        return value.numerator
    return float(value)


def normalize_op(raw):
    if raw is None:
        raise ConditionError("A condition needs a comparison operator.")
    key = str(raw).strip().casefold().replace(" ", "")
    op = _OP_ALIASES.get(key) or _OP_ALIASES.get(str(raw).strip())
    if op is None:
        raise ConditionError(f"Unsupported comparison operator {raw!r}.")
    return op


def parse_number(raw):
    if isinstance(raw, bool):
        raise ConditionError("A condition bound must be a number.")
    if isinstance(raw, Fraction):
        return raw
    if isinstance(raw, int):
        return Fraction(raw)
    if isinstance(raw, float):
        return Fraction(str(raw))
    if isinstance(raw, str):
        text = raw.strip().replace(" ", "")
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            return Fraction(int(numerator), int(denominator))
        return Fraction(text)
    raise ConditionError(f"Unsupported condition bound {raw!r}.")


@dataclass(frozen=True)
class Condition:
    """One single-variable inequality or equality, e.g. ``x < 0``."""

    variable: str
    op: str
    bound: Fraction

    def holds(self, value):
        value = Fraction(value)
        if self.op == "=":
            return value == self.bound
        if self.op == "!=":
            return value != self.bound
        if self.op == ">":
            return value > self.bound
        if self.op == ">=":
            return value >= self.bound
        if self.op == "<":
            return value < self.bound
        return value <= self.bound

    @property
    def symbol(self):
        return {"=": "=", "!=": "≠", ">": ">", ">=": "≥",
                "<": "<", "<=": "≤"}[self.op]

    @property
    def text(self):
        return f"{self.variable} {self.symbol} {format_fraction(self.bound)}"

    def public(self):
        return {"variable": self.variable, "op": self.op,
                "value": json_number(self.bound), "text": self.text}


def parse_condition_text(text):
    """Parse compact forms such as ``x<0``, ``x ≥ -1/2`` or ``0<x``."""
    translated = text.translate(_FULLWIDTH)
    for word, op in (("大于等于", ">="), ("小于等于", "<="), ("不等于", "!="),
                     ("大于", ">"), ("小于", "<"), ("等于", "=")):
        translated = translated.replace(word, op)
    compact = re.sub(r"\s+", "", translated)
    match = re.fullmatch(rf"([A-Za-z])(>=|<=|!=|=|>|<)({_NUMBER})", compact)
    if match:
        return match.group(1).casefold(), normalize_op(match.group(2)), parse_number(match.group(3))
    reversed_match = re.fullmatch(rf"({_NUMBER})(>=|<=|!=|=|>|<)([A-Za-z])", compact)
    if reversed_match:
        bound = parse_number(reversed_match.group(1))
        op = normalize_op(reversed_match.group(2))
        flipped = {">": "<", "<": ">", ">=": "<=", "<=": ">=", "=": "=", "!=": "!="}
        return reversed_match.group(3).casefold(), flipped[op], bound
    return None


def parse_condition(spec):
    """Normalize a condition given as a Condition, text, mapping, or keyword.

    ``None`` and blank strings mean "no condition" (the legacy comparison).
    """
    if spec is None:
        return None
    if isinstance(spec, Condition):
        return spec
    if isinstance(spec, str):
        text = spec.strip()
        if not text:
            return None
        keyword = text.casefold().replace(" ", "").replace("_", "")
        if keyword in _KEYWORD_CONDITIONS:
            variable, op, bound = _KEYWORD_CONDITIONS[keyword]
            return Condition(variable, op, bound)
        parsed = parse_condition_text(text)
        if parsed is None:
            raise ConditionError(
                f"Unsupported single-variable condition {spec!r}; use something like 'x>0' or {{'variable':'x','op':'<','value':0}}.")
        return Condition(*parsed)
    if isinstance(spec, dict):
        if "text" in spec and not any(key in spec for key in ("op", "operator", "relation")):
            return parse_condition(spec["text"])
        variable = spec.get("variable") or spec.get("var") or spec.get("name") or "x"
        if not isinstance(variable, str) or not re.fullmatch(r"[A-Za-z]", variable.strip()):
            raise ConditionError("A single-variable condition needs one variable letter.")
        op_raw = spec.get("op") or spec.get("operator") or spec.get("relation") or spec.get("symbol")
        if op_raw is None:
            raise ConditionError("A condition needs an operator such as '>', '<', '>=', '<=', '=' or '!='.")
        value_raw = spec.get("value", spec.get("bound", spec.get("rhs")))
        if value_raw is None:
            raise ConditionError("A condition needs a numeric bound.")
        return Condition(variable.strip().casefold(), normalize_op(op_raw), parse_number(value_raw))
    raise ConditionError("A condition must be text or an object with variable/op/value.")


# ---------------------------------------------------------------------------
# Exact-ish real evaluation with principal square roots
# ---------------------------------------------------------------------------

class RealValue:
    """A real number kept exactly as a Fraction when rational, plus a Decimal."""

    __slots__ = ("exact", "approx")

    def __init__(self, exact=None, approx=None):
        self.exact = exact
        self.approx = approx


def rational(value):
    fraction = Fraction(value)
    return RealValue(fraction, Decimal(fraction.numerator) / Decimal(fraction.denominator))


def decimal_value(value):
    return RealValue(None, value if isinstance(value, Decimal) else Decimal(str(value)))


def apply_op(op, left, right):
    if op == "+":
        if left.exact is not None and right.exact is not None:
            return rational(left.exact + right.exact)
        return decimal_value(left.approx + right.approx)
    if op == "-":
        if left.exact is not None and right.exact is not None:
            return rational(left.exact - right.exact)
        return decimal_value(left.approx - right.approx)
    if op == "*":
        if left.exact is not None and right.exact is not None:
            return rational(left.exact * right.exact)
        return decimal_value(left.approx * right.approx)
    if op == "/":
        if right.exact is not None and right.exact == 0:
            raise UndefinedValue("Division by zero.")
        if right.approx is not None and right.approx == 0:
            raise UndefinedValue("Division by zero.")
        if left.exact is not None and right.exact is not None:
            return rational(left.exact / right.exact)
        return decimal_value(left.approx / right.approx)
    raise NotEvaluable(f"Unsupported operator {op!r}.")


def power_real(base, exponent):
    result = rational(Fraction(1))
    for _ in range(exponent):
        result = apply_op("*", result, base)
    return result


def perfect_square_fraction(value):
    """Return the non-negative rational square root, or None if not a rational square."""
    value = Fraction(value)
    root_numerator = math.isqrt(value.numerator)
    root_denominator = math.isqrt(value.denominator)
    if root_numerator * root_numerator == value.numerator and \
            root_denominator * root_denominator == value.denominator:
        return Fraction(root_numerator, root_denominator)
    return None


def principal_sqrt(value):
    if value.exact is not None:
        radicand = value.exact
        if radicand < 0:
            raise NonReal(f"Principal square root is not real for radicand {format_fraction(radicand)}.")
        root = perfect_square_fraction(radicand)
        if root is not None:
            return rational(root)
        radicand_decimal = Decimal(radicand.numerator) / Decimal(radicand.denominator)
        return decimal_value(radicand_decimal.sqrt())
    if value.approx is not None and value.approx < 0:
        if value.approx < Decimal("-1e-40"):
            raise NonReal("Principal square root of a negative radicand is not real.")
        return decimal_value(Decimal(0))
    return decimal_value(value.approx.sqrt())


def evaluate(part, environment):
    """Evaluate a supported tree at ``environment`` (variable -> Fraction).

    Raises NotEvaluable/NonReal/UndefinedValue when the expression has no real
    numeric value at that assignment.
    """
    kind = part["kind"]
    children = part["children"]
    if kind == "atom":
        label = part["value"]
        if label.isdecimal():
            return rational(Fraction(int(label)))
        if label in environment:
            return rational(environment[label])
        raise NotEvaluable(f"Variable {label} has no assigned value.")
    if kind == "binary":
        return apply_op(part["value"], evaluate(children["left"], environment),
                        evaluate(children["right"], environment))
    if kind == "frac":
        return apply_op("/", evaluate(children["top"], environment),
                        evaluate(children["bottom"], environment))
    if kind == "scripts":
        # Indexed annotations (x_1, y_2, ...) are symbols, not numeric powers.
        if "sub" in children:
            raise NotEvaluable("Indexed symbol cannot be evaluated as a number.")
        exponent_value = evaluate(children["sup"], environment)
        exponent = exponent_value.exact
        if exponent is None or exponent.denominator != 1 or not 1 <= exponent <= 8:
            raise NotEvaluable("Power exponent must be a constant integer from 1 to 8.")
        return power_real(evaluate(children["base"], environment), int(exponent))
    if kind == "root":
        return principal_sqrt(evaluate(children["body"], environment))
    raise NotEvaluable(f"Unsupported expression node {kind!r}.")


def values_equal(left, right):
    if left.exact is not None and right.exact is not None:
        return left.exact == right.exact
    if left.approx is None or right.approx is None:
        return False
    scale = max(Decimal(1), abs(left.approx), abs(right.approx))
    return abs(left.approx - right.approx) <= Decimal("1e-48") * scale


def display_value(value):
    if value.exact is not None:
        return format_fraction(value.exact)
    return format(round(value.approx, 12), "f").rstrip("0").rstrip(".") or "0"


# ---------------------------------------------------------------------------
# Witness search: an inequality needs an admissible, evaluable number
# ---------------------------------------------------------------------------

def ordered_candidates(condition):
    """Deterministic, small-first candidate numbers, including the bound."""
    ordered = [Fraction(0)]
    for magnitude in range(1, 13):
        ordered.append(Fraction(magnitude))
        ordered.append(Fraction(-magnitude))
    for text in ("1/2", "-1/2", "1/4", "-1/4", "3/2", "-3/2", "1/8", "-1/8"):
        ordered.append(parse_number(text))
    bound = condition.bound
    ordered.append(bound)
    for delta in (Fraction(1), Fraction(-1), Fraction(1, 2), Fraction(-1, 2),
                  Fraction(1, 4), Fraction(-1, 4)):
        ordered.append(bound + delta)
    seen, unique = set(), []
    for value in ordered:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return [value for value in unique if condition.holds(value)]


def search_witness(left, right, condition):
    """Find a number satisfying the condition where both trees are real and differ."""
    blocked_left, blocked_right = {}, {}
    first_blocked = None
    exact_witness = None
    numeric_witness = None
    checked = both_points = equal_points = 0

    def make_witness(value, left_value, right_value):
        return {
            "variable": condition.variable,
            "value": format_fraction(value),
            "condition": condition.text,
            "left": display_value(left_value),
            "right": display_value(right_value),
        }

    for value in ordered_candidates(condition):
        checked += 1
        environment = {condition.variable: value}
        try:
            left_value = evaluate(left, environment)
        except (NotEvaluable, NonReal, UndefinedValue) as exc:
            key = type(exc).__name__
            blocked_left[key] = blocked_left.get(key, 0) + 1
            if first_blocked is None:
                first_blocked = {"side": "left", "value": format_fraction(value), "reason": str(exc)}
            continue
        try:
            right_value = evaluate(right, environment)
        except (NotEvaluable, NonReal, UndefinedValue) as exc:
            key = type(exc).__name__
            blocked_right[key] = blocked_right.get(key, 0) + 1
            if first_blocked is None:
                first_blocked = {"side": "right", "value": format_fraction(value), "reason": str(exc)}
            continue
        both_points += 1
        if not values_equal(left_value, right_value):
            witness = make_witness(value, left_value, right_value)
            if left_value.exact is not None and right_value.exact is not None:
                exact_witness = witness
                break
            if numeric_witness is None:
                numeric_witness = witness
            continue
        equal_points += 1
    witness = exact_witness or numeric_witness
    if witness is not None:
        return {
            "found": True,
            "witness": witness,
            "exact": exact_witness is not None,
            "checked": checked,
            "candidates": len(ordered_candidates(condition)),
        }
    return {
        "found": False,
        "checked": checked,
        "candidates": len(ordered_candidates(condition)),
        "both_evaluable_points": both_points,
        "equal_points": equal_points,
        "blocked_left": blocked_left,
        "blocked_right": blocked_right,
        "first_blocked": first_blocked,
    }


def probe_summary(probe):
    return {key: probe[key] for key in (
        "checked", "candidates", "both_evaluable_points", "equal_points",
        "blocked_left", "blocked_right", "first_blocked")}


# ---------------------------------------------------------------------------
# Symbolic condition resolution of principal roots of square factors
# ---------------------------------------------------------------------------

def linear_square(poly, variable):
    """If ``poly == Q*Q`` for a constant-or-linear Q in ``variable``, return Q."""
    allowed_terms = {(), (variable,), (variable, variable)}
    if set(poly) - allowed_terms:
        return None
    squared = poly.get((variable, variable), Fraction(0))
    linear = poly.get((variable,), Fraction(0))
    constant = poly.get((), Fraction(0))
    if squared != 0:
        leading = perfect_square_fraction(squared)
        if leading is None:
            return None
        q_constant = linear / (2 * leading)
        q = {(): q_constant, (variable,): leading}
        if multiply(q, q) != poly:
            return None
        return {term: coefficient for term, coefficient in q.items() if coefficient}
    if linear != 0:
        return None
    if constant != 0:
        root = perfect_square_fraction(constant)
        if root is None:
            return None
        return {(): root}
    return {}


def negate_poly(poly):
    return {term: -coefficient for term, coefficient in poly.items() if coefficient != 0}


def resolve_absolute(q, condition):
    """Resolve ``|Q(x)|`` under ``condition`` to a signed polynomial, or None."""
    variable = condition.variable
    q_constant = q.get((), Fraction(0))
    q_linear = q.get((variable,), Fraction(0))
    if q_linear == 0:
        return q if q_constant >= 0 else negate_poly(q)
    if condition.op == "=":
        value = q_linear * condition.bound + q_constant
        return q if value >= 0 else negate_poly(q)
    if condition.op == "!=":
        # Removing one point from the real line leaves both signs available for
        # any non-constant linear factor.
        return None
    root = -q_constant / q_linear
    if condition.holds(root) and root != condition.bound:
        # The factor's zero lies strictly inside the condition ray: its sign flips.
        return None
    if condition.op in (">", ">="):
        keeps_q = q_linear > 0          # sign as x -> +infinity
    else:
        keeps_q = q_linear < 0          # sign as x -> -infinity
    return q if keeps_q else negate_poly(q)


def make_root_resolver(condition):
    def resolve(body, resolve_root):
        body_poly = polynomial(body, resolve_root)
        square_factor = linear_square(body_poly, condition.variable)
        if square_factor is None:
            raise RootUnresolved("The radicand is not a square of a supported linear expression.")
        resolved = resolve_absolute(square_factor, condition)
        if resolved is None:
            raise RootUnresolved("The sign of the square factor is not fixed by the condition.")
        return resolved
    return resolve


def symbolic_verdict(left, right, condition):
    """Return 'equivalent'/'different' via exact condition-resolved polynomials."""
    resolver = make_root_resolver(condition)
    try:
        left_poly = polynomial(left, resolver)
        right_poly = polynomial(right, resolver)
    except (OutsidePolynomial, RootUnresolved):
        return None
    return "equivalent" if left_poly == right_poly else "different"


# ---------------------------------------------------------------------------
# Public entry point used by expr.compare(..., condition=...)
# ---------------------------------------------------------------------------

def review_result(condition, detail, probe=None):
    result = {
        "result": "review",
        "detail": detail,
        "condition": condition.public(),
        "review_required": True,
    }
    if probe is not None:
        result["witness_check"] = probe_summary(probe)
    return result


def point_verdict(left, right, condition):
    point = condition.bound
    environment = {condition.variable: point}
    try:
        left_value = evaluate(left, environment)
        right_value = evaluate(right, environment)
    except (NotEvaluable, NonReal, UndefinedValue) as exc:
        return review_result(
            condition,
            f"At the condition point {condition.text}, at least one expression is not a "
            f"real-valued number ({exc}); the comparison is left for review.")
    witness = {
        "variable": condition.variable,
        "value": format_fraction(point),
        "condition": condition.text,
        "left": display_value(left_value),
        "right": display_value(right_value),
    }
    if values_equal(left_value, right_value):
        return {
            "result": "equivalent",
            "detail": f"At {condition.text}, both expressions evaluate to {witness['left']} "
                      f"using the principal real square root.",
            "condition": condition.public(), "witness": witness, "basis": "condition-point",
        }
    return {
        "result": "different",
        "detail": f"At {condition.text}, the expressions evaluate to {witness['left']} and "
                  f"{witness['right']}; the admissible number proves they differ.",
        "condition": condition.public(), "witness": witness, "basis": "condition-point",
    }


def compare_under_condition(left, right, condition):
    """Compare two trees under one caller-supplied single-variable condition.

    Returns the standard comparison shape plus ``condition`` and, for
    ``different`` verdicts, an admissible ``witness``.  Cases that cannot be
    decided under the witness/evaluability policy return ``result == "review"``.
    """
    parsed = parse_condition(condition)
    if parsed is None:
        from .expr import compare as legacy_compare
        return legacy_compare(left, right)

    if parsed.op == "=":
        return point_verdict(left, right, parsed)

    symbolic = symbolic_verdict(left, right, parsed)
    probe = search_witness(left, right, parsed)

    if probe["found"]:
        witness = probe["witness"]
        detail = (
            f"Under the condition {parsed.text}, the admissible value "
            f"{witness['variable']} = {witness['value']} satisfies the condition and makes "
            f"both expressions real-valued: {witness['left']} versus {witness['right']}. "
            "The forms are different (real square roots use the principal value)."
        )
        return {
            "result": "different",
            "detail": detail,
            "condition": parsed.public(),
            "witness": witness,
            "basis": "witness",
            "checked_candidates": probe["checked"],
        }

    if symbolic == "equivalent":
        return {
            "result": "equivalent",
            "detail": f"Under the condition {parsed.text}, principal square roots resolve to "
                      "the same exact form over the whole condition domain.",
            "condition": parsed.public(),
            "basis": "condition-algebra",
            "witness_check": probe_summary(probe),
        }

    if symbolic == "different":
        return review_result(
            parsed,
            f"The exact forms differ under {parsed.text}, but no number satisfying the "
            "condition made both expressions evaluable with a differing value; the pair is "
            "left for review.",
            probe)

    if probe["both_evaluable_points"] > 0 and \
            probe["equal_points"] == probe["both_evaluable_points"] and \
            not probe["blocked_left"] and not probe["blocked_right"]:
        return review_result(
            parsed,
            f"Sampled values satisfying {parsed.text} all agree, but the root structure cannot "
            "be reduced by the supported exact rules; the pair is left for review.",
            probe)

    blocked = probe["first_blocked"]
    if blocked is not None:
        reason = (f"At candidate {blocked['value']}, the {blocked['side']} expression is not "
                  f"evaluable as a real number ({blocked['reason']}).")
    else:
        reason = "No admissible candidate number was available."
    return review_result(
        parsed,
        f"Cannot judge the inequality under {parsed.text}: the witness gate fails because "
        f"both expressions must take real values at a number satisfying the condition. "
        f"{reason} The pair is left for review.",
        probe)
