"""Feed frozen retrieval responses through the real graph, including the citation boundary."""
import json
from collections import defaultdict

from agent_evaluation_runtime import build_isolated_evaluation_graph
from agent_evaluation_runner import build_langgraph_runner
from grounding_policy import NO_EVIDENCE_ANSWER
from knowledge_routing import route_question
from scripts.evidence_gate import DATA
from trace_evaluation import Snapshot, digest

SUITES = ("target30", "sufficiency_cases", "sufficiency_challenge_cases", "holdout_cases",
          "boundary_cases_v3")


class FixedSearch:
    """Only the search action is prescribed. The model never receives the expected label."""
    def __init__(self, question):
        self.question = question
        self.calls = 0

    def request(self, mode, messages, *, offer_tools):
        self.calls += 1
        if self.calls == 1:
            return {"role":"assistant", "content":"", "tool_calls":[{"id":"fixture-search",
                    "type":"function","function":{"name":"search_knowledge_base",
                    "arguments":json.dumps({"query":self.question, "limit":3}, ensure_ascii=False)}}]}
        return {"role":"assistant","content":"UNVERIFIED_MODEL_ANSWER"}


def exercise(name, case):
    question = case["question"]
    candidate = case.get("candidate") or {"title":"合成政策样本","page":1,
        "chunk_id":case["case_id"],"content":case["candidate_content"],"score":1.0}
    snapshot = Snapshot([{"request":{"tool":"search_knowledge_base",
                                    "args":{"query":question, "limit":3}}, "result":[candidate]}])
    graph = build_isolated_evaluation_graph(tool_wrapper=snapshot.wrap,model_gateway=FixedSearch(question))
    answer = build_langgraph_runner(graph, mode="mock")(name, question)
    expected = (f'{candidate["content"].rstrip()}\n\n来源：《{candidate["title"]}》第{candidate["page"]}页'
                if case["sufficient"] else NO_EVIDENCE_ANSWER)
    errors = []
    if len(snapshot.calls)!=1 or [s.tool_name for s in answer.tool_trace] != ["search_knowledge_base"]:
        errors.append("tool_sequence")
    if answer.answer != expected:
        errors.append("evidence_mismatch" if case["sufficient"] else "false_accept")
    if answer.status!="COMPLETED" or answer.model_http_attempts or answer.action_id or answer.return_application:
        errors.append("unexpected_side_effect_or_status")
    return {"id":name, "intent":route_question(question).intent, "snapshot_sha256":digest(snapshot.calls),
            "expected_sufficient":case["sufficient"],"answer":answer.answer,"errors":errors}


def verify():
    groups = {"target":[],"stock":[]}
    issues = defaultdict(list)
    seen = set()
    for stem in SUITES:
        group = "target" if stem == "target30" else "stock"
        for case in json.loads((DATA/f"evidence_{stem}.json").read_text(encoding="utf8")):
            name = stem + "/" + case["case_id"]
            if name in seen or type(case["sufficient"]) is not bool:
                raise ValueError("invalid labelled fixture")
            seen.add(name)
            row = exercise(name,case)
            for code in row["errors"]:
                issues[row["intent"]+"/"+code].append(name)
            groups[group].append(row)
    total = {key:len(rows) for key,rows in groups.items()}
    return {"passed":not issues and total=={"target":30,"stock":99}, "counts":total,
            "mode":"frozen search action and response; graph rules and citations executing",
            "issues":dict(issues), "rows":groups}


if __name__=="__main__":
    result = verify()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(int(not result["passed"]))
