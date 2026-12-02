"""Tests for equivalence interval containment review.

Covers the four-state classifier, exact unit conversion and basis
recomputation, the same-confidence / convertible-unit gates, end-to-end
workspace review + export verification, and the re-bounds lineage distinction
between evidence changes and same-interval reclassification.
"""

import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen

from claimtether.corpus import Corpus
from claimtether.discovery import LocalAdapter
from claimtether.equivalence import (
    CONTAINED,
    CROSSING,
    OUTSIDE,
    TOUCHING,
    build_basis,
    classify_interval,
    equivalence_result,
    normalize_confidence,
    recompute_basis,
)
from claimtether.manuscript import scope_from
from claimtether.publication import check_export_payload, export_review
from claimtether.review import Workspace
from claimtether.web import handler_for

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "equivalence.json"

EQ_SCOPE = {
    "population": "adult", "intervention": "canopy", "comparator": "dual-protocol",
    "outcome": "equivalence-difference", "method": "paired-field", "unit": "c",
    "mode": "equivalence", "confidence": "95", "lower": "-2", "upper": "2",
}
THRESHOLD_SCOPE = {
    "population": "adult", "intervention": "canopy", "comparator": "open",
    "outcome": "surface-cooling", "method": "paired-field", "unit": "c", "threshold": "2",
}
SOURCE = "两种测量方案的遮阴温差需要做等效性核验，95% 置信区间必须落在预先声明的等效界值内。"


def make_row(obs_id, quote, low, high, confidence, unit, effect="0.0",
             population="adult", outcome="equivalence-difference"):
    prefix, suffix = "结果摘录。", " 各组测点由该版方法附录定义。"
    passage = prefix + quote + suffix
    return {
        "id": obs_id, "population": population, "quote": quote, "effect": effect,
        "passage": passage, "start": len(prefix), "end": len(prefix) + len(quote),
        "tags": ["等效", "置信区间", "温差"], "intervention": "canopy",
        "comparator": "dual-protocol", "outcome": outcome, "method": "paired-field",
        "unit": unit,
        "interval": {"low": low, "high": high, "confidence": confidence, "unit": unit},
    }


class ClassifierTable(unittest.TestCase):
    CASES = [
        ("-1.5", "1.5", "-2", "2", CONTAINED),
        ("0", "0", "-2", "2", CONTAINED),
        ("-2", "1.5", "-2", "2", TOUCHING),       # endpoint on lower bound
        ("-1", "2", "-2", "2", TOUCHING),          # endpoint on upper bound
        ("-2", "2", "-2", "2", TOUCHING),          # exactly the declared range
        ("-3", "-2", "-2", "2", TOUCHING),         # external point contact low
        ("2", "3", "-2", "2", TOUCHING),           # external point contact high
        ("-2", "-2", "-2", "2", TOUCHING),         # degenerate point on bound
        ("-2.5", "1.5", "-2", "2", CROSSING),
        ("-1", "2.6", "-2", "2", CROSSING),
        ("-3", "3", "-2", "2", CROSSING),          # spans the whole range
        ("-4", "-3", "-2", "2", OUTSIDE),
        ("2.5", "3.5", "-2", "2", OUTSIDE),
    ]

    def test_all_geometries(self):
        for low, high, lower, upper, expected in self.CASES:
            with self.subTest(interval=(low, high), bounds=(lower, upper)):
                self.assertEqual(expected, classify_interval(low, high, lower, upper))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            classify_interval("2", "1", "-2", "2")
        with self.assertRaises(ValueError):
            classify_interval("-1", "1", "2", "-2")

    def test_confidence_normalization(self):
        self.assertEqual("95", normalize_confidence("95"))
        self.assertEqual("95", normalize_confidence("95.0%"))
        self.assertEqual("90.5", normalize_confidence("90.50"))
        for bad in ("0", "101", "", "abc"):
            with self.assertRaises(ValueError):
                normalize_confidence(bad)
        # A fraction-style value stays on its own literal scale and never
        # silently equals a percent-style declared confidence.
        self.assertEqual("0.95", normalize_confidence("0.95"))
        self.assertNotEqual(normalize_confidence("0.95"), normalize_confidence("95"))


