"""Generate fixtures/equivalence.json -- synthetic equivalence-interval corpus.

The scenario matrix exercises every adjudication state required by the review
rule: contained / touching (including external point contact) / crossing /
outside, a different confidence level (background), convertible Fahrenheit
intervals at exact and non-exact boundaries, and non-convertible units
(percent / percentage points).  Span offsets are computed here so every quote
is anchored exactly in its passage.

Run from the repository root:  python3 scripts/build_equivalence_fixture.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PREFIX = "结果摘录。"
SUFFIX = " 各组测点由该版方法附录定义。"
TAGS = ["等效", "置信区间", "温差", "equivalence"]


def observation(obs_id, quote, low, high, confidence, unit, effect,
                 population="adult", outcome="equivalence-difference",
                 method="paired-field", comparator="dual-protocol", tags=None):
    passage = PREFIX + quote + SUFFIX
    return {
        "id": obs_id,
        "population": population,
        "quote": quote,
        "effect": effect,
        "passage": passage,
        "start": len(PREFIX),
        "end": len(PREFIX) + len(quote),
        "tags": list(tags or TAGS),
        "intervention": "canopy",
        "comparator": comparator,
        "outcome": outcome,
        "method": method,
        "unit": unit,
        "interval": {"low": low, "high": high, "confidence": confidence, "unit": unit},
    }


JOURNAL_ROWS = [
    observation("inside",
                "成人步道两种测量方案的温差等效区间为 [-1.5, 1.5]°C（95% 置信水平）。",
                "-1.5", "1.5", "95", "c", "0.0"),
    observation("touch-low",
                "成人步道两种测量方案的温差等效区间为 [-2.0, 1.5]°C（95% 置信水平）。",
                "-2.0", "1.5", "95", "c", "-0.25"),
    observation("touch-high",
                "成人步道两种测量方案的温差等效区间为 [-1.0, 2.0]°C（95% 置信水平）。",
                "-1.0", "2.0", "95", "c", "0.5"),
    observation("touch-outer-low",
                "成人步道两种测量方案的温差等效区间为 [-3.0, -2.0]°C（95% 置信水平）。",
                "-3.0", "-2.0", "95", "c", "-2.5"),
    observation("touch-outer-high",
                "成人步道两种测量方案的温差等效区间为 [2.0, 3.0]°C（95% 置信水平）。",
                "2.0", "3.0", "95", "c", "2.5"),
    observation("cross-low",
                "成人步道两种测量方案的温差等效区间为 [-2.5, 1.5]°C（95% 置信水平）。",
                "-2.5", "1.5", "95", "c", "-0.5"),
    observation("cross-high",
                "成人步道两种测量方案的温差等效区间为 [-1.0, 2.6]°C（95% 置信水平）。",
                "-1.0", "2.6", "95", "c", "0.8"),
    observation("span-both",
                "成人步道两种测量方案的温差等效区间为 [-3.0, 3.0]°C（95% 置信水平）。",
                "-3.0", "3.0", "95", "c", "0.0"),
    observation("outside-low",
                "成人步道两种测量方案的温差等效区间为 [-4.0, -3.0]°C（95% 置信水平）。",
                "-4.0", "-3.0", "95", "c", "-3.5"),
    observation("outside-high",
                "成人步道两种测量方案的温差等效区间为 [2.5, 3.5]°C（95% 置信水平）。",
                "2.5", "3.5", "95", "c", "3.0"),
    observation("cl90-contained",
                "成人步道两种测量方案的温差等效区间为 [-1.8, 1.8]°C（90% 置信水平）。",
                "-1.8", "1.8", "90", "c", "0.0",
                tags=["等效", "置信区间", "温差", "equivalence", "90"]),
    observation("f-edge",
                "成人步道两种测量方案的温差等效区间为 [-3.6, 3.6]°F（95% 置信水平）。",
                "-3.6", "3.6", "95", "f", "0.0"),
    observation("f-inside",
                "成人步道两种测量方案的温差等效区间为 [-2.7, 2.7]°F（95% 置信水平）。",
                "-2.7", "2.7", "95", "f", "0.0"),
    observation("percent-background",
                "成人步道相对变化的等效区间为 [5, 9]%（95% 置信水平）。",
                "5", "9", "95", "percent", "7",
                tags=["等效", "相对变化", "置信区间"]),
    observation("pp-background",
                "成人步道湿润率差值的等效区间为 [1, 3] 个百分点（95% 置信水平）。",
                "1", "3", "95", "pp", "2",
                tags=["等效", "百分点", "湿润率", "置信区间"]),
    observation("school-inside",
                "学校步道两种测量方案的温差等效区间为 [-0.8, 0.8]°C（95% 置信水平）。",
                "-0.8", "0.8", "95", "c", "0.0", population="school"),
]

PREPRINT_ROWS = [
    observation("inside",
                "预印本中成人步道两种测量方案的温差等效区间为 [-0.6, 0.6]°C（95% 置信水平）。",
                "-0.6", "0.6", "95", "c", "0.0"),
]

fixture = {
    "synthetic": True,
    "note": "虚构的等效区间审阅合成材料；区间与数值仅用于规则核验，不代表真实研究。",
    "studies": [
        {
            "id": "eqmatrix",
            "editions": [
                {
                    "id": "preprint",
                    "issued": "2025-01-20",
                    "title": "遮阴效应等效性配对检验（预印本）",
                    "observations": PREPRINT_ROWS,
                },
                {
                    "id": "journal",
                    "issued": "2025-06-15",
                    "title": "遮阴效应等效性配对检验（刊行版）",
                    "observations": JOURNAL_ROWS,
                },
            ],
        }
    ],
}

out = ROOT / "fixtures" / "equivalence.json"
out.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"wrote {out} with {len(JOURNAL_ROWS) + len(PREPRINT_ROWS)} observations")
