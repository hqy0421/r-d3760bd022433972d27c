"""Equivalence-interval adjudication against pre-declared equivalence bounds.

The review question is a TOST-style containment check: a reported confidence
interval must lie *entirely inside* the pre-declared equivalence range to
support equivalence.  Four presentation states are kept distinct:

* ``contained`` -- both endpoints are strictly inside the bounds (supports);
* ``touching``  -- an endpoint equals a bound exactly (boundary contact);
* ``crossing``  -- the interval overlaps the range but extends past a bound;
* ``outside``   -- the interval is disjoint from the range.

Only intervals sharing the scope's confidence level and belonging to a
convertible unit family take part in the formal determination.  Other
confidence levels and non-convertible dimensions are reported as background
and never enter the formal merge.

All arithmetic is exact: decimal strings are parsed with :class:`Decimal` and
compared with exact orderings.  Cross-unit conversion uses a common scale with
integer factors only (temperature delta: degC x9, degF x5 -- exactly the
physical relation 1 degC delta = 9/5 degF delta; relative change: ratio x100
to percent).  Every verdict carries a ``basis`` that records the original
interval, the declared bounds, the converted values and the individual
comparisons; :func:`recompute_basis` independently re-derives the verdict from
the original strings.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from claimtether.manuscript import DIMENSIONS, normalize_confidence

BASIS_SCHEMA = "claimtether.equivalence-basis.v1"
SUMMARY_SCHEMA = "claimtether.equivalence-run.v1"

CONTAINED = "contained"
TOUCHING = "touching"
CROSSING = "crossing"
OUTSIDE = "outside"
STATUSES = (CONTAINED, TOUCHING, CROSSING, OUTSIDE)

STATUS_LABELS = {
    CONTAINED: "完整落在界值内，支持等效",
    TOUCHING: "触碰界值（端点与界值相等）",
    CROSSING: "跨界（与范围重叠但端点超出界值）",
    OUTSIDE: "区间完全在等效范围外",
}

# Exact multiplicative factors to a common scale per dimension family.
SCALE_FACTORS = {
    "temperature_delta": {"c": Decimal(9), "f": Decimal(5)},
    "relative_change": {"ratio": Decimal(100), "percent": Decimal(1)},
    "percentage_point": {"pp": Decimal(1)},
}

# Human-readable exclusion reasons for background intervals.
REASON_CONFIDENCE = "confidence_mismatch"
REASON_UNIT = "unit_inconvertible"
REASON_INTERVAL = "interval_missing"
REASON_SCOPE = "scope_mismatch"


class EquivalenceError(ValueError):
    """Raised when equivalence inputs or a basis are malformed."""


def parse_decimal(value, field="value"):
    """Parse a decimal string (or Decimal) exactly; reject non-finite."""
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, (int, float)):
        # Callers serialize numerics as strings; accept ints defensively but
        # never floats (binary approximation would break exact boundary work).
        if isinstance(value, float):
            raise EquivalenceError(f"{field} must be a decimal string, not float")
        number = Decimal(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise EquivalenceError(f"missing {field}")
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise EquivalenceError(f"invalid decimal for {field}: {value!r}") from exc
    else:
        raise EquivalenceError(f"{field} must be a decimal string")
    if not number.is_finite():
        raise EquivalenceError(f"{field} must be finite")
    return number


def decimal_text(number):
    """Plain decimal string without scientific notation."""
    return format(number, "f")


def as_number(value, field="value"):
    """Coerce an exact numeric input (string/Decimal/Fraction/int)."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    if isinstance(value, str):
        return parse_decimal(value, field)
    raise EquivalenceError(f"{field} must be a decimal string or exact number")


def dimension_of(unit):
    try:
        return DIMENSIONS[unit]
    except KeyError as exc:
        raise EquivalenceError(f"unknown effect unit {unit!r}") from exc


def scale_factor(unit):
    dimension = dimension_of(unit)
    try:
        return SCALE_FACTORS[dimension][unit]
    except KeyError as exc:  # pragma: no cover - registry mirrors DIMENSIONS
        raise EquivalenceError(f"no conversion scale for unit {unit!r}") from exc


def scaled(value, unit):
    """Convert a reported endpoint to the exact common scale."""
    return parse_decimal(value, "endpoint") * scale_factor(unit)


def to_fraction(value):
    """Exact rational view of a decimal string/Decimal."""
    return Fraction(parse_decimal(value))


