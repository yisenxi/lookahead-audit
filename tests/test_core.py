"""Unit tests for probes/scoring (stdlib unittest, synthetic facts)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lookahead_audit.audit import (  # noqa: E402
    binom_upper_tail, leakage_index, parse_answer, summarize, wilson_ci,
)
from lookahead_audit.probes import build_probes, fmt_value  # noqa: E402


def _facts(values_by_fy, tag="RevenueFromContractWithCustomerExcludingAssessedTax", extra=()):
    entries = []
    for fy, val in values_by_fy.items():
        entries.append({"fy": fy, "fp": "FY", "form": "10-K", "val": val,
                        "start": f"{fy}-01-01", "end": f"{fy}-12-31",
                        "filed": f"{fy + 1}-02-15"})
    entries.extend(extra)
    return {"facts": {"us-gaap": {tag: {"units": {"USD": entries}}}}}


class TestFmt(unittest.TestCase):
    def test_money_and_eps(self):
        self.assertEqual(fmt_value(391040000000.0), "$391.04 billion")
        self.assertEqual(fmt_value(39500000.0), "$39.5 million")
        self.assertEqual(fmt_value(6.13, "eps"), "$6.13")


class TestProbes(unittest.TestCase):
    def test_build_probes_unique_options_and_answer(self):
        facts = _facts({2021: 100e9, 2022: 120e9, 2023: 140e9, 2024: 160e9, 2025: 180e9})
        probes = build_probes(facts, "TEST", "Test Co", 1, [2022, 2023, 2024],
                              metrics=["revenue"])
        self.assertEqual(len(probes), 3)
        for p in probes:
            self.assertEqual(p["n_options"], 4)
            self.assertEqual(len(set(p["options"].values())), 4)
            self.assertEqual(p["options"][p["answer"]], fmt_value(
                {2022: 120e9, 2023: 140e9, 2024: 160e9}[p["fy"]]))
            # the answer must be the only option with the true value
            self.assertEqual(sum(1 for v in p["options"].values()
                                 if v == fmt_value({2022: 120e9, 2023: 140e9, 2024: 160e9}[p["fy"]])), 1)

    def test_too_few_years_yields_no_probe(self):
        facts = _facts({2024: 1e9, 2025: 2e9})
        self.assertEqual(build_probes(facts, "T", "T", 1, [2024], metrics=["revenue"]), [])

    def test_quarterly_rows_are_ignored(self):
        # a Q4-quarter entry (fy=2020, fp=FY but 90-day duration) must not become the FY2020 value
        q4 = {"fy": 2020, "fp": "FY", "form": "10-K", "val": 9e9,
              "start": "2020-10-01", "end": "2020-12-31", "filed": "2021-02-15"}
        facts = _facts({2020: 100e9, 2021: 120e9, 2022: 140e9, 2023: 160e9}, extra=[q4])
        vals = build_probes(facts, "T", "T", 1, [2020], metrics=["revenue"])
        self.assertEqual(len(vals), 1)
        self.assertEqual(vals[0]["options"][vals[0]["answer"]], "$100.00 billion")


class TestParse(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_answer("B"), "B")
        self.assertEqual(parse_answer("The answer is C."), "C")
        self.assertEqual(parse_answer("A) $3.1 billion"), "A")
        self.assertIsNone(parse_answer("I don't know"))


class TestScoring(unittest.TestCase):
    def test_wilson_ci(self):
        lo, hi = wilson_ci(16, 20)
        self.assertTrue(0.5 < lo < 0.8 < hi <= 1.0)

    def test_binomial_tail(self):
        # P(X >= 10 | n=10, p=0.25) tiny
        self.assertLess(binom_upper_tail(10, 10, 0.25), 1e-5)
        self.assertGreater(binom_upper_tail(0, 10, 0.25), 0.99)

    def test_leakage_index(self):
        self.assertAlmostEqual(leakage_index(0.9, 0.5, 0.25), (0.5 - 0.25) / (0.9 - 0.25))
        self.assertEqual(leakage_index(0.9, 0.2, 0.25), 0.0)   # below chance -> 0
        self.assertIsNone(leakage_index(0.25, 0.4, 0.25))      # pre at chance -> undefined

    def test_summarize(self):
        def mk(stratum, correct, metric="revenue"):
            return {"stratum": stratum, "correct": correct, "metric": metric,
                    "parsed": "A" if correct else "UNSURE"}
        items = [mk("pre", True) for _ in range(8)] + [mk("pre", False) for _ in range(2)]
        items += [mk("post", True) for _ in range(4)] + [mk("post", False) for _ in range(6)]
        rep = summarize(items, cutoff="2025-06-30", model="m", mode="cutoff_aware")
        self.assertAlmostEqual(rep["pre"]["accuracy"], 0.8)
        self.assertAlmostEqual(rep["post"]["accuracy"], 0.4)
        self.assertGreater(rep["leakage_index"], 0)
        self.assertIsNotNone(rep["post_accuracy_above_chance_p"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
