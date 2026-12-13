"""File-only multilingual BERT reranking. Never downloads or calls a provider."""
import json
from pathlib import Path
from threading import Lock

from reranker import RerankerUnavailableError

DEFAULT_DIR = Path(__file__).resolve().parent / ".models/flashrank/ms-marco-MultiBERT-L-12"
WEIGHTS = "flashrank-MultiBERT-L12_Q.onnx"


def load_pair_tokenizer(root):
    from tokenizers import Tokenizer
    # Some MultiBERT distributions bundle a 30,522-entry English tokenizer
    # alongside the 105,879-entry checkpoint. Preserve BERT pair processing,
    # but bind token IDs to the actual multilingual vocabulary.
    config = json.loads((root / "config.json").read_text(encoding="utf8"))
    raw = json.loads((root / "tokenizer.json").read_text(encoding="utf8"))
    # Unicode line/paragraph separators are actual vocabulary entries.
    tokens = (root / "vocab.txt").read_text(encoding="utf8").removesuffix("\n").split("\n")
    vocab = {token:index for index, token in enumerate(tokens)}
    if (not tokens or len(vocab) != len(tokens) or config["vocab_size"] != len(tokens)
            or vocab.get("[PAD]") != config["pad_token_id"]
            or any(vocab.get(k) != raw["model"]["vocab"].get(k)
                   for k in ("[CLS]", "[SEP]", "[UNK]", "[MASK]", "[PAD]"))):
        raise ValueError("reranker vocabulary does not match model")
    raw["model"]["vocab"] = vocab
    tokenizer = Tokenizer.from_str(json.dumps(raw, ensure_ascii=False))
    if "[UNK]" in tokenizer.encode("订单怎么取消").tokens:
        raise ValueError("Chinese token coverage check failed")
    tokenizer.enable_truncation(max_length=min(512, config["max_position_embeddings"]))
    tokenizer.enable_padding(pad_id=config["pad_token_id"], pad_token="[PAD]")
    return tokenizer


class LocalReranker:
    guard_promotion = True

    def __init__(self, root):
        self.root = Path(root)
        self._session = None
        self._lock = Lock()

    def _load(self):
        if not all((self.root / name).is_file() for name in ("tokenizer.json", WEIGHTS)):
            raise FileNotFoundError("local ranking files missing")
        import onnxruntime as ort
        tokenizer = load_pair_tokenizer(self.root)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        self._tokenizer = tokenizer
        self._session = ort.InferenceSession(str(self.root / WEIGHTS), sess_options=opts,
                                             providers=["CPUExecutionProvider"])

    def _batch(self, query, documents):
        import numpy as np
        pairs = self._tokenizer.encode_batch([(query, doc) for doc in documents])
        fields = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}
        inputs = {item.name: np.asarray([getattr(pair, fields[item.name]) for pair in pairs], dtype=np.int64)
                  for item in self._session.get_inputs()}
        logits = self._session.run(None, inputs)[0]
        if logits.shape not in ((len(documents), 1), (len(documents), 2)) or not np.isfinite(logits).all():
            raise ValueError("invalid model output")
        margin = logits[:, 0] if logits.shape[1] == 1 else logits[:, 1] - logits[:, 0]
        return (1 / (1 + np.exp(-np.clip(margin.astype(float), -60, 60)))).tolist()

    def score(self, query, documents):
        if not isinstance(query, str) or not query.strip() or any(
                not isinstance(doc, str) or not doc.strip() for doc in documents):
            raise ValueError("问题和候选正文不能为空")
        if not documents:
            return []
        with self._lock:
            try:
                if self._session is None:
                    self._load()
                scores = []
                for i in range(0, len(documents), 8):
                    scores.extend(self._batch(query, documents[i:i+8]))
                return scores
            except Exception as exc:
                # Tokenizers and ONNX Runtime raise different native exception types.
                raise RerankerUnavailableError("本地重排不可用，保留融合排名") from exc
