"""Measure local reranking on exactly the RRF candidates. No URLs, downloads or fallback."""
from hashlib import sha256
import json
from pathlib import Path

from conversation_memory import cached_embedder
from embedding_service import LocalEmbeddingService, attach_embeddings
from hybrid_search import hybrid_search
from knowledge_routing import allowed_title, route_question
from local_reranker import DEFAULT_DIR, LocalReranker, WEIGHTS
from model_runtime import setting
from reranker import rerank_candidates, promote_confident_head, LOCAL_PROMOTION_MARGIN
from scripts.compare_routes import corpus_and_labels, ROOT


class RawScores:
    def __init__(self, ranker):
        self.score = ranker.score


def evaluate_local(embedding, ranker, threshold, pg_store=None):
    corpus, labels = corpus_and_labels()
    if pg_store is None:
        indexed = attach_embeddings(corpus, embedding)
    else:
        for doc in corpus:
            pg_store.save_document(doc["chunk_id"], doc["title"], "synthetic.pdf", 1,
                                   [{**doc, "page":1}])
    rows = []
    for question, library, expected in labels:
        route = route_question(question)
        if pg_store is not None:
            candidates = pg_store.search_hybrid(question, 9, min_semantic_similarity=threshold, use_focus=False)
        else:
            scope = [r for r in indexed if allowed_title(r["title"], route)]
            candidates = [] if route.clarification else hybrid_search(
                question, scope, embedding, limit=9, min_semantic_similarity=threshold, use_focus=False)
        reranked = rerank_candidates(question, candidates, RawScores(ranker), limit=3)
        guarded = promote_confident_head(candidates, reranked)[:3]
        rows.append(dict(question=question, library=library, expected=expected,
                         candidates=[x["chunk_id"] for x in candidates],
                         rrf=[x["chunk_id"] for x in candidates[:3]],
                         reranked=[x["chunk_id"] for x in reranked],
                         guarded=[x["chunk_id"] for x in guarded],
                         scores=[x["rerank_score"] for x in reranked]))
    if not any(row["scores"] for row in rows):
        raise ValueError("no candidates scored")
    total = len(rows)
    metrics = {}
    for method in ("rrf","reranked","guarded"):
        ranks = [row[method].index(row["expected"]) + 1 if row["expected"] in row[method] else 0
                 for row in rows]
        metrics[method] = {"hit_at_1": ranks.count(1), "miss_at_3": ranks.count(0),
                           "recall_at_3": (total-ranks.count(0))/total,
                           "mrr_at_3": sum(1/rank for rank in ranks if rank)/total}
    return {"cases":total, "scored_queries":sum(bool(r["scores"]) for r in rows),
            "promotion_margin":LOCAL_PROMOTION_MARGIN, "threshold":threshold,"metrics":metrics,"rows":rows}


if __name__ == "__main__":
    from knowledge_base import MIN_SEMANTIC_SIMILARITY
    root = Path(setting("MEMORY_EMBEDDING_PATH") or ROOT/".models/memory-bge")
    reranker_dir = Path(setting("LOCAL_RERANKER_PATH") or DEFAULT_DIR)
    embedding = LocalEmbeddingService(model=cached_embedder(str(root)))
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--postgres", action="store_true", help="Use a temporary schema in a local test database")
    args = parser.parse_args()
    ranker = LocalReranker(reranker_dir)
    if args.postgres:
        from uuid import uuid4
        from urllib.parse import urlsplit
        import psycopg
        from psycopg import sql
        from pgvector_store import PostgresVectorStore
        from database import load_database_url
        url = load_database_url()
        parsed = urlsplit(url)
        if parsed.hostname not in ("localhost","127.0.0.1","::1") or not parsed.path.endswith("_test"):
            parser.error("a local test database ending in _test is required")
        name = "benchmark_" + uuid4().hex
        def connect():
            return psycopg.connect(url, options=f"-c search_path={name},public")
        with psycopg.connect(url) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            with connect() as db:
                db.execute((ROOT/"db/init.sql").read_text(encoding="utf8"))
            store = PostgresVectorStore(embedding, connect)
            report = evaluate_local(embedding, ranker, MIN_SEMANTIC_SIMILARITY, store)
        finally:
            with psycopg.connect(url) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))
    else:
        report = evaluate_local(embedding, ranker, MIN_SEMANTIC_SIMILARITY)
    report["sha256"] = {p.name:sha256(p.read_bytes()).hexdigest() for p in (
        ROOT/"evaluation_data/routing_fixtures.tsv", reranker_dir/WEIGHTS, reranker_dir/"vocab.txt", reranker_dir/"tokenizer.json",
        reranker_dir/"config.json", root/"model_optimized.onnx")}
    report["scope"] = "synthetic development set, local ONNX, " + (
        "PostgreSQL GIN + pgvector" if args.postgres else "in-memory hybrid retrieval")
    print(json.dumps(report, ensure_ascii=False, indent=2))