def convert_fraction(value_fraction, from_unit, to_unit):
    """Exact conversion between units of the same dimension family.

    The common scale satisfies ``factor(u) * value_u``; hence
    ``value_to = value_from * factor(from) / factor(to)``.
    """
    if dimension_of(from_unit) != dimension_of(to_unit):
        raise EquivalenceError("units belong to different dimensions")
    return value_fraction * Fraction(scale_factor(from_unit)) / Fraction(scale_factor(to_unit))


def render_fraction(fraction, digits=12):
    """Render an exact fraction as a decimal string.

    Returns ``(text, exact)``.  Terminating decimals are rendered exactly;
    non-terminating ones are rounded to ``digits`` places and flagged.
    """
    denominator = fraction.denominator
    residual = denominator
    while residual % 2 == 0:
        residual //= 2
    while residual % 5 == 0:
        residual //= 5
    exact = residual == 1
    if exact:
        return decimal_text(Decimal(fraction.numerator) / Decimal(fraction.denominator)), True
    from decimal import getcontext, ROUND_HALF_EVEN

    getcontext().prec = 50
    quantized = (Decimal(fraction.numerator) / Decimal(fraction.denominator)).quantize(
        Decimal(1).scaleb(-digits), rounding=ROUND_HALF_EVEN
    )
    return decimal_text(quantized).rstrip("0").rstrip("."), False


def classify_interval(low, high, lower, upper):
    """Classify one interval against one range on a common exact scale.

    Accepts decimal strings, Decimals or Fractions; all comparisons are exact.
    The precedence implements the four presentation buckets of the review rule.
    """
    a, b = as_number(low, "interval_low"), as_number(high, "interval_high")
    lo, hi = as_number(lower, "bound_lower"), as_number(upper, "bound_upper")
    if a > b:
        raise EquivalenceError("interval low must not exceed high")
    if lo >= hi:
        raise EquivalenceError("equivalence bounds must satisfy lower < upper")
    if b < lo or a > hi:
        return OUTSIDE
    if a >= lo and b <= hi:
        # Whole closed interval inside the range: equality means contact.
        return TOUCHING if (a == lo or b == hi) else CONTAINED
    # Not contained and not disjoint: exact endpoint contact with the bound
    # from the outside is still "touching"; everything else crosses.
    if b == lo or a == hi:
        return TOUCHING
    return CROSSING


# Backwards-friendly short alias.
classify = classify_interval


def contact_flags(low, high, lower, upper):
    """Return ``(touches, crosses)`` bound-name lists for detail rendering."""
    a, b = as_number(low), as_number(high)
    lo, hi = as_number(lower), as_number(upper)
    touches = [name for name, edge in (("lower", lo), ("upper", hi))
               if a == edge or b == edge]
    crosses = []
    if a < lo and b > lo:
        crosses.append("lower")
    if b > hi and a < hi:
        crosses.append("upper")
    return touches, crosses


def _check(check_id, expression, actual, passed):
    return {"id": check_id, "expression": expression, "actual": actual, "pass": bool(passed)}


