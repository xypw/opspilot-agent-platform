import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np

from local_reranker import LocalReranker
from reranker import RerankerUnavailableError
from scripts.compare_local_reranker import evaluate_local


class LocalRerankTests(unittest.TestCase):
    def test_pair_order_inputs_and_batch_boundary(self):
        ranker = LocalReranker("no-network")
        ranker._session = Mock()
        ranker._tokenizer = Mock()
        ranker._tokenizer.encode_batch.side_effect = lambda pairs: [
            SimpleNamespace(ids=[0,int(d)], attention_mask=[1,1], type_ids=[0,1]) for q,d in pairs]
        ranker._session.get_inputs.return_value = [SimpleNamespace(name=k)
            for k in ("input_ids","attention_mask","token_type_ids")]
        def infer(_, inputs):
            self.assertEqual(inputs["input_ids"].dtype, np.int64)
            self.assertTrue((inputs["token_type_ids"][:,1] == 1).all())
            return [inputs["input_ids"]]
        ranker._session.run.side_effect = infer
        values = ranker.score("query",list(map(str,range(11))))
        self.assertEqual(ranker._session.run.call_count, 2)
        self.assertEqual(values[0], .5)
        self.assertEqual(values, sorted(set(values)))
        ranker._session.run.side_effect = lambda *_: [np.array([[np.nan]])]
        with self.assertRaises(RerankerUnavailableError):
            ranker.score("query", ["0"])

    def test_comparison_uses_the_same_candidates(self):
        embedding, ranker = Mock(), Mock()
        embedding.embed_documents.side_effect = lambda texts: [[1,0] for _ in texts]
        embedding.embed_query.return_value = [1,0]
        ranker.score.side_effect = lambda q, texts: list(range(len(texts)))
        result = evaluate_local(embedding, ranker, 0.6)
        self.assertEqual(result["scored_queries"], 120)
        self.assertEqual(ranker.score.call_count, 120)
        for row in result["rows"]:
            self.assertEqual(row["rrf"], row["candidates"][:3])
            self.assertEqual(row["reranked"], row["candidates"][::-1][:3])

    def test_promotion_only_for_clear_lead(self):
        from reranker import rerank_candidates
        initial = [{"chunk_id":name,"content":name,"rrf_score":0.01} for name in "abc"]
        model = Mock(guard_promotion=True)
        model.score.return_value = [0.6,0.1,0.7]
        self.assertEqual(rerank_candidates("退款",initial,model),initial)
        model.score.return_value = [0.01,0.1,0.9]
        self.assertEqual([r["chunk_id"] for r in rerank_candidates("退款",initial,model)],list("cab"))

    def test_pair_tokenizer_respects_vocabulary_ids_and_unicode_line_separator(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tokenizers import Tokenizer
        from tokenizers.models import WordPiece
        from tokenizers.pre_tokenizers import BertPreTokenizer
        from tokenizers.normalizers import BertNormalizer
        from local_reranker import load_pair_tokenizer
        specials = ["[PAD]","[UNK]","[CLS]","[SEP]","[MASK]"]
        source = Tokenizer(WordPiece(vocab={k:i for i,k in enumerate(specials)},unk_token="[UNK]"))
        source.pre_tokenizer = BertPreTokenizer()
        source.normalizer = BertNormalizer()
        vocab = [*specials,"\u2028",*"订单怎么取消"]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source.save(str(root/"tokenizer.json"))
            (root/"config.json").write_text(json.dumps(dict(vocab_size=len(vocab),pad_token_id=0,
                                                        max_position_embeddings=512)),encoding="utf8")
            (root/"vocab.txt").write_text("\n".join(vocab)+"\n",encoding="utf8")
            tokenizer = load_pair_tokenizer(root)
            self.assertEqual(tokenizer.encode("订单怎么取消").ids, list(range(6,12)))

    def test_report_rejects_changed_target_or_summary(self):
        from scripts.check_retrieval_report import ROOT, check
        import json
        report = json.loads((ROOT/"reports/postgres-rerank-comparison.json").read_text(encoding="utf8"))
        check(report)
        report["metrics"]["guarded"]["hit_at_1"] += 1
        with self.assertRaises(ValueError):
            check(report)
        report["rows"][0]["expected"] = "other"
        with self.assertRaisesRegex(ValueError,"changed label"):
            check(report)

    def test_missing_files_never_download(self):
        with self.assertRaises(RerankerUnavailableError):
            LocalReranker("no-such-weight-directory").score("退款", ["退款政策"])
