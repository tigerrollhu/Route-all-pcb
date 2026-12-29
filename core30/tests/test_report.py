"""Small local fixtures only. No KiCad, network, or scoring service required."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from core30.report import METRICS, write_report


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class ReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = {
            "name": "sample",
            "models": [dict(id="m", model="demo", reasoning="off", channel="offline")],
            "families": {"03": "f1", "H03": "f1", "99": "f2"},
            "main": {"boards": ["03"], "seeds": [1]},
            "repeat": None,
        }

    def rows(self, table):
        with (self.root / "report" / (table + ".csv")).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def attempt(self, method="m", board="03", seed=1, phase="main", state="SCORED",
                cp=1, hs=60, status="SUBMITTED"):
        dest = self.root / phase / "attempts" / method / board / str(seed)
        save(dest / "worker" / "summary.json", {
            "status": status, "usage": {"input_tokens": 200, "cached_input_tokens": 150},
            "usage_partial": True, "turns": 10, "tools_s": 5.5})
        sample = f"{method}/{board}/{seed}"
        save(dest / "outcome.json", {"record": dict(method=method, id=board, sample=sample,
             seed=seed, task_sha=board, plan_sha=phase, elapsed_s=10.1, state=state)})
        if state == "SCORED":
            save(dest / "score" / "result.json",
                 dict(id=board, task_sha=board, family_id=self.plan["families"][board],
                      sample=sample, submitted_sha="sha", L1=dict(CP=cp, official_entry=bool(cp)),
                      tracks={"B": {"lo": hs, "hi": 90, "metrics": {
                          "DQ-Mar": {"lo": hs, "hi": 90}}}}))
        return dest

    def rank(self):
        save(self.root / "main" / "ranking.json", {"record": {
            "plan_sha": "main",
            "slots": {"m": [dict(attempt="SCORED", id="03", family="f1", seed=1, cp=1)]},
            "summary": [{"method": "m", "cp": 1, "Rout": 100, "HS-Score": 60, "HS-Upper": 90, "WL": 31.5, "Via": 1.2, "WL_Via_boards": 1}],
            "pairs": []}})

    def test_early_and_late_outcomes(self):
        self.plan["main"]["seeds"] = [1, 2, 3, 4, 5]
        self.attempt(seed=1, state="TIMEOUT", status="PROVIDER_ERROR")
        self.attempt(seed=2, state="INVALID_OR_EVALUATION_ERROR")
        self.attempt(seed=3, cp=0)
        (self.root / "main" / "attempts" / "m" / "03" / "4").mkdir()
        self.rank()  # stale partial rankings must not be published
        self.assertIn("仅展示进度", write_report(self.root, self.plan).read_text(encoding="utf-8"))
        leader, = self.rows("leaderboard")
        self.assertEqual((leader["finished"], leader["planned"], leader["review"]), ("2", "5", "1"))
        self.assertEqual((leader["not_started"], leader["no_outcome"]), ("1", "1"))
        self.assertEqual(leader["cp"], "")
        timeout, review, failed, active, waiting = self.rows("attempts")
        self.assertEqual((timeout["CP"], timeout["success"], timeout["worker_status"]),
                         ("", "0", "PROVIDER_ERROR"))
        self.assertEqual([x["success"] for x in (review, active, waiting)], ["", "", ""])
        self.assertEqual((failed["CP"], failed["HS-Score"]), ("0", "0"))
        self.assertEqual(self.rows("stability")[0]["pass_rate"], "")
        self.assertEqual(self.rows("pairs"), [])

    def test_repeats_do_not_replace_main_or_inflate_usage(self):
        self.plan["repeat"] = {"boards": ["03"], "seeds": [2, 3]}
        self.plan["demo"] = True
        self.attempt()
        self.attempt(seed=2, phase="repeat", cp=0)
        self.attempt(seed=3, phase="repeat", hs=80)
        self.rank()
        self.assertIn("离线合成演示", write_report(self.root, self.plan).read_text(encoding="utf-8"))
        main, = self.rows("leaderboard")
        self.assertEqual((main["cp"], main["HS-Score"], main["channel"]), ("1", "60", "offline"))
        self.assertEqual((main["input_tokens_observed"], main["output_tokens_observed"]), ("200", ""))
        stable, = self.rows("stability")
        self.assertEqual((stable["passed"], stable["planned"], stable["all_pass"]), ("2", "3", "0"))
        self.assertEqual(stable["hs_score_stdev"], "")
        self.attempt(seed=2, phase="repeat", hs=70)
        write_report(self.root, self.plan)
        self.assertEqual(float(self.rows("stability")[0]["hs_score_stdev"]), 10)

    def test_matched_metrics_and_board_weight(self):
        self.plan["main"]["boards"] = ["03", "H03", "99"]
        self.plan["models"].append(dict(id="b", model="other", reasoning="off", channel="api"))
        for board in self.plan["main"]["boards"]:
            self.attempt(board=board, hs=20 if board != "99" else 80)
            self.attempt("b", board)
        write_report(self.root, self.plan)
        metrics = self.rows("common_metrics")
        self.assertEqual(len(metrics), len(METRICS))
        pair, = self.rows("pairs")
        self.assertEqual(pair["both"], "3")
        dq = next(x for x in metrics if x["metric"] == "DQ-Mar")
        self.assertEqual((float(dq["left_lo"]), dq["families"]), (50, "2"))
        self.assertEqual(metrics[0]["left_lo"], "")
        self.attempt("b", "03", cp=0)
        write_report(self.root, self.plan)
        self.assertEqual(self.rows("pairs")[0]["left_only"], "1")

    def test_rejected_submission_is_final_and_ranked(self):
        self.plan["main"]["boards"] = ["03", "99"]
        self.attempt()
        self.attempt(board="99", state="REJECTED_SUBMISSION")
        save(self.root / "main" / "ranking.json", {"record": {
            "plan_sha": "main",
            "slots": {"m": [dict(attempt="SCORED", id="03", family="f1", seed=1, cp=1),
                            dict(attempt="REJECTED_SUBMISSION", id="99", family="f2", seed=1, cp=0, Rout=0.0)]},
            "summary": [{"method": "m", "cp": .5, "Rout": 50, "HS-Score": 30, "HS-Upper": 45, "WL": 31.5, "Via": 1.2, "WL_Via_boards": 1}],
            "pairs": []}})
        text = write_report(self.root, self.plan).read_text(encoding="utf-8")
        self.assertNotIn("仅展示进度", text)
        self.assertIn("50.00% | 50.00 | 30.00 | 45.00 | 31.50 | 1.20", text)
        leader, = self.rows("leaderboard")
        self.assertEqual((leader["finished"], leader["review"], leader["rejected"], leader["Rout"], leader["WL_Via_boards"]),
                         ("2", "0", "1", "50", "1"))
        detail = self.rows("metrics_detail")
        self.assertEqual([(r["board"], r["metric"], r["lo"]) for r in detail], [("03", "DQ-Mar", "60")])
        self.assertFalse(set(METRICS) & set(leader))

    def test_stale_rank_is_refused(self):
        self.attempt(cp=0)
        self.rank()
        with self.assertRaises(ValueError):
            write_report(self.root, self.plan)
