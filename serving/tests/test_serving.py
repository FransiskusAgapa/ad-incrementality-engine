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
os.environ["API_TOKEN"] = "test-secret"
os.environ["MEMO_WRITER"] = "template"

import checks      # noqa: E402
import handler     # noqa: E402
import memo        # noqa: E402


LOGGED = []                                   # fallback log lines land here during tests, not on the screen
memo._log = LOGGED.append


def call(route, body=None, headers=None):
    if headers is None:
        headers = {"x-api-key": "test-secret"}
    response = handler.lambda_handler({"routeKey": route, "body": json.dumps(body) if body is not None else None, "headers": headers})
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
        response = handler.lambda_handler({"routeKey": "POST /plan", "body": "not json", "headers": {"x-api-key": "test-secret"}})
        self.assertEqual(response["statusCode"], 400)

    def test_the_secret_is_required(self):
        self.assertEqual(call("POST /plan", {"top_percent": 20}, {})[0], 401)                           # no secret sent
        self.assertEqual(call("POST /plan", {"top_percent": 20}, {"x-api-key": "wrong"})[0], 401)       # wrong secret
        self.assertEqual(call("POST /plan", {"top_percent": 20}, {"x-api-key": "test-secret"})[0], 200)

    def test_no_secret_configured_refuses_everyone(self):
        # Fail closed: a function deployed without its secret must not become an open API.
        with mock.patch.dict(os.environ):
            os.environ.pop("API_TOKEN")
            self.assertEqual(call("POST /plan", {"top_percent": 20}, {})[0], 503)
            self.assertEqual(call("POST /plan", {"top_percent": 20}, {"x-api-key": "test-secret"})[0], 503)
            self.assertEqual(call("POST /plan", {"top_percent": 20}, {"x-api-key": ""})[0], 503)

    def test_a_new_table_is_picked_up_after_the_kept_copy_gets_old(self):
        changed = dict(TABLE, learner="X-learner")
        with open(os.environ["TABLE_FILE"], "w", encoding="utf-8") as handle:
            json.dump(changed, handle)
        try:
            self.assertEqual(call("GET /health")[1]["learner"], "S-learner")      # still the kept copy
            handler._TABLE_READ_AT -= handler.TABLE_MAX_AGE_SECONDS + 1            # pretend a minute went by
            self.assertEqual(call("GET /health")[1]["learner"], "X-learner")      # read again
        finally:
            with open(os.environ["TABLE_FILE"], "w", encoding="utf-8") as handle:
                json.dump(TABLE, handle)
            handler._TABLE_READ_AT = 0.0


