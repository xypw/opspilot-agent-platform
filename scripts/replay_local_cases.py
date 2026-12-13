"""Replay previously captured synthetic local tool decisions and judge verdicts offline."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from trace_evaluation import digest, replay_batch, trace_cases

ROOT = Path(__file__).resolve().parents[1]
CASES = ("refund-policy-rag","refund-how-to-unsupported","order-and-refund-policy")
TARGET = CASES[-1]


def verify():
    cases = [c for c in trace_cases(ROOT/"evaluation_data/agent_task_cases_v2.json") if c.case_id in CASES]
    if [c.case_id for c in cases] != list(CASES):
        raise ValueError("case selection changed")
    sources = {}
    for name, suite in (("initial", cases), ("plan", cases[-1:])):
        doc = json.loads((ROOT/f"reports/local-trace-{name}.json").read_text(encoding="utf8"))
        if (doc["mode"] != "live" or doc["judged"] is not True
                or doc["suite"] != digest([c.model_dump(mode="json") for c in suite])
                or doc["checksum"] != digest(doc["calls"])
                or doc["review_checksum"] != digest([True, doc["reviews"]])
                or doc["decision_checksum"] != digest(["live",doc["decisions"]])):
            raise ValueError("source snapshot drift")
        sources[name] = doc

    # Only the compound path changed. Keep the failed capture and its retest
    # separate, selecting the latter only for this case. Do not rewrite originals.
    merged = dict(sources["initial"])
    for field in ("calls","reviews","decisions"):
        merged[field] = {**merged[field],TARGET:sources["plan"][field][TARGET]}
    merged["checksum"] = digest(merged["calls"])
    merged["review_checksum"] = digest([True,merged["reviews"]])
    merged["decision_checksum"] = digest(["live",merged["decisions"]])
    with TemporaryDirectory() as temp:
        path = Path(temp)/"selected.json"
        path.write_text(json.dumps(merged), encoding="utf8")
        events, report = replay_batch(cases, path, targets=[TARGET])
    report["mode"] = "offline reconstruction of two captures"
    report["judgements"] = [r["case_id"] for r in events if r["event"]=="judge"]
    report["passed"] = report["passed"] and report["judgements"] == list(CASES)
    return report


if __name__ == "__main__":
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(not result["passed"]))
