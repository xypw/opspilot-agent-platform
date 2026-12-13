"""Recalculate metrics from tracked ranks. No model, network or database needed."""
from hashlib import sha256
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(result):
    text = (ROOT / "evaluation_data/routing_fixtures.tsv").read_text(encoding="utf8")
    labels = {}
    for i, line in enumerate(text.splitlines()):
        library, _, *questions = line.split("\t")
        for q in questions:
            require(q not in labels, "duplicate question")
            labels[q] = (library, f"doc-{i:02}")
    digests = {sha256(text.replace("\n", sep).encode()).hexdigest() for sep in ("\n","\r\n")}
    require(result["sha256"]["routing_fixtures.tsv"] in digests, "fixture fingerprint changed")
    rows = result["rows"]
    require(len(rows) == result["cases"] == len(labels) == 120, "case count mismatch")
    require(result["scored_queries"] == sum(bool(r["scores"]) for r in rows), "wrong denominator")
    methods = ["rrf","reranked"]
    if "promotion_margin" in result:
        methods.append("guarded")
    ranks = {name:[] for name in methods}
    universe = {doc for _,doc in labels.values()}
    for row in rows:
        expected = row["expected"]
        require(labels.pop(row["question"],None) == (row["library"],expected), "changed label")
        candidates = row["candidates"]
        require(len(set(candidates)) == len(candidates) and set(candidates) <= universe, "invalid candidate")
        require(candidates[:3] == row["rrf"], "RRF ranking changed")
        scores = row["scores"]
        require(len(scores) == len(row["reranked"]) and scores == sorted(scores,reverse=True)
                and all(math.isfinite(s) and 0 <= s <= 1 for s in scores), "invalid model scores")
        if "guarded" in methods:
            guarded = list(candidates)
            if len(scores) >= 2 and scores[0]-scores[1] >= result["promotion_margin"]:
                winner = row["reranked"][0]
                guarded.remove(winner)
                guarded.insert(0,winner)
            require(guarded[:3] == row["guarded"], "guarded ranking mismatch")
        for name in methods:
            top = row[name]
            require(len(set(top)) == len(top) == min(3,len(candidates))
                    and set(top) <= set(candidates), "unexpected result set")
            ranks[name].append(top.index(expected)+1 if expected in top else 0)
    totals = {}
    for name, values in ranks.items():
        totals[name] = {
            "hit_at_1":values.count(1), "miss_at_3":values.count(0),
            "recall_at_3":sum(bool(v) for v in values)/len(values),
            "mrr_at_3":sum(1/v for v in values if v)/len(values)}
        for metric, actual in totals[name].items():
            require(math.isclose(actual, result["metrics"][name][metric], abs_tol=1e-10),
                    f"{name}/{metric} mismatch")
    return totals


if __name__ == "__main__":
    for name in ("local-rerank-original","local-rerank-comparison","postgres-rerank-comparison"):
        print(name,check(json.loads((ROOT / f"reports/{name}.json").read_text(encoding="utf8"))))
