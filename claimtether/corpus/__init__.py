"""Published study editions and anchored observations."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path

from claimtether.manuscript import DIMENSIONS, Span, normalize_confidence


@dataclass(frozen=True)
class Interval:
    """A reported confidence interval exactly as published (raw strings kept)."""

    low: str
    high: str
    confidence: str
    unit: str

    def to_dict(self):
        return {"low": self.low, "high": self.high, "confidence": self.confidence, "unit": self.unit}


@dataclass(frozen=True)
class Observation:
    key: str
    study: str
    edition: str
    title: str
    issued: str
    passage: str
    span: Span
    tags: tuple
    population: str
    intervention: str
    comparator: str
    outcome: str
    method: str
    unit: str
    effect: str
    interval: "Interval | None" = None

    def citation(self):
        return {
            "key": self.key, "study": self.study, "edition": self.edition,
            "title": self.title, "issued": self.issued, "start": self.span.start,
            "end": self.span.end, "quote": self.span.text, "passage": self.passage,
            "passage_sha256": sha256(self.passage.encode("utf-8")).hexdigest(),
            "population": self.population, "intervention": self.intervention,
            "comparator": self.comparator, "outcome": self.outcome, "method": self.method,
            "unit": self.unit, "effect": self.effect,
            "interval": self.interval.to_dict() if self.interval is not None else None,
        }


class Corpus:
    def __init__(self, studies):
        self.studies = {}
        self.observations = {}
        for study in studies:
            study_id = study["id"]
            if study_id in self.studies:
                raise ValueError(f"duplicate study {study_id}")
            editions = self.studies[study_id] = {}
            for edition in study["editions"]:
                edition_id = edition["id"]
                if edition_id in editions:
                    raise ValueError(f"duplicate edition {study_id}/{edition_id}")
                editions[edition_id] = edition["issued"]
                for row in edition["observations"]:
                    self._add_observation(study_id, edition, row)

    def _add_observation(self, study, edition, row):
        key = f"{study}/{edition['id']}/{row['id']}"
        if key in self.observations:
            raise ValueError(f"duplicate observation {key}")
        span = Span(row["start"], row["end"], row["quote"])
        if not span.verified(row["passage"]):
            raise ValueError(f"invalid quotation {key}")
        interval = self._parse_interval(key, row)
        self.observations[key] = Observation(
            key, study, edition["id"], edition["title"], edition["issued"], row["passage"],
            span, tuple(row["tags"]), row["population"], row["intervention"], row["comparator"],
            row["outcome"], row["method"], row["unit"], row["effect"], interval,
        )

    @staticmethod
    def _parse_interval(key, row):
        raw = row.get("interval")
        if raw is None:
            # Tolerate flat CI fields in same-format synthetic corpora.
            if any(field in row for field in ("ci_low", "ci_high", "interval_low")):
                raw = {
                    "low": row.get("ci_low", row.get("interval_low")),
                    "high": row.get("ci_high", row.get("interval_high")),
                    "confidence": row.get("confidence", row.get("ci_confidence", "95")),
                    "unit": row.get("interval_unit", row["unit"]),
                }
            else:
                return None
        if not isinstance(raw, dict):
            raise ValueError(f"invalid interval {key}")

        def pick(keys, default=None):
            for field in keys:
                if field in raw and raw[field] is not None:
                    return raw[field]
            return default

        try:
            low = str(pick(("low", "ci_low", "lower", "lo"))).strip()
            high = str(pick(("high", "ci_high", "upper", "hi"))).strip()
            confidence = normalize_confidence(
                pick(("confidence", "confidence_level", "level", "ci_level", "ci_confidence"), "95"))
            unit = str(pick(("unit", "interval_unit"), row["unit"])).strip()
            Decimal(low)
            Decimal(high)
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError(f"invalid interval {key}") from exc
        if unit not in DIMENSIONS:
            raise ValueError(f"unknown interval unit {unit} in {key}")
        if Decimal(low) > Decimal(high):
            raise ValueError(f"interval low exceeds high in {key}")
        return Interval(low=low, high=high, confidence=confidence, unit=unit)

    @classmethod
    def load(cls, path):
        return cls(json.loads(Path(path).read_text(encoding="utf-8"))["studies"])

    def active_editions(self, pins):
        if any(study not in self.studies or edition not in self.studies[study]
               for study, edition in pins.items()):
            raise ValueError("unknown study edition")
        return {
            study: pins.get(study, max(editions, key=lambda edition: (editions[edition], edition)))
            for study, editions in self.studies.items()
        }

    def catalog(self):
        return {study: sorted(editions, key=lambda edition: (editions[edition], edition))
                for study, editions in self.studies.items()}
