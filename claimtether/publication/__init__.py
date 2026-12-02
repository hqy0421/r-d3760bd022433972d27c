"""Build independently checkable review exports."""

from hashlib import sha256

from claimtether.equivalence import recompute_basis
from claimtether.manuscript import Span


def verify_citation(citation):
    passage = citation["passage"]
    span = Span(citation["start"], citation["end"], citation["quote"])
    return span.verified(passage) and sha256(passage.encode("utf-8")).hexdigest() == citation["passage_sha256"]


def verify_equivalence_record(review):
    """Recompute every equivalence basis in a stored review's current run."""
    items = []
    checked = 0
    for candidate in review.get("run", {}).get("candidates", []):
        eq = candidate.get("equivalence") or {}
        basis = eq.get("basis")
        if basis is None:
            continue
        checked += 1
        report = recompute_basis(basis)
        items.append({
            "key": candidate["key"],
            "formal": bool(eq.get("formal")),
            "stored_status": basis.get("status"),
            "recomputed_status": report["status"],
            "matches": report["matches"],
            "ok": report["ok"],
            "errors": report["errors"],
        })
    return {
        "schema": "claimtether.equivalence-verification.v1",
        "checked": checked,
        "ok": all(item["ok"] and item["matches"] for item in items),
        "items": items,
    }


def check_export_payload(payload):
    """Verify a downloaded export file as a standalone artifact.

    Checks the claim anchor against the source, every citation span/hash and
    recomputes all equivalence bases.  Returns a report; raises ValueError if
    the payload is tampered or internally inconsistent.
    """
    claim = payload["claim"]
    span = Span(claim["start"], claim["end"], claim["text"])
    claim_anchor_ok = span.verified(payload["source"])
    citations = [item["citation"] for item in (*payload.get("selected", []),
                                              *payload.get("run", {}).get("candidates", []))]
    citations_ok = all(verify_citation(item) for item in citations)
    equivalence = verify_equivalence_record(payload)
    report = {
        "schema": "claimtether.export-check.v1",
        "claim_anchor_ok": claim_anchor_ok,
        "citations_checked": len(citations),
        "citations_ok": citations_ok,
        "equivalence": equivalence,
        "ok": claim_anchor_ok and citations_ok and equivalence["ok"],
    }
    if not report["ok"]:
        raise ValueError("export verification failed: " + json_dumps_safe(report))
    return report


def json_dumps_safe(value):
    import json

    return json.dumps(value, ensure_ascii=False)


def _scope_standard(scope):
    """The declared review standard that a review was adjudicated against."""
    if scope.get("mode") == "equivalence":
        return {
            "mode": "equivalence",
            "unit": scope["unit"],
            "confidence": scope["confidence"],
            "lower": scope["lower"],
            "upper": scope["upper"],
        }
    return {"mode": "threshold", "unit": scope["unit"], "threshold": scope.get("threshold")}


def _interval_signature(review):
    """Fingerprint of the original interval evidence in a review run."""
    signature = {}
    for candidate in review.get("run", {}).get("candidates", []):
        eq = candidate.get("equivalence") or {}
        interval = eq.get("interval")
        if not interval:
            continue
        citation = candidate.get("citation", {})
        signature[candidate["key"]] = {
            "low": interval["low"],
            "high": interval["high"],
            "unit": interval["unit"],
            "confidence": interval["confidence"],
            "study": citation.get("study"),
            "edition": citation.get("edition"),
            "passage_sha256": citation.get("passage_sha256"),
        }
    return signature


def _status_map(review):
    return {
        candidate["key"]: (candidate.get("equivalence") or {}).get("status")
        for candidate in review.get("run", {}).get("candidates", [])
    }


CHANGE_KIND_TEXT = {
    "unchanged": "两次审阅的证据与判定标准均未变化。",
    "evidence_changed": "证据本身发生变化：区间数值、置信水平、单位或引文集合不同；改判不能归因于界值调整。",
    "same_evidence_reclassified": "证据区间完全相同，仅等效界值/置信标准改变：同一区间在新标准下被改判。",
    "standard_changed_without_reclassification": "判定标准改变，但各区间状态未发生变化。",
    "evidence_and_standard_changed": "证据与判定标准同时变化；状态差异同时包含证据更新与标准调整。",
}


