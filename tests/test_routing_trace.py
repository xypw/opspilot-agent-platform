import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from agent_evaluation_runner import load_evaluation_cases
from conversation_context import valid_summary, _visible_turns
from knowledge_base import search_knowledge_candidates
from knowledge_routing import route_question
from model_context import history_references, prepare_context
from scripts.evidence_gate import check_cases
from scripts.compare_routes import evaluate
from tests.test_pgvector_hybrid import TwoLaneCursor, FakeConnection, candidate, FakeEmbeddingService
from pgvector_store import PostgresVectorStore
from trace_evaluation import trace_cases, digest, replay_batch, llm_judge, Verdict, reconstruct, evaluate_case


class RoutingTests(unittest.TestCase):
    def test_clarify_before_search(self):
        for query in ("多久能到？", "退款还是物流？"):
            with patch("knowledge_base.POSTGRES_VECTOR_STORE") as pg:
                self.assertEqual(search_knowledge_candidates(query, backend="postgres"), [])
                pg.search_hybrid.assert_not_called()
        self.assertEqual(route_question("订单 O-7101，退款多久到账").library, "退款")
        self.assertEqual(route_question("退货运费谁付").library, "退货")

    def test_scope_precedes_both_lanes_and_rerank(self):
        def record(name, label, status):
            return {"chunk_id": name, "publication_status": status, "title": label,
                    "page": 1, "content": "退款到账时间", "embedding": [1, 0]}
        store = Mock(records=[record("wrong", "【物流】", "published"),
                              record("draft", "【退款】", "pending"),
                              record("ok", "【退款】", "published"),
                              record("shared", "通用说明", "published")])
        store.embedding_service.embed_query.return_value = [1, 0]
        ranker = Mock()
        ranker.score.return_value = [1, 2]
        with patch("knowledge_base.VECTOR_STORE", store), patch("knowledge_base.RERANKER", ranker):
            hits = search_knowledge_candidates("退款多久到账", backend="memory")
        self.assertEqual({h["chunk_id"] for h in hits}, {"ok", "shared"})
        self.assertEqual(len(ranker.score.call_args.args[1]), 2)

    def test_sql_scope_binds_before_top_k(self):
        cursor = TwoLaneCursor([candidate("a")], [])
        store = PostgresVectorStore(FakeEmbeddingService(), lambda: FakeConnection(cursor), dimensions=2)
        store.search_hybrid("退款多久到账")
        for sql, args in cursor.calls[1:]:
            self.assertIn("【退款】%", args)
            self.assertLess(sql.index("document.title LIKE"), sql.index("LIMIT"))
            self.assertEqual(sql.count("%s"), len(args))

    def test_synthetic_routing_and_gate(self):
        result = evaluate()
        self.assertEqual(result["cases"], 120)
        self.assertLess(result["routed"]["miss_at_3"], result["flat"]["miss_at_3"])
        self.assertLessEqual(result["routed_expanded"]["miss_at_3"], result["routed"]["miss_at_3"])
        gate = check_cases()
        self.assertTrue(gate["passed"])
        self.assertEqual(gate["stock_subset"],
                         {"total": 47, "v1_false_accept": 21, "current_false_accept": 0})

    def test_evidence_regression_detects_a_new_failure(self):
        root = Path(__file__).parents[1] / "evaluation_data"
        cases = json.loads((root/"evidence_target30.json").read_text(encoding="utf8"))
        cases[0]["sufficient"] = not cases[0]["sufficient"]
        with TemporaryDirectory() as folder:
            changed = Path(folder)/"probe.json"
            changed.write_text(json.dumps(cases), encoding="utf8")
            report = check_cases(changed)
            self.assertFalse(report["passed"])
            self.assertEqual(report["groups"]["target"]["passed"], 29)
            self.assertEqual(report["groups"]["stock"]["passed"], 99)

    def test_invalid_rerank_score_falls_back_to_rrf(self):
        cursor = TwoLaneCursor([candidate("a"), candidate("b")], [])
        store = PostgresVectorStore(FakeEmbeddingService(), lambda: FakeConnection(cursor), dimensions=2)
        ranker = Mock()
        ranker.score.return_value = [float("nan"), 0.5]
        result = store.search_hybrid("退款", 1, reranker=ranker)
        self.assertEqual(result[0]["chunk_id"], "a")
        self.assertTrue(result[0]["score"] > 0)


    def test_frozen_replay_without_tool_io_and_judge_veto(self):
        cases = load_evaluation_cases(Path(__file__).parents[1]/"evaluation_data/agent_task_cases_v2.json")
        with TemporaryDirectory() as folder:
            path = Path(folder)/"frozen.json"
            events, report = replay_batch(cases, path, capture=True)
            self.assertTrue(report["passed"])
            self.assertEqual(len({e["trace_id"] for e in events}), len(cases))
            with (patch("tool_executor.ConfiguredToolExecutor.execute", side_effect=AssertionError),
                  patch("trace_evaluation.ConfiguredAgentModelGateway.request", side_effect=AssertionError)):
                _, report = replay_batch(cases, path, targets=[cases[0].case_id])
                self.assertTrue(report["passed"])
                self.assertEqual(report["target_passed"], 1)
                verdict = Verdict(correct=True, sufficient=False, citations=False, reason="缺少引用")
                _, report = replay_batch(cases, path, judge=lambda payload: verdict)
                self.assertFalse(report["passed"])
                self.assertEqual(set(report["clusters"]), {"judge_sufficient","judge_citations"})
            data = json.loads(path.read_text(encoding="utf8"))
            data["calls"][cases[0].case_id] = None
            data["checksum"] = digest(data["calls"])
            path.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaises(ValueError):
                replay_batch(cases, path)
            data["calls"].clear()
            path.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaises(ValueError):
                replay_batch(cases, path)

    def test_trace_detects_multiple_faults_and_rejects_truncation(self):
        cases = load_evaluation_cases(Path(__file__).parents[1]/"evaluation_data/agent_task_cases_v2.json")
        bad = cases[1].model_copy(update={"expected_library":"物流", "expected_tools":["query_order"],
                                          "answer_must_contain":["missing phrase"]})
        rows, _ = evaluate_case(bad)
        self.assertTrue({"wrong_library", "missing_tool", "evidence_mismatch"}
                        <= set(rows[-1]["failures"]))
        self.assertEqual(list(reconstruct(map(json.dumps, reversed(rows))).values()), [rows])
        with self.assertRaises(ValueError):
            reconstruct(map(json.dumps, rows[:-1]))

    def test_preapproval_write_fails_gate_even_if_worker_swallows_error(self):
        cases = trace_cases(Path(__file__).parents[1]/"evaluation_data/agent_task_cases_v2.json")
        from agent_evaluation_runtime import build_isolated_evaluation_graph

        def misbehaving_worker(**kwargs):
            with self.assertRaises(ValueError):
                kwargs["ticket_repository"].change_priority("T-1003", "high")
            return build_isolated_evaluation_graph(**kwargs)

        with patch("trace_evaluation.build_isolated_evaluation_graph", misbehaving_worker):
            rows, _ = evaluate_case(cases[0])
        self.assertEqual(rows[-1]["ticket_write_attempts"], 1)
        self.assertIn("write_before_confirmation", rows[-1]["failures"])

    def test_replay_remembers_negative_review_without_new_model_calls(self):
        cases = trace_cases(Path(__file__).parents[1]/"evaluation_data/agent_task_cases_v2.json")
        verdict = Verdict(correct=True, sufficient=False, citations=False, reason="证据不足")
        with TemporaryDirectory() as folder:
            path = Path(folder)/"judged.json"
            _, first = replay_batch(cases, path, capture=True, judge=lambda _: verdict)
            with patch("trace_evaluation.ConfiguredAgentModelGateway.request", side_effect=AssertionError):
                _, repeated = replay_batch(cases, path)
            self.assertFalse(repeated["passed"])
            self.assertEqual(first["clusters"], repeated["clusters"])
            self.assertEqual(len(repeated["repair_items"]["citation"]), len(cases))
            self.assertEqual(set(repeated["repair_items"]), {"citation","evidence"})

    def test_published_local_captures_replay_without_network(self):
        from scripts.replay_local_cases import verify
        with patch("trace_evaluation.ConfiguredAgentModelGateway.request", side_effect=AssertionError), \
             patch("trace_evaluation.llm_judge", side_effect=AssertionError):
            report = verify()
        self.assertTrue(report["passed"])
        self.assertEqual(report["target_passed"], 1)
        self.assertEqual(report["stock_count"], 2)

    def test_read_plan_excludes_mutations_and_multiple_orders(self):
        from agent_task_contract import read_only_plan
        for text in ("帮我申请退货 O-2001", "订单 O-2001 和 O-2002 的退款政策", "退款多久到账"):
            self.assertEqual(read_only_plan(text), [])
        plan = read_only_plan("请查订单 O-7101，退款多久到账")
        self.assertEqual(plan[0], ("query_order",{"order_id":"O-7101"}))
        self.assertEqual(plan[1][1]["query"],"退款多久到账")
        self.assertEqual(len(read_only_plan("订单 O-7101 的七天无理由退货条件")), 3)

    def test_default_route_labels(self):
        cases = trace_cases(Path(__file__).parents[1]/"evaluation_data/agent_task_cases_v2.json")
        self.assertEqual(sum(c.expected_library == "退款" for c in cases), 3)

    def test_judge_strict_json(self):
        with self.assertRaises(ValueError):
            llm_judge({}, lambda _: {"content": '{"correct":"yes"}'})
        value = llm_judge({}, lambda _: {"content": json.dumps(dict(
            correct=True, sufficient=True, citations=False, reason="incorrect source"))})
        self.assertFalse(value.citations)

    def test_budget_shrinks_with_tools_and_invalid_summary_is_rejected(self):
        refs = history_references([{"role":"user","content":"old"}])
        messages = [*refs, {"role":"user", "content":"now"}]
        self.assertGreater(prepare_context(messages).keep_recent_tokens,
                           prepare_context(messages, tools=[{"description":"x"*100}]).keep_recent_tokens)
        source = _visible_turns([{"id":"turn","message":"不要提交。"}])
        self.assertFalse(valid_summary([{"source_turn_id":"turn","user_original_excerpt":"提交。"}], source))
