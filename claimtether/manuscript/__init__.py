"""Ground generated claims in the original manuscript."""

from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import re


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    text: str

    def verified(self, source):
        return 0 <= self.start < self.end <= len(source) and source[self.start:self.end] == self.text


def sentence_spans(source):
    for match in re.finditer(r"[^。！？；!?;\n]+", source):
        chunk = match.group()
        start = match.start() + len(chunk) - len(chunk.lstrip())
        end = match.start() + len(chunk.rstrip())
        if start < end:
            yield Span(start, end, source[start:end])


def grounded_claims(source, spans):
    accepted = []
    end = 0
    for span in sorted(spans, key=lambda span: (span.start, span.end)):
        if span.start >= end and span.verified(source):
            accepted.append({"key": f"c{len(accepted) + 1}", **asdict(span), "scope": None})
            end = span.end
    return accepted


DIMENSIONS = {"c": "temperature_delta", "f": "temperature_delta", "pp": "percentage_point",
              "ratio": "relative_change", "percent": "relative_change"}
FIELDS = ("population", "intervention", "comparator", "outcome", "method", "unit", "threshold")
DIMENSION_FIELDS = FIELDS[:6]
MODES = ("threshold", "equivalence")


def bounded_decimal(value, field):
    """Validate a decimal-string scope number with the baseline bounds."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"missing {field}")
    if isinstance(value, (int, Decimal)):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"missing {field}")
    else:
        raise ValueError(f"invalid {field}")
    try:
        number = Decimal(text)
        if not number.is_finite() or number.adjusted() > 12 or abs(number.as_tuple().exponent) > 12:
            raise ValueError(f"{field} must be a bounded finite number")
    except InvalidOperation as exc:
        raise ValueError(f"invalid {field}") from exc
    return text


def normalize_confidence(value):
    """Canonical percent confidence token, e.g. ``"95.0%"`` -> ``"95"``."""
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int) and not isinstance(value, bool):
        number = Decimal(value)
    else:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("missing confidence")
        text = value.strip()
        if text.endswith("%"):
            text = text[:-1].strip()
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError("invalid confidence") from exc
    if not number.is_finite() or number <= 0 or number > 100:
        raise ValueError("confidence must be a percent in (0, 100]")
    return format(number.normalize(), "f")


MODE_ALIASES = {
    "threshold": "threshold", "one-sided": "threshold", "onesided": "threshold",
    "equivalence": "equivalence", "equivalent": "equivalence", "eq": "equivalence",
    "interval": "equivalence",
}
CONFIDENCE_KEYS = ("confidence", "confidence_level", "level", "ci_confidence", "ci_level")
LOWER_KEYS = ("lower", "eq_lower", "bound_lower", "low")
UPPER_KEYS = ("upper", "eq_upper", "bound_upper", "high")
MARGIN_KEYS = ("margin", "delta", "equivalence_margin")


def _first_present(data, keys):
    for key in keys:
        value = data.get(key)
        if value is not None and (not isinstance(value, str) or value.strip()):
            return value
    return None


def scope_from(data):
    scope = {}
    for field in DIMENSION_FIELDS:
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"missing {field}")
        scope[field] = value.strip()
    if scope["unit"] not in DIMENSIONS:
        raise ValueError("unknown effect unit")

    raw_mode = data.get("mode")
    has_equivalence_fields = any(
        _first_present(data, keys) is not None
        for keys in (CONFIDENCE_KEYS, LOWER_KEYS, UPPER_KEYS, MARGIN_KEYS)
    )
    if raw_mode is None:
        mode = "equivalence" if has_equivalence_fields else "threshold"
    else:
        if not isinstance(raw_mode, str) or raw_mode not in MODE_ALIASES:
            raise ValueError("unknown review mode")
        mode = MODE_ALIASES[raw_mode]
    scope["mode"] = mode

    if mode == "threshold":
        scope["threshold"] = bounded_decimal(data.get("threshold"), "threshold")
        return scope

    confidence = _first_present(data, CONFIDENCE_KEYS)
    scope["confidence"] = normalize_confidence("95" if confidence is None else confidence)

    lower_raw = _first_present(data, LOWER_KEYS)
    upper_raw = _first_present(data, UPPER_KEYS)
    margin_raw = _first_present(data, MARGIN_KEYS)
    bounds_pair = data.get("bounds")
    if lower_raw is not None and upper_raw is not None:
        lower = bounded_decimal(lower_raw, "lower")
        upper = bounded_decimal(upper_raw, "upper")
    elif margin_raw is not None:
        margin = bounded_decimal(margin_raw, "margin")
        lower = decimal_negate(margin)
        upper = margin
    elif isinstance(bounds_pair, (list, tuple)) and len(bounds_pair) == 2:
        lower = bounded_decimal(bounds_pair[0], "lower")
        upper = bounded_decimal(bounds_pair[1], "upper")
    else:
        raise ValueError("equivalence scope requires lower and upper bounds or a symmetric margin")
    if Decimal(lower) >= Decimal(upper):
        raise ValueError("equivalence bounds must satisfy lower < upper")
    scope["lower"] = lower
    scope["upper"] = upper
    return scope


def decimal_negate(text):
    return format(-Decimal(text), "f")
