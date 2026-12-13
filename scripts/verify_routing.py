"""Generate a single offline comparison report with distinct metric denominators."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.compare_routes import evaluate
from scripts.evidence_gate import check_cases
from trace_evaluation import replay_batch, trace_cases, reconstruct

ROOT = Path(__file__).resolve().parents[1]


def verify(folder):
    cases = trace_cases(ROOT / "evaluation_data/agent_task_cases_v2.json")
    snapshot = folder / "tools.snapshot.tmp.json"
    out = {"mode": "synthetic lexical routing and isolated mock agent, no external inference"}
    names = ("agent_task_cases_v2.json", "trace_libraries.json", "routing_fixtures.tsv",
             "evidence_target30.json", "evidence_sufficiency_cases.json",
             "evidence_sufficiency_challenge_cases.json", "evidence_holdout_cases.json",
             "evidence_boundary_cases_v3.json")
    out["dataset_sha256"] = {
        name: sha256((ROOT / "evaluation_data" / name).read_text(encoding="utf8").encode()).hexdigest()
        for name in names
    }
    for mode in ("capture", "replay"):
        events, report = replay_batch(cases, snapshot, capture=mode == "capture",
                                      targets=["order-and-refund-policy"])
        trace = folder / (mode + ".tmp.ndjson")
        with trace.open("x", encoding="utf8") as f:
            for row in events:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        with trace.open(encoding="utf8") as source:
            if len(reconstruct(source)) != len(cases):
                raise ValueError("trace count mismatch")
        out[mode] = report
    route = out["routing"] = evaluate()
    out["evidence"] = check_cases()
    out["passed"] = (all(out[k]["passed"] for k in ("capture", "replay", "evidence"))
                     and route["cases"] == 120
                     and all(route["routed_expanded"][key] <= route["routed"][key] <= route["flat"][key]
                             for key in ("wrong_or_missing_library", "miss_at_3")))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-traces", type=Path, help="New directory for synthetic tool I/O only")
    args = parser.parse_args()
    if args.keep_traces:
        args.keep_traces.mkdir(parents=True)
        report = verify(args.keep_traces)
    else:
        with TemporaryDirectory() as temp:
            report = verify(Path(temp))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(int(not report["passed"]))