def build_basis(*, key=None, low, high, confidence, unit,
                lower, upper, bounds_unit, declared_confidence=None,
                formal_eligible=True, exclusion_reason=None):
    """Build the self-contained adjudication basis for one interval.

    The basis records original strings, exact scaled conversions, the
    human-readable conversion into the declared unit, every comparison used
    and the resulting status.  It contains everything :func:`recompute_basis`
    needs to reproduce the verdict without trusting the stored status.
    """
    reported_conf = normalize_confidence(confidence)
    declared_conf = (normalize_confidence(declared_confidence)
                     if declared_confidence is not None else reported_conf)
    conf_equal = reported_conf == declared_conf

    iv_dim = dimension_of(unit)
    b_dim = dimension_of(bounds_unit)
    convertible = iv_dim == b_dim

    a_s = scaled(low, unit)
    b_s = scaled(high, unit)
    lo_s = scaled(lower, bounds_unit)
    hi_s = scaled(upper, bounds_unit)
    status = classify_interval(a_s, b_s, lo_s, hi_s)
    touches, crosses = contact_flags(a_s, b_s, lo_s, hi_s)

    checks = [
        _check("interval_order", "low <= high", f"{decimal_text(a_s)} <= {decimal_text(b_s)}", a_s <= b_s),
        _check("bounds_order", "lower < upper", f"{decimal_text(lo_s)} < {decimal_text(hi_s)}", lo_s < hi_s),
        _check("low_ge_lower", "interval_low >= bound_lower (common scale)",
               f"{decimal_text(a_s)} >= {decimal_text(lo_s)}", a_s >= lo_s),
        _check("high_le_upper", "interval_high <= bound_upper (common scale)",
               f"{decimal_text(b_s)} <= {decimal_text(hi_s)}", b_s <= hi_s),
        _check("low_gt_lower", "interval_low > bound_lower (strict interior)",
               f"{decimal_text(a_s)} > {decimal_text(lo_s)}", a_s > lo_s),
        _check("high_lt_upper", "interval_high < bound_upper (strict interior)",
               f"{decimal_text(b_s)} < {decimal_text(hi_s)}", b_s < hi_s),
        _check("low_eq_lower", "interval_low == bound_lower",
               f"{decimal_text(a_s)} == {decimal_text(lo_s)}", a_s == lo_s),
        _check("high_eq_upper", "interval_high == bound_upper",
               f"{decimal_text(b_s)} == {decimal_text(hi_s)}", b_s == hi_s),
        _check("disjoint_below", "interval_high < bound_lower",
               f"{decimal_text(b_s)} < {decimal_text(lo_s)}", b_s < lo_s),
        _check("disjoint_above", "interval_low > bound_upper",
               f"{decimal_text(a_s)} > {decimal_text(hi_s)}", a_s > hi_s),
        _check("confidence_equal", "reported confidence == declared confidence",
               f"{reported_conf} == {declared_conf}", conf_equal),
        _check("units_convertible", "interval dimension == bounds dimension",
               f"{iv_dim} == {b_dim}", convertible),
    ]

    conversion = {
        "method": "exact_common_scale",
        "dimension": iv_dim if convertible else None,
        "scale_note": (
            "公共尺度按整数因子精确相乘，无除法舍入；温差族满足 1°C 温差 = 9/5°F 温差，"
            "相对变化族满足 ratio x100 = percent。"
        ),
        "factors": {u: str(f) for u, f in SCALE_FACTORS.get(iv_dim, {}).items()},
        "interval_scaled": {"low": decimal_text(a_s), "high": decimal_text(b_s)},
        "bounds_scaled": {"lower": decimal_text(lo_s), "upper": decimal_text(hi_s)},
    }

    # Human-facing cross-unit conversions (exact rationals, rounded display only).
    if convertible and unit != bounds_unit:
        lo_in_iv, exact_lo = render_fraction(convert_fraction(to_fraction(lower), bounds_unit, unit))
        hi_in_iv, exact_hi = render_fraction(convert_fraction(to_fraction(upper), bounds_unit, unit))
        a_in_scope, exact_a = render_fraction(convert_fraction(to_fraction(low), unit, bounds_unit))
        b_in_scope, exact_b = render_fraction(convert_fraction(to_fraction(high), unit, bounds_unit))
        conversion["bounds_in_interval_unit"] = {
            "lower": lo_in_iv, "upper": hi_in_iv, "unit": unit,
            "exact": exact_lo and exact_hi,
        }
        conversion["interval_in_scope_unit"] = {
            "low": a_in_scope, "high": b_in_scope, "unit": bounds_unit,
            "exact": exact_a and exact_b,
        }
    elif convertible:
        conversion["bounds_in_interval_unit"] = {"lower": lower, "upper": upper, "unit": unit, "exact": True}
        conversion["interval_in_scope_unit"] = {"low": low, "high": high, "unit": bounds_unit, "exact": True}

    basis = {
        "schema": BASIS_SCHEMA,
        "observation_key": key,
        "rule": {
            "support": "仅当区间两端严格位于声明界值内侧（contained）时支持等效；",
            "contained": "low > lower 且 high < upper（公共尺度）",
            "touching": "未越界但至少一个端点与界值精确相等，或区间仅在界值点与范围接触",
            "crossing": "区间与等效范围重叠，但至少一个端点严格超出界值",
            "outside": "区间与等效范围无重叠（high < lower 或 low > upper）",
        },
        "confidence": {"declared": declared_conf, "reported": reported_conf, "equal": conf_equal},
        "units": {"scope": bounds_unit, "interval": unit, "dimension": iv_dim, "convertible": convertible},
        "original_interval": {"low": str(low), "high": str(high), "unit": unit, "confidence": str(confidence)},
        "declared_bounds": {"lower": str(lower), "upper": str(upper), "unit": bounds_unit},
        "conversion": conversion,
        "checks": checks,
        "touch_points": touches,
        "cross_points": crosses,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "supports_equivalence": status == CONTAINED,
        "formal_eligible": bool(formal_eligible and conf_equal and convertible),
        "exclusion_reason": exclusion_reason,
    }
    return basis


