"""Recompute paired retrieval outcomes with the standard library, without model access."""
import json

from scripts.retrieval_metrics import REPORTS, labels, normalized_hash, summarize

FIXED = {
    "dev": "ae47c3afdb56dfc5bba935a406dbab1e36d9571f4e604c3cdd1f434e08a0ba45",
    "transfer": "fc6266a108d9fdfc5ad891a84d81310f6e9d45b1ded55d7d9d8f086612514365",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(report, split):
    expected, domain = labels(split)
    require(report["split"] == split and report["backend"] == "postgres", "wrong data source")
    require(report["min_cosine"] == 0.6 and report["limit"] == 9, "retrieval settings changed")
    require(report["corpus_sha256"] == FIXED["dev"] == normalized_hash("routing_fixtures.tsv"),
            "development corpus drift")
    require(report["split_sha256"] == FIXED[split], "question set drift")
    if split == "transfer":
        require(normalized_hash("routing_transfer.tsv") == FIXED[split], "transfer label drift")
    outcomes = {}
    for row in report["rows"]:
        q, target, hits = row["question"], row["expected"], row["hits"]
        require(q not in outcomes and expected.get(q) == target, "label mismatch or duplicate")
        require(isinstance(hits, list) and len(set(hits)) == len(hits) <= report["limit"]
                and set(hits) <= domain.keys(), "invalid candidate list")
        require(type(row["scored"]) is int and len(hits) <= row["scored"] <= len(domain),
                "unscored candidates")
        outcomes[q] = hits
    require(outcomes.keys() == expected.keys(), "missing questions")
    require(summarize(report["rows"]) == report["metrics"], "summary does not match rows")
    return outcomes


def compare(split, before, after):
    old = validate(before, split)
    new = validate(after, split)
    previous = json.loads((REPORTS/"postgres-rerank-comparison.json").read_text(encoding="utf8"))
    for key in ("model_optimized.onnx", "flashrank-MultiBERT-L12_Q.onnx", "vocab.txt",
                "tokenizer.json", "config.json"):
        require(before["weights"][key] == after["weights"][key] == previous["sha256"][key],
                "model or tokenizer changed")
    if split == "dev":
        require(all(old[row["question"]][:3] == row["guarded"] for row in previous["rows"]),
                "baseline differs from previous top three")
    expected, _ = labels(split)
    fixed, lost, missed = [], [], []
    for query,target in expected.items():
        was_correct = old[query][:1] == [target]
        now_correct = new[query][:1] == [target]
        if not was_correct and now_correct:
            fixed.append(query)
        if was_correct and not now_correct:
            lost.append(query)
        if not now_correct:
            missed.append(query)
    return {"before":before["metrics"], "after":after["metrics"], "fixed":fixed,
            "regressions":lost, "remaining":missed}


def check(split):
    return compare(split, *(json.loads((REPORTS/f"hybrid-{split}-{stage}.json").read_text(encoding="utf8"))
                            for stage in ("before","after")))


if __name__ == "__main__":
    for split in FIXED:
        result = check(split)
        print(json.dumps({split:result}, ensure_ascii=False, indent=2))
        require(not result["regressions"], "a first-hit regression needs review")
        require(result["after"]["hit_at_3"] >= result["before"]["hit_at_3"], "top three degraded")
        if split == "dev":
            require(result["after"]["hit_at_1"] >= 115, "first-hit target missed")
