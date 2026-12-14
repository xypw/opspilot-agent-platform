import unittest
from unittest.mock import Mock, patch

from hybrid_search import hybrid_search
from knowledge_base import search_knowledge_candidates
from reranker import RerankerUnavailableError
from retrieval_focus import prioritize, query_focus, semantic_query
from tests.test_pgvector_hybrid import TwoLaneCursor, FakeConnection, candidate, FakeEmbeddingService
from pgvector_store import PostgresVectorStore


class RetrievalFocusTests(unittest.TestCase):
    def test_expand_semantic_probe_but_never_rewrite_question_for_ranker(self):
        query = "退换货邮费哪方支付"
        model = Mock()
        model.embed_query.return_value = [1,0]
        ranker = Mock()
        ranker.score.return_value = [0.2,0.2]
        records = [{"chunk_id":key,"title":"【退货】","content":doc,"embedding":[1,0]}
                   for key,doc in [("first","退换货受理地点"),("last","退货运费依据承运合同确定")]]
        for order in (records, list(reversed(records))):
            model.reset_mock()
            result = hybrid_search(query, order, model, limit=1, reranker=ranker)
            self.assertEqual(result[0]["content"],records[1]["content"])
            model.embed_query.assert_called_once()
            self.assertIn("运费", model.embed_query.call_args.args[0])
            self.assertEqual(ranker.score.call_args.args[0],query)

    def test_no_change_for_identifiers_ambiguous_general_or_multi_intent_prompts(self):
        for question in ("退款还是物流？","退款失败 PAYMENT_207","O-2001 的退货运费","今晚吃什么",
                         "退款不想撤销，只查进度", "发票不要下载",
                         "怎么开票，同时想退款","退货费用"+"如何"*60):
            self.assertIsNone(query_focus(question))
            self.assertEqual(semantic_query(question,query_focus(question)),question)

    def test_unrelated_low_score_cannot_be_rescued_by_an_attribute(self):
        row=dict(title="【退货】",chunk_id="anchor",content="运费",embedding=[0,1])
        orthogonal = Mock()
        orthogonal.embed_query.return_value = [1,0]
        self.assertEqual(hybrid_search("退货邮费", [row], orthogonal,
                                      min_semantic_similarity=0.6),[])
        low = candidate("bad",0.05,"退货运费说明",keyword_score=100)
        cursor=TwoLaneCursor([low],[low])
        store=PostgresVectorStore(FakeEmbeddingService(),lambda: FakeConnection(cursor),dimensions=2)
        self.assertEqual(store.search_hybrid("退货邮费"),[])

    def test_preserve_relevance_order_within_each_group_and_citations(self):
        items = [candidate("z"),candidate("b",content="发票税号和名称"),
                 candidate("a",content="发票抬头更正"),candidate("y")]
        result = prioritize(items,query_focus("发票税号要填什么"),3)
        self.assertEqual([r["chunk_id"] for r in result],["b","a","z"])
        self.assertEqual([r["chunk_id"] for r in items],["z","b","a","y"])
        self.assertEqual(result[0]["page"],2)

    def test_pg_rerank_can_only_reorder_admitted_rows(self):
        mismatched = candidate("a",content="退货寄送地址")
        matched = candidate("z",content="退货运费说明")
        cursor = TwoLaneCursor([mismatched,matched],[])
        store = PostgresVectorStore(FakeEmbeddingService(),lambda: FakeConnection(cursor),dimensions=2)
        ranker = Mock()
        ranker.score.return_value=[0.95,0.02]
        result=store.search_hybrid("退货运费谁付",1,reranker=ranker)
        self.assertEqual(result[0]["chunk_id"],"z")

    def test_memory_ranker_outage_reuses_vector_and_keyword_results(self):
        store=Mock(records=[dict(chunk_id="x",title="【发票】",content="发票寄送至邮箱",
                                 embedding=[1,0],page=1)])
        store.embedding_service.embed_query.return_value=[1,0]
        ranker=Mock()
        ranker.score.side_effect=RerankerUnavailableError("fixture")
        from keyword_search import keyword_search
        with (patch("knowledge_base.VECTOR_STORE",store),patch("knowledge_base.RERANKER",ranker),
              patch("hybrid_search.keyword_search",wraps=keyword_search) as lexical,
              self.assertLogs("hybrid_search",level="WARNING")):
            rows=search_knowledge_candidates("发票的邮箱",backend="memory")
        self.assertEqual(rows[0]["chunk_id"],"x")
        ranker.score.assert_called_once()
        store.embedding_service.embed_query.assert_called_once()
        lexical.assert_called_once()