def recompute_basis(basis):
    """Independently recompute the verdict stored in a basis.

    Re-parses the original interval and declared bounds, converts them with the
    exact rational path into the declared unit and classifies.  Also verifies
    the recorded scaled values and comparison flags.  Returns a report dict;
    ``ok`` means the basis is internally consistent and reproduces ``status``.
    """
    errors = []
    if not isinstance(basis, dict) or basis.get("schema") != BASIS_SCHEMA:
        return {"ok": False, "matches": False, "status": None, "errors": ["not an equivalence basis"]}
    try:
        orig = basis["original_interval"]
        bounds = basis["declared_bounds"]
        low, high = orig["low"], orig["high"]
        unit = orig["unit"]
        lower, upper = bounds["lower"], bounds["upper"]
        bounds_unit = bounds["unit"]

        if dimension_of(unit) != dimension_of(bounds_unit):
            # Non-convertible evidence must not carry an adjudicated basis.
            errors.append("basis for non-convertible units")
            status = None
        else:
            a = convert_fraction(to_fraction(low), unit, bounds_unit)
            b = convert_fraction(to_fraction(high), unit, bounds_unit)
            lo = to_fraction(lower)
            hi = to_fraction(upper)
            status = classify_interval(a, b, lo, hi)

            conv = basis.get("conversion") or {}
            scaled_iv = conv.get("interval_scaled") or {}
            scaled_bd = conv.get("bounds_scaled") or {}
            if decimal_text(scaled(low, unit)) != scaled_iv.get("low"):
                errors.append("scaled interval low does not recompute")
            if decimal_text(scaled(high, unit)) != scaled_iv.get("high"):
                errors.append("scaled interval high does not recompute")
            if decimal_text(scaled(lower, bounds_unit)) != scaled_bd.get("lower"):
                errors.append("scaled bounds lower does not recompute")
            if decimal_text(scaled(upper, bounds_unit)) != scaled_bd.get("upper"):
                errors.append("scaled bounds upper does not recompute")

        expected_conf = normalize_confidence(basis["confidence"]["declared"])
        actual_conf = normalize_confidence(orig["confidence"])
        if basis["confidence"].get("equal") != (expected_conf == actual_conf):
            errors.append("confidence gate flag does not recompute")
        if bool(basis.get("formal_eligible")) != bool(
            basis["confidence"].get("equal") and dimension_of(orig["unit"]) == dimension_of(bounds_unit)
        ):
            errors.append("formal_eligible flag does not recompute")

        recorded = basis.get("status")
        matches = status == recorded
        if not matches:
            errors.append(f"status {recorded!r} not reproduced; recomputed {status!r}")
        expected_support = recorded == CONTAINED
        if bool(basis.get("supports_equivalence")) != expected_support:
            errors.append("supports_equivalence flag inconsistent with status")
        return {"ok": not errors, "matches": matches, "status": status, "errors": errors}
    except (EquivalenceError, KeyError, InvalidOperation, ZeroDivisionError) as exc:
        return {"ok": False, "matches": False, "status": None, "errors": [f"recompute failed: {exc}"]}


def evaluate_equivalence(scope, row):
    """Evaluate one corpus observation under an equivalence scope.

    Returns the candidate shape used by the review workspace: ``relation``
    is ``support`` for a formal contained interval, ``refute`` for any other
    formal interval state, and ``context`` for background/mismatched rows.
    The finer four-state result lives under ``equivalence``.
    """
    reasons = [f"{field}_mismatch"
               for field in ("population", "intervention", "comparator", "outcome", "method")
               if scope[field] != getattr(row, field)]
    citation = row.citation()
    interval = getattr(row, "interval", None)
    eq = {
        "mode": "equivalence",
        "formal": False,
        "status": None,
        "status_label": None,
        "supports_equivalence": False,
        "admission_reason": None,
        "basis": None,
        "interval": citation.get("interval"),
    }
    candidate = {"key": row.key, "relation": "context", "reasons": reasons,
                "citation": citation, "equivalence": eq}

    if reasons:
        eq["admission_reason"] = REASON_SCOPE
        return candidate
    if interval is None:
        reasons.append(REASON_INTERVAL)
        eq["admission_reason"] = REASON_INTERVAL
        return candidate

    reported_conf = normalize_confidence(interval.confidence)
    declared_conf = normalize_confidence(scope["confidence"])
    conf_equal = reported_conf == declared_conf
    convertible = dimension_of(interval.unit) == dimension_of(scope["unit"])

    if not convertible:
        reasons.append("dimension_mismatch")
        reasons.append(REASON_UNIT)
        eq["admission_reason"] = REASON_UNIT
        return candidate

    basis = build_basis(
        key=row.key,
        low=interval.low, high=interval.high, confidence=interval.confidence, unit=interval.unit,
        lower=scope["lower"], upper=scope["upper"], bounds_unit=scope["unit"],
        declared_confidence=scope["confidence"],
        formal_eligible=conf_equal,
        exclusion_reason=None if conf_equal else REASON_CONFIDENCE,
    )
    eq["basis"] = basis
    eq["status"] = basis["status"]
    eq["status_label"] = basis["status_label"]
    eq["supports_equivalence"] = basis["supports_equivalence"]

    if not conf_equal:
        reasons.append(REASON_CONFIDENCE)
        eq["admission_reason"] = REASON_CONFIDENCE
        return candidate

    eq["formal"] = True
    candidate["relation"] = "support" if basis["status"] == CONTAINED else "refute"
    return candidate


