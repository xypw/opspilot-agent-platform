"""Frozen synthetic questions. Isolate routing by keeping lexical scoring identical."""
import json
from pathlib import Path
from keyword_search import keyword_search
from knowledge_routing import route_question, allowed_title, lexical_query

ROOT = Path(__file__).resolve().parents[1]


def corpus_and_labels():
    corpus, labels = [], []
    lines = (ROOT/"evaluation_data/routing_fixtures.tsv").read_text(encoding="utf8").splitlines()
    for index, line in enumerate(lines):
        library, document, *queries = line.split("\t")
        identifier = f"doc-{index:02}"
        corpus.append(dict(title=f"【{library}】", content=document, chunk_id=identifier, library=library))
        labels.extend((q, library, identifier) for q in queries)
    if len({q for q, _, _ in labels}) != len(labels):
        raise ValueError("duplicate routing questions")
    return corpus, labels


def evaluate():
    corpus, labels = corpus_and_labels()
    result = {"cases": len(labels), "source": "synthetic paired, same lexical scorer"}
    for variant in ("flat", "routed", "routed_expanded"):
        details = []
        for question, library, expected in labels:
            route = route_question(question)
            candidates = corpus if variant == "flat" else [
                doc for doc in corpus if not route.clarification and allowed_title(doc["title"], route)]
            lookup = lexical_query(question) if variant == "routed_expanded" else question
            hits = keyword_search(lookup, candidates, 3)
            selected = hits[0]["library"] if hits else None
            details.append(dict(question=question, expected=expected, expected_library=library,
                                top_library=selected, hits=[x["chunk_id"] for x in hits],
                                wrong=selected != library, miss=not any(x["chunk_id"] == expected for x in hits)))
        result[variant] = {"wrong_or_missing_library": sum(x["wrong"] for x in details),
                           "wrong_library": sum(x["wrong"] and x["top_library"] is not None for x in details),
                           "empty": sum(x["top_library"] is None for x in details),
                           "miss_at_3": sum(x["miss"] for x in details),
                           "details": details}
        for key in ("wrong_or_missing_library", "wrong_library", "empty", "miss_at_3"):
            result[variant][key + "_percent"] = round(100 * result[variant][key] / len(details), 2)
    return result


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(result["cases"] != 120 or any(
        result["routed_expanded"][key] > result["flat"][key]
        for key in ("wrong_or_missing_library", "miss_at_3")
    )))