def diff_reviews(old_review, new_review):
    """Compare two immutable reviews of the same claim.

    Distinguishes evidence changes (different original intervals / citation
    set) from reclassification of the *same* interval under new bounds or
    confidence standard.
    """
    old_standard = _scope_standard(old_review["claim"]["scope"])
    new_standard = _scope_standard(new_review["claim"]["scope"])
    standard_changed = old_standard != new_standard

    old_signature = _interval_signature(old_review)
    new_signature = _interval_signature(new_review)
    evidence_changed = old_signature != new_signature

    old_status = _status_map(old_review)
    new_status = _status_map(new_review)
    transitions = []
    for key in sorted(set(old_signature) & set(new_signature)):
        old_state = old_status.get(key)
        new_state = new_status.get(key)
        if old_state != new_state:
            transitions.append({
                "key": key,
                "same_interval": old_signature[key] == new_signature[key],
                "old_status": old_state,
                "new_status": new_state,
                "old_interval": old_signature[key],
                "new_interval": new_signature[key],
            })
    added_keys = sorted(set(new_signature) - set(old_signature))
    removed_keys = sorted(set(old_signature) - set(new_signature))

    if evidence_changed and standard_changed:
        kind = "evidence_and_standard_changed"
    elif evidence_changed:
        kind = "evidence_changed"
    elif standard_changed and transitions:
        kind = "same_evidence_reclassified"
    elif standard_changed:
        kind = "standard_changed_without_reclassification"
    else:
        kind = "unchanged"

    return {
        "schema": "claimtether.review-diff.v1",
        "change_kind": kind,
        "distinction": CHANGE_KIND_TEXT[kind],
        "evidence_changed": evidence_changed,
        "standard_changed": standard_changed,
        "old_standard": old_standard,
        "new_standard": new_standard,
        "transitions": transitions,
        "added_keys": added_keys,
        "removed_keys": removed_keys,
    }


def verify_lineage(review, workspace):
    """Re-verify a review's embedded predecessor lineage and diff."""
    lineage = review.get("lineage")
    if not lineage:
        return None
    previous = workspace.get_review(lineage["previous_review_id"])
    current_report = verify_equivalence_record(review)
    previous_report = verify_equivalence_record(previous)

    current_status = {item["key"]: item["recomputed_status"] for item in current_report["items"]}
    previous_status = {item["key"]: item["recomputed_status"] for item in previous_report["items"]}
    diff = lineage.get("diff") or {}
    consistent = True
    mismatches = []
    for transition in diff.get("transitions", []):
        key = transition["key"]
        if previous_status.get(key) != transition["old_status"]:
            consistent = False
            mismatches.append(f"{key}: old status not reproducible")
        if current_status.get(key) != transition["new_status"]:
            consistent = False
            mismatches.append(f"{key}: new status not reproducible")
    return {
        "schema": "claimtether.lineage-verification.v1",
        "previous_review_id": previous["id"],
        "previous_verification": previous_report,
        "current_verification": current_report,
        "diff_consistent": consistent and previous_report["ok"] and current_report["ok"],
        "mismatches": mismatches,
    }


def export_review(workspace, review_id):
    review = workspace.get_review(review_id)
    claim = review["claim"]
    span = Span(claim["start"], claim["end"], claim["text"])
    if not span.verified(review["source"]):
        raise ValueError("claim no longer matches its manuscript")
    if not all(verify_citation(item["citation"]) for item in (*review["selected"], *review["run"]["candidates"])):
        raise ValueError("citation no longer matches its edition")

    equivalence_verification = verify_equivalence_record(review)
    if not equivalence_verification["ok"]:
        raise ValueError("equivalence basis failed recomputation: "
                         + json_dumps_safe(equivalence_verification))
    lineage_verification = verify_lineage(review, workspace)
    if lineage_verification is not None and not lineage_verification["diff_consistent"]:
        raise ValueError("review lineage diff failed recomputation: "
                         + json_dumps_safe(lineage_verification))

    payload = {"format": "claimtether.review.v1", **review}
    payload["equivalence_verification"] = equivalence_verification
    if lineage_verification is not None:
        payload["lineage_verification"] = lineage_verification
    return payload