def merged_envelope(scope, candidates):
    """Conservative deterministic merge of the formal intervals.

    This is the envelope ``[min(low), max(high)]`` of all same-confidence,
    convertible, scope-matching intervals expressed on the exact common
    scale -- not a statistical meta-analysis (no weights/variances are
    available).  The envelope being contained is the strict group-level
    containment test; per-interval states remain the authoritative detail.
    """
    spans = []
    members = []
    for candidate in candidates:
        eq = candidate.get("equivalence") or {}
        if not eq.get("formal"):
            continue
        interval = eq.get("interval") or {}
        low = scaled(interval["low"], interval["unit"])
        high = scaled(interval["high"], interval["unit"])
        spans.append((low, high))
        members.append(candidate["key"])
    if not spans:
        return None
    env_low = min(item[0] for item in spans)
    env_high = max(item[1] for item in spans)
    bound_low = scaled(scope["lower"], scope["unit"])
    bound_high = scaled(scope["upper"], scope["unit"])
    status = classify_interval(env_low, env_high, bound_low, bound_high)
    touches, crosses = contact_flags(env_low, env_high, bound_low, bound_high)
    return {
        "schema": SUMMARY_SCHEMA,
        "merge": "envelope_of_same_confidence_convertible_intervals",
        "member_keys": members,
        "scale": "exact_common_scale",
        "interval_scaled": {"low": decimal_text(env_low), "high": decimal_text(env_high)},
        "bounds_scaled": {"lower": decimal_text(bound_low), "upper": decimal_text(bound_high)},
        "touch_points": touches,
        "cross_points": crosses,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "supports_equivalence": status == CONTAINED,
    }


def summarize_run(scope, candidates):
    buckets = {status: [] for status in STATUSES}
    formal_keys = []
    background = []
    for candidate in candidates:
        eq = candidate.get("equivalence") or {}
        if eq.get("formal"):
            formal_keys.append(candidate["key"])
            buckets[eq["status"]].append(candidate["key"])
        else:
            background.append({
                "key": candidate["key"],
                "reason": eq.get("admission_reason"),
                "reasons": list(candidate.get("reasons", [])),
                "status": eq.get("status"),
                "status_label": eq.get("status_label"),
                "interval": eq.get("interval"),
            })
    counts = {"formal": len(formal_keys), "background": len(background)}
    counts.update({status: len(buckets[status]) for status in STATUSES})
    return {
        "schema": SUMMARY_SCHEMA,
        "confidence": normalize_confidence(scope["confidence"]),
        "bounds": {"lower": scope["lower"], "upper": scope["upper"], "unit": scope["unit"]},
        "rule": "same confidence level + convertible unit + exact scope dimensions required for formal admission",
        "formal_keys": formal_keys,
        "buckets": buckets,
        "counts": counts,
        "background": background,
        "merged_envelope": merged_envelope(scope, candidates),
    }


def equivalence_result(scope, observations, rejected):
    """Drop-in parallel of :func:`claimtether.assessment.result` for equivalence."""
    candidates = [evaluate_equivalence(scope, row) for row in observations]
    relations = {candidate["relation"] for candidate in candidates}
    if {"support", "refute"} <= relations:
        recommendation = "conflicting"
    elif "support" in relations:
        recommendation = "supported"
    elif "refute" in relations:
        recommendation = "refuted"
    else:
        recommendation = "unsupported"
    return {
        "recommendation": recommendation,
        "candidates": candidates,
        "rejected": rejected,
        "abstention": "no_eligible_evidence" if recommendation == "unsupported" else None,
        "equivalence": summarize_run(scope, candidates),
    }
