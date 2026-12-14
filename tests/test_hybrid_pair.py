import json
import unittest

from scripts.check_hybrid_pair import REPORTS, check, validate


class HybridPairAuditTests(unittest.TestCase):
    def test_two_independent_denominators(self):
        for split, count in (("dev",120),("transfer",30)):
            result = check(split)
            self.assertEqual(result["after"]["cases"], count)
            self.assertEqual(result["after"]["hit_at_1"]-result["before"]["hit_at_1"],
                             len(result["fixed"])-len(result["regressions"]))
            self.assertEqual(result["regressions"], [])

    def test_missing_duplicate_relabelled_or_changed_summary_fails(self):
        raw = (REPORTS/"hybrid-dev-after.json").read_text(encoding="utf8")
        for change in ("omit","duplicate","label","count","threshold"):
            report = json.loads(raw)
            rows = report["rows"]
            if change == "omit":
                rows.pop()
            elif change == "duplicate":
                rows[1] = rows[0]
            elif change == "label":
                rows[0]["expected"] = "unknown"
            elif change == "count":
                report["metrics"]["hit_at_1"] -= 1
            else:
                report["min_cosine"] = 0.3
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(report, "dev")