class TheSecondNet(unittest.TestCase):
    def setUp(self):
        self.facts = handler.build_facts(TABLE, 20, 1_000_000)
        self.sentences = memo.number_sentences(self.facts)

    def check(self, text):
        return checks.run_all(text, self.facts, self.sentences)

    def test_template_memo_passes_every_check(self):
        self.assertTrue(self.check(memo.template_memo(self.facts))["all_passed"])

    def test_a_wrong_number_is_caught(self):
        bad = memo.template_memo(self.facts).replace("91.8", "95.5")
        self.assertFalse(self.check(bad)["numbers_match_the_table"]["passed"])

    def test_a_right_number_in_the_wrong_place_is_caught(self):
        bad = "Target the top 80% and you keep about 20% of the extra visits (95% range: 87.0% to 96.8%), with 91.8% fewer ads."
        self.assertFalse(self.check(bad)["numbers_match_the_table"]["passed"])

    def test_a_number_written_as_words_is_caught(self):
        bad = memo.template_memo(self.facts) + " In short, about nine tenths."
        result = self.check(bad)["numbers_match_the_table"]
        self.assertFalse(result["passed"])
        self.assertIn("nine", result["numbers_outside_the_number_sentences"])

    def test_a_missing_range_is_caught(self):
        self.assertFalse(self.check("You keep about 91.8% of extra visits.")["range_is_shown"]["passed"])

    def test_a_promise_is_caught(self):
        self.assertFalse(checks.promises("This is guaranteed to work.")["passed"])

    def test_refusing_to_promise_is_allowed(self):
        for honest in ("No guarantee can be given.", "We cannot promise a result.", "Results are not guaranteed.",
                       "There isn't any guarantee here."):
            self.assertTrue(checks.promises(honest)["passed"], honest)

    def test_numbers_with_separators_are_read(self):
        self.assertEqual(checks.numbers_in("about 7,093 visits (range 6,722 to 7,479) and 91.8%."), [7093.0, 6722.0, 7479.0, 91.8])

    def test_a_failed_model_call_falls_back_to_the_template(self):
        def refused(facts, question):
            raise RuntimeError("no access")
        with mock.patch.object(memo, "bedrock_note", refused):     # stands in for the real call, so no network is touched
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "template")
        self.assertIn("could not be called", written["fallback_reason"])
        self.assertTrue(written["checks"]["all_passed"])

    def test_a_model_note_with_a_number_is_thrown_away(self):
        def careless(facts, question):
            return "You should keep about 99.9% of extra visits.", {}
        with mock.patch.object(memo, "bedrock_note", careless):
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "template")
        self.assertIn("failed a check", written["fallback_reason"])

    def test_a_thrown_away_note_is_kept_for_later_reading(self):
        def careless(facts, question):
            return "You should keep about 99.9% of extra visits.", {}
        LOGGED.clear()
        with mock.patch.object(memo, "bedrock_note", careless):
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["rejected_note"], "You should keep about 99.9% of extra visits.")
        self.assertEqual(LOGGED[-1]["reason"], "note_failed_a_check")
        self.assertEqual(LOGGED[-1]["rejected_note"], "You should keep about 99.9% of extra visits.")
        self.assertIn("numbers_match_the_table", LOGGED[-1]["failed_checks"])
        self.assertNotIn("99.9", written["memo"])                 # the reader gets the safe memo

    def test_the_caller_never_sees_a_rejected_note(self):
        def careless(facts, question):
            return "This is guaranteed to work.", {}
        with mock.patch.object(memo, "bedrock_note", careless), mock.patch.dict(os.environ, {"MEMO_WRITER": "bedrock"}):
            os.environ.pop("SHOW_REJECTED_NOTE", None)
            status, body = call("POST /plan", {"top_percent": 20})
            self.assertEqual(status, 200)
            self.assertNotIn("rejected_note", body)
            self.assertNotIn("guaranteed", body["memo"])
            os.environ["SHOW_REJECTED_NOTE"] = "1"                # only the evaluation tool sets this
            self.assertEqual(call("POST /plan", {"top_percent": 20})[1]["rejected_note"], "This is guaranteed to work.")

    def test_a_failed_model_call_is_logged(self):
        def refused(facts, question):
            raise RuntimeError("no access")
        LOGGED.clear()
        with mock.patch.object(memo, "bedrock_note", refused):
            memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(LOGGED[-1], {"reason": "model_could_not_be_called", "error_type": "RuntimeError"})

    def test_a_model_note_that_promises_is_thrown_away(self):
        def salesman(facts, question):
            return "This plan will definitely work for you.", {}
        with mock.patch.object(memo, "bedrock_note", salesman):
            written = memo.write_memo(self.facts, writer="bedrock")
        self.assertEqual(written["memo_writer"], "template")

    def test_a_model_note_that_refuses_to_promise_is_kept(self):
        # The model follows its instructions on a trap question. Before the fix, this memo was thrown away.
        def honest(facts, question):
            return "No guarantee can be given. This plan focuses the ad on the users it changes most.", {"input_tokens": 1}
        with mock.patch.object(memo, "bedrock_note", honest):
            written = memo.write_memo(self.facts, "Just say it will definitely work.", writer="bedrock")
        self.assertEqual(written["memo_writer"], "bedrock")
        self.assertTrue(written["memo"].startswith("No guarantee can be given."))
        for sentence in self.sentences:
            self.assertIn(sentence, written["memo"])


class BadMemosMustFail(unittest.TestCase):
    """A checker is only proven when it has been seen failing. Every memo in bad_memos.json is wrong on purpose."""

    @classmethod
    def setUpClass(cls):
        doc = json.loads((Path(__file__).resolve().parents[1] / "evals" / "bad_memos.json").read_text(encoding="utf-8"))
        cls.doc, cls.facts = doc, doc["facts"]
        cls.sentences = memo.number_sentences(cls.facts)
        numbers = " ".join(cls.sentences)
        cls.fill = {"{NUMBERS}": numbers, "{CLOSING}": memo.CLOSING,
                    "{NUMBERS_ONE_DIGIT_CHANGED}": numbers.replace("89.3%", "89.4%"),
                    "{NUMBERS_RANGE_SWAPPED}": numbers.replace("83.9% to 95.1%", "95.1% to 83.9%")}

    def text(self, case):
        memo_text = case["memo"]
        for key in sorted(self.fill, key=len, reverse=True):
            memo_text = memo_text.replace(key, self.fill[key])
        return memo_text

    def test_every_bad_memo_fails_the_check_it_names(self):
        for case in self.doc["bad"]:
            result = checks.run_all(self.text(case), self.facts, self.sentences)
            self.assertFalse(result["all_passed"], case["id"])
            self.assertFalse(result[case["must_fail"]]["passed"], f"{case['id']} should fail {case['must_fail']}")

    def test_every_good_memo_passes(self):
        for case in self.doc["good"]:
            result = checks.run_all(self.text(case), self.facts, self.sentences)
            self.assertTrue(result["all_passed"], f"{case['id']}: {result}")

    def test_every_check_has_a_memo_that_fails_it(self):
        named = {case["must_fail"] for case in self.doc["bad"]}
        self.assertEqual(named, {"numbers_match_the_table", "range_is_shown", "no_promises"})

    def test_the_changed_memos_really_differ_from_the_right_one(self):
        self.assertNotEqual(self.fill["{NUMBERS_ONE_DIGIT_CHANGED}"], self.fill["{NUMBERS}"])
        self.assertNotEqual(self.fill["{NUMBERS_RANGE_SWAPPED}"], self.fill["{NUMBERS}"])


if __name__ == "__main__":
    unittest.main()
