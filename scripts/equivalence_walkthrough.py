"""Reproduce the equivalence-review workflow end to end.

Runs the full requirement scenario against fixtures/equivalence.json in a
temporary SQLite database:

  1. configure a 95% equivalence scope with bounds [-2, 2] degC;
  2. check the corpus and print the four-state buckets + background gate;
  3. save a conflicting review and export the snapshot;
  4. replace the bounds with [-1, 1] (same intervals) and re-review;
  5. print the lineage distinction and verify both exports recompute.

Usage:  python3 scripts/equivalence_walkthrough.py [out_dir]
"""

import json
import sys
import tempfile
from pathlib import Path

from claimtether.corpus import Corpus
from claimtether.discovery import LocalAdapter
from claimtether.publication import check_export_payload, export_review
from claimtether.review import Workspace

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ("两种测量方案的遮阴温差需要做等效性核验，95% 置信区间必须整体落在预先声明的等效界值内。")
SCOPE = {
    "population": "adult", "intervention": "canopy", "comparator": "dual-protocol",
    "outcome": "equivalence-difference", "method": "paired-field", "unit": "c",
    "mode": "equivalence", "confidence": "95", "lower": "-2", "upper": "2",
}
INSIDE_KEY = "eqmatrix/journal/inside"
OUTSIDE_KEY = "eqmatrix/journal/outside-high"


def print_basis(candidate):
    basis = candidate["equivalence"]["basis"]
    oi, bd, conv = basis["original_interval"], basis["declared_bounds"], basis["conversion"]
    print(f"  证据 {candidate['key']}")
    print(f"    原区间: [{oi['low']}, {oi['high']}] {oi['unit']} @ {oi['confidence']}%")
    print(f"    声明界值: [{bd['lower']}, {bd['upper']}] {bd['unit']}")
    print(f"    公共尺度换算: 区间 [{conv['interval_scaled']['low']}, "
          f"{conv['interval_scaled']['high']}] / 界值 [{conv['bounds_scaled']['lower']}, "
          f"{conv['bounds_scaled']['upper']}]")
    if "bounds_in_interval_unit" in conv:
        b = conv["bounds_in_interval_unit"]
        print(f"    界值换算至区间单位 {b['unit']}: [{b['lower']}, {b['upper']}]")
    print(f"    判定状态: {basis['status']} ({basis['status_label']})")


def main():
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="ct-eq-walk-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    corpus = Corpus.load(ROOT / "fixtures" / "equivalence.json")
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "walk.sqlite3"
        ws = Workspace(db, corpus, LocalAdapter())
        doc = ws.create(SOURCE)
        doc = ws.configure(doc["id"], "c1", doc["revision"], SCOPE)
        checked = ws.check(doc["id"], "c1", doc["revision"], {})
        run = checked["claims"][0]["run"]
        eq = run["equivalence"]
        print("== 第一次核验：界值 [-2, 2] °C，置信水平 95% ==")
        print("  机器建议:", run["recommendation"], "| 计数:", eq["counts"])
        for key in eq["formal_keys"]:
            candidate = next(c for c in run["candidates"] if c["key"] == key)
            print(f"    {key:42s} {candidate['equivalence']['status']}")
        print("  背景（不参与正式合并）:")
        for item in eq["background"]:
            print(f"    {item['key']:42s} reason={item['reason']}")
        inside = next(c for c in run["candidates"] if c["key"] == INSIDE_KEY)
        print_basis(inside)

        saved1 = ws.decide(doc["id"], "c1", checked["revision"], {
            "run_id": run["id"], "verdict": "conflicting",
            "reason": "走查：四类状态齐备，保存冲突裁决",
            "citations": [INSIDE_KEY, OUTSIDE_KEY],
        })
        payload1 = export_review(ws, saved1["review_id"])
        report1 = check_export_payload(payload1)
        (out_dir / "review-bounds-minus2-plus2.json").write_text(
            json.dumps(payload1, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  导出复算:", "OK" if report1["ok"] else "FAIL",
              f"（{report1['equivalence']['checked']} 份依据全部可复算）")

        print("\n== 人工改用另一组界值：[-1, 1] °C（证据未变）==")
        narrowed = {**SCOPE, "lower": "-1", "upper": "1"}
        changed = ws.configure(doc["id"], "c1", saved1["manuscript"]["revision"], narrowed)
        checked2 = ws.check(doc["id"], "c1", changed["revision"], {})
        run2 = checked2["claims"][0]["run"]
        print("  机器建议:", run2["recommendation"], "| 计数:", run2["equivalence"]["counts"])
        saved2 = ws.decide(doc["id"], "c1", checked2["revision"], {
            "run_id": run2["id"], "verdict": "refuted",
            "reason": "走查：同一区间在 ±1°C 新标准下改判",
            "citations": [INSIDE_KEY],
        })
        diff = saved2["review"]["lineage"]["diff"]
        print("  谱系变更类型:", diff["change_kind"])
        print("  判定说明:", diff["distinction"])
        for transition in diff["transitions"]:
            print(f"    {transition['key']:42s} {transition['old_status']:9s} -> "
                  f"{transition['new_status']:9s} same_interval={transition['same_interval']}")
        payload2 = export_review(ws, saved2["review_id"])
        report2 = check_export_payload(payload2)
        (out_dir / "review-bounds-minus1-plus1.json").write_text(
            json.dumps(payload2, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  导出复算:", "OK" if report2["ok"] else "FAIL",
              "| 谱系一致性:", payload2["lineage_verification"]["diff_consistent"])

    print(f"\n导出的审阅文件（可用 python -m claimtether.publication <file> 独立复算）:\n  {out_dir}")
    return 0 if report1["ok"] and report2["ok"] and diff["change_kind"] == "same_evidence_reclassified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
