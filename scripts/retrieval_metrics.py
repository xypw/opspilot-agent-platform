from hashlib import sha256
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evaluation_data"
REPORTS = ROOT / "reports"


def normalized_hash(name):
    return sha256((DATA / name).read_text(encoding="utf8").encode()).hexdigest()


def labels(split):
    lines = (DATA/"routing_fixtures.tsv").read_text(encoding="utf8").splitlines()
    original, domain = {}, {}
    for index, line in enumerate(lines):
        topic, body, *queries = line.split("\t")
        doc = f"doc-{index:02}"
        domain[doc] = topic
        for query in queries:
            if not body or query in original:
                raise ValueError("duplicate question or empty document")
            original[query] = doc
    if len(original) != 120 or len(domain) != 30:
        raise ValueError("development set changed")
    if split == "dev":
        return original, domain
    if split != "transfer":
        raise ValueError("unknown split")
    extra = {}
    for line in (DATA/"routing_transfer.tsv").read_text(encoding="utf8").splitlines():
        doc, query = line.split("\t")
        if doc not in domain or not query.strip() or query in original or query in extra:
            raise ValueError("invalid extra question")
        extra[query] = doc
    if len(extra) != 30 or set(extra.values()) != set(domain):
        raise ValueError("expected one additional question per document")
    return extra, domain


def summarize(rows):
    def rank(row):
        hits = row["hits"]
        return hits.index(row["expected"]) + 1 if row["expected"] in hits else 0

    ranks = [rank(row) for row in rows]
    n = len(rows)
    return {
        "cases": n, "empty": sum(not r["hits"] for r in rows),
        "missing_from_candidates": ranks.count(0), "hit_at_1": ranks.count(1),
        "hit_at_3": sum(1 <= r <= 3 for r in ranks),
        "recall_at_3": sum(1 <= r <= 3 for r in ranks)/n,
        "mrr_at_3": sum(1/r for r in ranks if 1 <= r <= 3)/n,
    }