class BasisRecomputation(unittest.TestCase):
    def test_fahrenheit_boundary_and_conversion(self):
        edge = build_basis(key="k", low="-3.6", high="3.6", confidence="95", unit="f",
                           lower="-2", upper="2", bounds_unit="c", declared_confidence="95")
        self.assertEqual(TOUCHING, edge["status"])
        self.assertEqual("-18.0", edge["conversion"]["interval_scaled"]["low"])
        self.assertEqual("18.0", edge["conversion"]["interval_scaled"]["high"])
        self.assertEqual("-18", edge["conversion"]["bounds_scaled"]["lower"])
        self.assertEqual("18", edge["conversion"]["bounds_scaled"]["upper"])
        self.assertEqual("-3.6", edge["conversion"]["bounds_in_interval_unit"]["lower"])
        self.assertEqual("3.6", edge["conversion"]["bounds_in_interval_unit"]["upper"])
        self.assertEqual("-2", edge["conversion"]["interval_in_scope_unit"]["low"])
        report = recompute_basis(edge)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(TOUCHING, report["status"])

        inside = build_basis(key="k2", low="-2.7", high="2.7", confidence="95", unit="f",
                             lower="-2", upper="2", bounds_unit="c", declared_confidence="95")
        self.assertEqual(CONTAINED, inside["status"])  # +/-2.7F == +/-1.5C
        self.assertTrue(recompute_basis(inside)["ok"])

    def test_background_confidence_basis_still_recomputes_geometrically(self):
        basis = build_basis(key="k", low="-1.8", high="1.8", confidence="90", unit="c",
                            lower="-2", upper="2", bounds_unit="c", declared_confidence="95",
                            formal_eligible=False, exclusion_reason="confidence_mismatch")
        self.assertEqual(CONTAINED, basis["status"])
        self.assertFalse(basis["formal_eligible"])
        report = recompute_basis(basis)
        self.assertTrue(report["ok"], report["errors"])

    def test_tampered_status_or_values_fail_recompute(self):
        basis = build_basis(key="k", low="-1.5", high="1.5", confidence="95", unit="c",
                            lower="-2", upper="2", bounds_unit="c", declared_confidence="95")
        tampered_status = dict(basis)
        tampered_status["status"] = OUTSIDE
        report = recompute_basis(tampered_status)
        self.assertFalse(report["matches"])
        self.assertFalse(report["ok"])

        tampered_value = dict(basis)
        tampered_value["original_interval"] = {**basis["original_interval"], "low": "-1.9"}
        report = recompute_basis(tampered_value)
        self.assertFalse(report["ok"])


class ScopeParsing(unittest.TestCase):
    def test_equivalence_scope(self):
        scope = scope_from(EQ_SCOPE)
        self.assertEqual("equivalence", scope["mode"])
        self.assertEqual("95", scope["confidence"])
        self.assertEqual("-2", scope["lower"])
        self.assertEqual("2", scope["upper"])

    def test_equivalence_requires_valid_bounds_and_confidence(self):
        with self.assertRaises(ValueError):
            scope_from({**EQ_SCOPE, "lower": "2", "upper": "-2"})
        with self.assertRaises(ValueError):
            scope_from({**EQ_SCOPE, "confidence": "120"})
        with self.assertRaises(ValueError):
            scope_from({**EQ_SCOPE, "mode": "magic"})
        with self.assertRaises(ValueError):
            scope_from({**EQ_SCOPE, "unit": "kelvin"})

    def test_threshold_scope_unchanged(self):
        scope = scope_from(THRESHOLD_SCOPE)
        self.assertEqual("threshold", scope["mode"])
        self.assertEqual("2", scope["threshold"])
        self.assertNotIn("lower", scope)

    def test_alias_and_auto_detect(self):
        base = {k: EQ_SCOPE[k] for k in
                ("population", "intervention", "comparator", "outcome", "method", "unit")}
        # No mode but bounds present -> equivalence detected.
        scope = scope_from({**base, "confidence_level": "95", "eq_lower": "-1", "eq_upper": "1"})
        self.assertEqual("equivalence", scope["mode"])
        self.assertEqual("95", scope["confidence"])
        self.assertEqual("-1", scope["lower"])
        self.assertEqual("1", scope["upper"])
        # Symmetric margin and integer numeric inputs.
        scope = scope_from({**base, "mode": "eq", "level": 90, "margin": 2})
        self.assertEqual("equivalence", scope["mode"])
        self.assertEqual("90", scope["confidence"])
        self.assertEqual("-2", scope["lower"])
        self.assertEqual("2", scope["upper"])
        # Explicit threshold mode still requires threshold even if stray keys exist.
        with self.assertRaises(ValueError):
            scope_from({**base, "mode": "threshold", "lower": "-1", "upper": "1"})


class ProvidedFixtureMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = Corpus.load(FIXTURE)
        journal_rows = [row for key, row in cls.corpus.observations.items()
                        if key.startswith("eqmatrix/journal/")]
        cls.run_result = equivalence_result(scope_from(EQ_SCOPE), journal_rows, [])
        cls.by_key = {c["key"]: c for c in cls.run_result["candidates"]}

    def test_bucket_counts_match_scenario_design(self):
        summary = self.run_result["equivalence"]
        self.assertEqual(2, summary["counts"][CONTAINED])     # inside + f-inside
        self.assertEqual(5, summary["counts"][TOUCHING])
        self.assertEqual(3, summary["counts"][CROSSING])
        self.assertEqual(2, summary["counts"][OUTSIDE])
        self.assertEqual(12, summary["counts"]["formal"])
        self.assertEqual(4, summary["counts"]["background"])
        self.assertEqual("conflicting", self.run_result["recommendation"])

    def test_specific_states(self):
        expected = {
            "eqmatrix/journal/inside": CONTAINED,
            "eqmatrix/journal/f-inside": CONTAINED,
            "eqmatrix/journal/f-edge": TOUCHING,
            "eqmatrix/journal/touch-low": TOUCHING,
            "eqmatrix/journal/touch-high": TOUCHING,
            "eqmatrix/journal/touch-outer-low": TOUCHING,
            "eqmatrix/journal/touch-outer-high": TOUCHING,
            "eqmatrix/journal/cross-low": CROSSING,
            "eqmatrix/journal/cross-high": CROSSING,
            "eqmatrix/journal/span-both": CROSSING,
            "eqmatrix/journal/outside-low": OUTSIDE,
            "eqmatrix/journal/outside-high": OUTSIDE,
        }
        for key, status in expected.items():
            self.assertEqual(status, self.by_key[key]["equivalence"]["status"], key)

    def test_background_gates(self):
        cl90 = self.by_key["eqmatrix/journal/cl90-contained"]
        self.assertFalse(cl90["equivalence"]["formal"])
        self.assertEqual("confidence_mismatch", cl90["equivalence"]["admission_reason"])
        self.assertIn("confidence_mismatch", cl90["reasons"])
        self.assertEqual(CONTAINED, cl90["equivalence"]["status"])  # geometric, informational

        percent = self.by_key["eqmatrix/journal/percent-background"]
        self.assertFalse(percent["equivalence"]["formal"])
        self.assertEqual("unit_inconvertible", percent["equivalence"]["admission_reason"])
        self.assertIsNone(percent["equivalence"]["basis"])

        pp = self.by_key["eqmatrix/journal/pp-background"]
        self.assertEqual("unit_inconvertible", pp["equivalence"]["admission_reason"])

        school = self.by_key["eqmatrix/journal/school-inside"]
        self.assertEqual("scope_mismatch", school["equivalence"]["admission_reason"])
        self.assertIn("population_mismatch", school["reasons"])

    def test_all_bases_recompute(self):
        report = {c["key"]: recompute_basis(c["equivalence"]["basis"])
                  for c in self.run_result["candidates"] if c["equivalence"]["basis"]}
        self.assertTrue(all(r["ok"] for r in report.values()),
                        [r["errors"] for r in report.values() if not r["ok"]])


class WorkspaceEquivalenceFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "review.sqlite3"
        self.corpus = Corpus.load(FIXTURE)
        self.workspace = Workspace(self.db, self.corpus, LocalAdapter())
        self.doc = self.workspace.create(SOURCE)
        self.doc = self.workspace.configure(self.doc["id"], "c1", self.doc["revision"], EQ_SCOPE)
        self.checked = self.workspace.check(self.doc["id"], "c1", self.doc["revision"], {})
        self.run_data = self.checked["claims"][0]["run"]

    def _first_conflicting_review(self):
        eq = self.run_data["equivalence"]
        self.assertEqual("conflicting", self.run_data["recommendation"])
        self.assertEqual(12, eq["counts"]["formal"])
        for candidate in self.run_data["candidates"]:
            if candidate["equivalence"]["basis"]:
                report = recompute_basis(candidate["equivalence"]["basis"])
                self.assertTrue(report["ok"], (candidate["key"], report["errors"]))

        saved = self.workspace.decide(self.doc["id"], "c1", self.checked["revision"], {
            "run_id": self.run_data["id"], "verdict": "conflicting",
            "reason": "同置信区间中既有完整落入界值者，也有触碰/跨界/完全在外者",
            "citations": ["eqmatrix/journal/inside", "eqmatrix/journal/outside-high"],
        })
        self.assertNotIn("lineage", saved["review"])  # first review for the claim
        payload = export_review(self.workspace, saved["review_id"])
        self.assertTrue(payload["equivalence_verification"]["ok"])
        self.assertEqual(13, payload["equivalence_verification"]["checked"])
        # Original interval and converted bounds are present in the download.
        inside = next(c for c in payload["run"]["candidates"]
                      if c["key"] == "eqmatrix/journal/inside")
        basis = inside["equivalence"]["basis"]
        self.assertEqual("-1.5", basis["original_interval"]["low"])
        self.assertEqual("2", basis["declared_bounds"]["upper"])
        self.assertIn("interval_scaled", basis["conversion"])
        report = check_export_payload(payload)
        self.assertTrue(report["ok"])
        # Reopening the workspace reproduces the identical export.
        reopened = Workspace(self.db, self.corpus, LocalAdapter())
        self.assertEqual(payload, export_review(reopened, saved["review_id"]))
        return saved, payload

    def test_check_run_shape_and_export_verification(self):
        saved, payload = self._first_conflicting_review()
        self.assertEqual("conflicting", saved["review"]["verdict"])
        self.assertEqual("claimtether.review.v1", payload["format"])
        self.assertTrue(payload["equivalence_verification"]["ok"])

    def test_rebounds_same_evidence_reclassified_and_lineage_in_export(self):
        saved1, _payload1 = self._first_conflicting_review()
        # Human replaces the pre-declared bounds with a narrower set.
        narrowed = {**EQ_SCOPE, "lower": "-1", "upper": "1"}
        changed = self.workspace.configure(
            self.doc["id"], "c1", saved1["manuscript"]["revision"], narrowed)
        checked2 = self.workspace.check(self.doc["id"], "c1", changed["revision"], {})
        run2 = checked2["claims"][0]["run"]
        self.assertEqual("refuted", run2["recommendation"])
        states = {c["key"]: c["equivalence"]["status"] for c in run2["candidates"]}
        self.assertEqual(CROSSING, states["eqmatrix/journal/inside"])   # was contained
        self.assertEqual(OUTSIDE, states["eqmatrix/journal/touch-outer-low"])  # was touching
        self.assertEqual(CROSSING, states["eqmatrix/journal/touch-high"])

        saved2 = self.workspace.decide(self.doc["id"], "c1", checked2["revision"], {
            "run_id": run2["id"], "verdict": "refuted",
            "reason": "同一批区间在 ±1°C 新标准下不再完整落入",
            "citations": ["eqmatrix/journal/inside"],
        })
        diff = saved2["review"]["lineage"]["diff"]
        self.assertEqual("same_evidence_reclassified", diff["change_kind"])
        self.assertFalse(diff["evidence_changed"])
        self.assertTrue(diff["standard_changed"])
        transition = next(t for t in diff["transitions"]
                          if t["key"] == "eqmatrix/journal/inside")
        self.assertTrue(transition["same_interval"])
        self.assertEqual(CONTAINED, transition["old_status"])
        self.assertEqual(CROSSING, transition["new_status"])

        payload = export_review(self.workspace, saved2["review_id"])
        self.assertEqual("same_evidence_reclassified",
                         payload["lineage"]["diff"]["change_kind"])
        self.assertTrue(payload["lineage_verification"]["diff_consistent"])
        self.assertTrue(payload["equivalence_verification"]["ok"])
        standalone = self.workspace.compare_reviews(saved1["review_id"], saved2["review_id"])
        self.assertEqual("same_evidence_reclassified", standalone["change_kind"])
        check_export_payload(payload)


