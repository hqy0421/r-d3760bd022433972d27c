"""Verify a downloaded ClaimTether review export from the command line.

Usage:

    python -m claimtether.publication /path/to/review.json

Recomputes every equivalence basis from the original interval strings and
checks quotation anchors and hashes.  Exits 0 when the artifact reproduces
its judgments, 1 otherwise.
"""

import json
import sys
from pathlib import Path

from claimtether.publication import check_export_payload


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: python -m claimtether.publication <export.json>", file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        report = check_export_payload(payload)
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    lineage = payload.get("lineage") or {}
    diff = lineage.get("diff") or {}
    if diff:
        print("\nlineage:", diff.get("change_kind"), "-", diff.get("distinction"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
