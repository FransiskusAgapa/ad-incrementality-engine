"""Tests for the serving code. No AWS, no network. Run from the project root:
       python -m unittest discover -s serving/tests -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABLE = {
    "created_at_utc": "2026-12-11T00:00:00+00:00", "learner": "S-learner", "outcome": "visit", "graded_rows": 1000,
    "total_effect_points": 0.7726, "assumptions": ["a", "b"],
    "rows": [{"top_percent": p, "kept_pct": k, "ci_low": lo, "ci_high": hi, "random_pct": float(p),
              "times_better_than_random": round(k / p, 2), "uplift_points_in_target": 3.54, "score_threshold": 0.01}
             for p, k, lo, hi in [(1, 1.2, -2.2, 2.6), (5, 60.4, 54.9, 66.9), (20, 91.8, 87.0, 96.8), (50, 100.7, 96.9, 104.9),
                                  (100, 100.0, 100.0, 100.0)]],
}

_file = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
json.dump(TABLE, _file)
_file.close()
os.environ["TABLE_FILE"] = _file.name
os.environ.pop("API_TOKEN", None)
os.environ["MEMO_WRITER"] = "template"

import checks      # noqa: E402
import handler     # noqa: E402
import memo        # noqa: E402


def call(route, body=None, headers=None):
    response = handler.lambda_handler({"routeKey": route, "body": json.dumps(body) if body is not None else None, "headers": headers or {}})
    return response["statusCode"], json.loads(response["body"])


class HealthAndRouting(unittest.TestCase):
    def test_health(self):
        status, body = call("GET /health")
        self.assertEqual(status, 200)
        self.assertEqual(body["rows"], 5)

    def test_unknown_route(self):
        self.assertEqual(call("GET /nope")[0], 404)


    def test_missing_table_gives_a_clear_503(self):
        class ClientError(Exception):
            response = {"Error": {"Code": "NoSuchKey"}}

        def no_table():
            raise ClientError()
        with mock.patch.object(handler, "load_table", no_table):
            status, body = call("GET /health")
        self.assertEqual(status, 503)
        self.assertIn("No targeting table", body["error"])


class PlanRequests(unittest.TestCase):
    def test_plan_returns_the_table_row(self):
        status, body = call("POST /plan", {"top_percent": 20})
        self.assertEqual(status, 200)
        self.assertEqual(body["plan"]["kept_pct"], 91.8)
        self.assertEqual(body["plan"]["ad_volume_cut_pct"], 80)
        self.assertTrue(body["memo_checks"]["all_passed"])
        self.assertEqual(body["memo_writer"], "template")

    def test_audience_arithmetic(self):
        _, body = call("POST /plan", {"top_percent": 20, "audience_size": 1_000_000})
        plan = body["plan"]
        self.assertEqual(plan["users_targeted"], 200_000)
        self.assertEqual(plan["extra_outcomes_if_everyone"], 7726)
        self.assertEqual(plan["extra_outcomes_kept"], round(7726 * 0.918))
        self.assertTrue(body["memo_checks"]["all_passed"])

    def test_share_above_100_is_capped_in_what_is_shown(self):
        _, body = call("POST /plan", {"top_percent": 50})
        self.assertEqual(body["plan"]["shown_ci_high"], 100.0)
        self.assertEqual(body["plan"]["ci_high"], 104.9)
        self.assertTrue(body["memo_checks"]["all_passed"])

    def test_share_below_zero_is_floored_in_what_is_shown(self):
        # Found by the evaluation harness: a negative low end made the memo fail its own number check.
        _, body = call("POST /plan", {"top_percent": 1})
        self.assertEqual(body["plan"]["shown_ci_low"], 0.0)
        self.assertEqual(body["plan"]["ci_low"], -2.2)
        self.assertTrue(body["memo_checks"]["all_passed"])

    def test_bad_requests_are_refused(self):
        for bad in ({"top_percent": 0}, {"top_percent": 101}, {"top_percent": "20"}, {"top_percent": 20.5}, {},
                    {"top_percent": 20, "audience_size": -5}, {"top_percent": True}):
            self.assertEqual(call("POST /plan", bad)[0], 400, bad)

    def test_body_that_is_not_json(self):
        response = handler.lambda_handler({"routeKey": "POST /plan", "body": "not json", "headers": {}})
        self.assertEqual(response["statusCode"], 400)

    def test_token_is_required_when_set(self):
        os.environ["API_TOKEN"] = "secret"
        try:
            self.assertEqual(call("POST /plan", {"top_percent": 20})[0], 401)
            self.assertEqual(call("POST /plan", {"top_percent": 20}, {"x-api-key": "secret"})[0], 200)
        finally:
            os.environ.pop("API_TOKEN")


class TheSecondNet(unittest.TestCase):
    def setUp(self):
        self.facts = handler.build_facts(TABLE, 20, 1_000_000)

    def test_template_memo_passes_every_check(self):
        self.assertTrue(checks.run_all(memo.template_memo(self.facts), self.facts)["all_passed"])

    def test_a_wrong_number_is_caught(self):
        bad = memo.template_memo(self.facts).replace("91.8", "95.5")
        result = checks.verify_numbers(bad, self.facts)
        self.assertFalse(result["passed"])
        self.assertIn(95.5, result["unsupported_numbers"])

    def test_a_missing_range_is_caught(self):
        self.assertFalse(checks.has_range("You keep about 91.8% of extra visits.", self.facts)["passed"])

    def test_a_promise_is_caught(self):
        self.assertFalse(checks.banned_phrases("This is guaranteed to work.")["passed"])

    def test_numbers_with_separators_are_read(self):
        self.assertEqual(checks.numbers_in("about 7,093 visits (range 6,722 to 7,479) and 91.8%."), [7093.0, 6722.0, 7479.0, 91.8])

    def test_a_failed_model_call_falls_back_to_the_template(self):
        def refused(facts, question):
            raise RuntimeError("no access")
        with mock.patch.object(memo, "bedrock_memo", refused):     # stands in for the real call, so no network is touched
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "template")
        self.assertIn("could not be called", written["fallback_reason"])
        self.assertTrue(written["checks"]["all_passed"])

    def test_a_model_memo_with_a_wrong_number_is_thrown_away(self):
        def careless(facts, question):
            return "You keep about 99.9% of extra visits (95% range: 87.0% to 96.8%).", {}
        with mock.patch.object(memo, "bedrock_memo", careless):
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "template")
        self.assertIn("failed a check", written["fallback_reason"])

    def test_a_good_model_memo_is_kept(self):
        def careful(facts, question):
            return "Target the top 20% and you keep about 91.8% of extra visits (95% range: 87.0% to 96.8%).", {"input_tokens": 1}
        with mock.patch.object(memo, "bedrock_memo", careful):
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "bedrock")


if __name__ == "__main__":
    unittest.main()