class EvidenceChangeDistinction(unittest.TestCase):
    def test_edition_change_is_evidence_changed(self):
        studies = [{"id": "eqx", "editions": [
            {"id": "preprint", "issued": "2025-01-20", "title": "预印本",
             "observations": [make_row("main", "预印本区间为 [-0.6, 0.6]°C（95%）。",
                                       "-0.6", "0.6", "95", "c")]},
            {"id": "journal", "issued": "2025-06-20", "title": "刊行版",
             "observations": [make_row("main", "刊行版区间为 [-1.5, 1.5]°C（95%）。",
                                       "-1.5", "1.5", "95", "c")]},
        ]}]
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workspace = Workspace(Path(tmp.name) / "r.sqlite3", Corpus(studies), LocalAdapter())
        doc = workspace.create(SOURCE)
        doc = workspace.configure(doc["id"], "c1", doc["revision"], EQ_SCOPE)
        checked1 = workspace.check(doc["id"], "c1", doc["revision"], {})
        run1 = checked1["claims"][0]["run"]
        self.assertEqual("supported", run1["recommendation"])
        saved1 = workspace.decide(doc["id"], "c1", checked1["revision"], {
            "run_id": run1["id"], "verdict": "supported", "reason": "刊行版区间落入",
            "citations": ["eqx/journal/main"]})

        checked2 = workspace.check(doc["id"], "c1", saved1["manuscript"]["revision"],
                                   {"eqx": "preprint"})
        run2 = checked2["claims"][0]["run"]
        self.assertEqual("supported", run2["recommendation"])
        saved2 = workspace.decide(doc["id"], "c1", checked2["revision"], {
            "run_id": run2["id"], "verdict": "supported", "reason": "改用预印本",
            "citations": ["eqx/preprint/main"]})
        diff = saved2["review"]["lineage"]["diff"]
        self.assertEqual("evidence_changed", diff["change_kind"])
        self.assertTrue(diff["evidence_changed"])
        self.assertFalse(diff["standard_changed"])
        self.assertEqual(["eqx/preprint/main"], diff["added_keys"])
        self.assertEqual(["eqx/journal/main"], diff["removed_keys"])
        payload = export_review(workspace, saved2["review_id"])
        self.assertTrue(payload["lineage_verification"]["diff_consistent"])
        check_export_payload(payload)


class HttpDiffAndExport(unittest.TestCase):
    def test_diff_route_and_download_verification(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workspace = Workspace(Path(tmp.name) / "r.sqlite3", Corpus.load(FIXTURE), LocalAdapter())
        doc = workspace.create(SOURCE)
        doc = workspace.configure(doc["id"], "c1", doc["revision"], EQ_SCOPE)
        checked1 = workspace.check(doc["id"], "c1", doc["revision"], {})
        r1 = checked1["claims"][0]["run"]
        s1 = workspace.decide(doc["id"], "c1", checked1["revision"], {
            "run_id": r1["id"], "verdict": "conflicting", "reason": "首次审阅",
            "citations": ["eqmatrix/journal/inside", "eqmatrix/journal/outside-high"]})
        changed = workspace.configure(doc["id"], "c1", s1["manuscript"]["revision"],
                                    {**EQ_SCOPE, "lower": "-1", "upper": "1"})
        checked2 = workspace.check(doc["id"], "c1", changed["revision"], {})
        r2 = checked2["claims"][0]["run"]
        s2 = workspace.decide(doc["id"], "c1", checked2["revision"], {
            "run_id": r2["id"], "verdict": "refuted", "reason": "改窄界值",
            "citations": ["eqmatrix/journal/inside"]})

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(workspace))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = f"http://127.0.0.1:{server.server_port}"

        with urlopen(f"{root}/api/reviews/{s1['review_id']}/diff/{s2['review_id']}", timeout=5) as resp:
            diff = json.load(resp)
        self.assertEqual("same_evidence_reclassified", diff["change_kind"])

        with urlopen(f"{root}/api/reviews/{s2['review_id']}/export", timeout=5) as resp:
            self.assertIn("attachment", resp.headers["Content-Disposition"])
            payload = json.load(resp)
        check_export_payload(payload)
        self.assertEqual("same_evidence_reclassified", payload["lineage"]["diff"]["change_kind"])


if __name__ == "__main__":
    unittest.main()
