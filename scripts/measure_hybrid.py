"""Run the actual hybrid search with local weights against frozen synthetic requests."""
import argparse
from contextlib import contextmanager
import json
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql

from conversation_memory import cached_embedder
from database import load_database_url
from embedding_service import LocalEmbeddingService, attach_embeddings
from hybrid_search import hybrid_search
from knowledge_routing import allowed_title, route_question
from local_reranker import DEFAULT_DIR, WEIGHTS, LocalReranker
from model_runtime import setting
from pgvector_store import PostgresVectorStore
from scripts.compare_routes import corpus_and_labels
from scripts.retrieval_metrics import ROOT, labels, normalized_hash, summarize

LIMIT = 9
THRESHOLD = 0.60


@contextmanager
def database(corpus, embedding):
    url = load_database_url()
    uri = urlsplit(url)
    if uri.hostname not in ("127.0.0.1","::1","localhost") or not uri.path.endswith("_test") or uri.query:
        raise ValueError("local test database ending in _test required")
    schema = "retrieval_" + uuid4().hex

    def connect():
        return psycopg.connect(url, options=f"-c search_path={schema},public")

    with psycopg.connect(url) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with connect() as db:
            db.execute((ROOT/"db/init.sql").read_text(encoding="utf8"))
        store = PostgresVectorStore(embedding, connect)
        for item in corpus:
            store.save_document(item["chunk_id"], item["title"], "synthetic.pdf", 1, [{**item,"page":1}])
        yield store
    finally:
        with psycopg.connect(url) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


class MonitoredRanker(LocalReranker):
    def score(self, query, documents):
        values = super().score(query, documents)
        self.scored = len(values)
        return values


def measure(split, embedding, ranker, corpus, store, use_focus):
    expected, _ = labels(split)
    rows = []
    for question in expected:
        ranker.scored = 0
        options = dict(limit=LIMIT, min_semantic_similarity=THRESHOLD, reranker=ranker, use_focus=use_focus)
        if store is not None:
            results = store.search_hybrid(question, **options)
        else:
            route = route_question(question)
            selected = [r for r in corpus if allowed_title(r["title"],route)]
            results = [] if route.clarification else hybrid_search(question, selected, embedding, **options)
        if results and ranker.scored < len(results):
            raise RuntimeError("reranker fallback during measurement")
        hits = [r["chunk_id"] for r in results]
        rows.append({"question": question, "expected":expected[question], "hits":hits,
                     "scored":ranker.scored})
    return {"metrics":summarize(rows), "rows":rows}


def run(split, postgres, *, use_focus=True):
    base = Path(setting("MEMORY_EMBEDDING_PATH") or ROOT/".models/memory-bge")
    rerank_dir = Path(setting("LOCAL_RERANKER_PATH") or DEFAULT_DIR)
    service = LocalEmbeddingService(model=cached_embedder(str(base)))
    ranker = MonitoredRanker(rerank_dir)
    corpus, _ = corpus_and_labels()
    if postgres:
        with database(corpus, service) as store:
            report = measure(split, service, ranker, corpus, store, use_focus)
    else:
        report = measure(split, service, ranker, attach_embeddings(corpus, service), None, use_focus)
    report.update(split=split, backend="postgres" if postgres else "memory",
                  limit=LIMIT, min_cosine=THRESHOLD, corpus_sha256=normalized_hash("routing_fixtures.tsv"),
                  split_sha256=normalized_hash("routing_fixtures.tsv" if split=="dev" else "routing_transfer.tsv"),
                  weights={p.name:sha256(p.read_bytes()).hexdigest() for p in
                           (base/"model_optimized.onnx", rerank_dir/WEIGHTS, rerank_dir/"vocab.txt",
                            rerank_dir/"tokenizer.json", rerank_dir/"config.json")})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev","transfer"], required=True)
    parser.add_argument("--postgres",action="store_true")
    parser.add_argument("--baseline", action="store_true", help="reproduce the pre-focus baseline")
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output path")
    report = run(args.split, args.postgres, use_focus=not args.baseline)
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps(report["metrics"]))
