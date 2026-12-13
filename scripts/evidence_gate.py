"""Replay the frozen evidence fixtures, grouped by domain and error direction."""
from collections import defaultdict
import json
from pathlib import Path

from evidence_support import assess_evidence_for_question, filter_evidence_for_question_v1
from knowledge_routing import route_question

DATA = Path(__file__).resolve().parents[1] / "evaluation_data"


def check_cases(target_path=DATA/"evidence_target30.json"):
    counts = {}
    historical = {"total": 0, "v1_false_accept": 0, "current_false_accept": 0}
    problems = defaultdict(list)
    seen = set()
    target_keys = set()
    for group, paths in [
        ("target", [target_path]),
        ("stock", [DATA / f"evidence_{stem}.json" for stem in
                   ("sufficiency_cases", "sufficiency_challenge_cases", "holdout_cases", "boundary_cases_v3")]),
    ]:
        total = failed = 0
        for path in paths:
            cases = json.loads(path.read_text(encoding="utf8"))
            if not cases:
                raise ValueError("empty suite")
            for case in cases:
                text = case.get("candidate_content") or case["candidate"]["content"]
                key = (case["question"], text)
                if key in target_keys or type(case["sufficient"]) is not bool:
                    raise ValueError("duplicate or unlabelled target")
                if group == "target":
                    target_keys.add(key)
                if (path, case["case_id"]) in seen:
                    raise ValueError("duplicate or unlabelled case")
                seen.add((path, case["case_id"]))
                assessment = assess_evidence_for_question(*key)
                admitted = assessment.decision == "admit"
                if group == "stock" and path.name.startswith("evidence_sufficiency_"):
                    historical["total"] += 1
                    old = filter_evidence_for_question_v1(case["question"], [{"content": text}])
                    if not case["sufficient"]:
                        historical["v1_false_accept"] += int(bool(old))
                        historical["current_false_accept"] += int(admitted)
                if admitted != case["sufficient"]:
                    failed += 1
                    kind = "false_accept" if admitted else "false_reject"
                    intent = route_question(key[0]).intent
                    problems[f"{group}/{intent}/{kind}/{assessment.reason}"].append(case["case_id"])
                total += 1
        counts[group] = {"passed": total-failed, "total": total}
    return {"passed": not problems and counts["stock"]["total"] == 99
            and counts["target"]["total"] == 30 and historical["total"] == 47,
            "groups": counts, "clusters": dict(problems), "stock_subset": historical}


if __name__ == "__main__":
    report = check_cases()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(int(not report["passed"]))
