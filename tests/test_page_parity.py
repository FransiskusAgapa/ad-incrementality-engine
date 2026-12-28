"""
test_page_parity.py  -  the web page and the API must give the same answer.

The page (docs/index.html) does its arithmetic in the browser, with docs/plan.js.
The API does the same arithmetic in Python, with serving/handler.py and serving/memo.py.
Two copies of the same math can drift apart, and a page that disagrees with the API by one
visit is a page nobody should trust.

This test runs BOTH copies on the same table, for every budget from 1 to 100 percent and six
audience sizes, and fails if any number or any sentence differs.

The table is made up on purpose, with the awkward values that make two languages disagree:
    a kept share above 100            (the API says "essentially all")
    a range that runs past 0 and 100  (what is shown is clamped)
    whole-valued decimals like 91.0   (Python prints 91.0, JavaScript would print 91)
    exact halves like 4.25 and 12.5   (Python rounds a half to even, JavaScript rounds it up)

It needs Node.js to run the page's code. The checks on GitHub have it. On a machine without it
the test is skipped, with a note saying so.

Run from the project root:
    python -m unittest discover -s tests -p "test_page_parity.py"
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "serving"))
import handler  # noqa: E402
import memo  # noqa: E402

AUDIENCES = [None, 1, 250, 999, 1_000_000, 123_456_789]

RUNNER = """
const plan = require(process.argv[2]);
const table = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));
const audiences = JSON.parse(process.argv[4]);
const out = [];
for (let p = 1; p <= 100; p++) {
  for (const a of audiences) {
    const facts = plan.buildFacts(table, p, a);
    out.push({ facts: facts, memo: plan.templateMemo(facts) });
  }
}
process.stdout.write(JSON.stringify(out));
"""


def awkward_table() -> dict:
    rows = []
    for p in range(1, 101):
        kept = round(min(100.9, 35.0 + p * 0.9), 1)
        if p % 7 == 0:
            kept = float(round(kept))                       # whole-valued decimals: 91.0
        low = round(kept - 12.5, 1) if p > 3 else -4.2      # runs below 0 at the small end
        high = round(kept + 6.3, 1)                         # runs past 100 at the large end
        times = [4.25, 4.35, 2.75, 12.5, 1.05, 3.0][p % 6]  # exact halves and near-halves
        rows.append({"top_percent": p, "kept_pct": kept, "ci_low": low, "ci_high": high, "random_pct": float(p),
                     "times_better_than_random": times, "uplift_points_in_target": 1.234, "score_threshold": 0.01})
    return {"created_at_utc": "2026-12-28T00:00:00+00:00", "learner": "S-learner", "outcome": "visit",
            "graded_rows": 1000, "total_effect_points": 0.7765, "assumptions": ["made up for the test"], "rows": rows}


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed here. The checks on GitHub run this test.")
class ThePageAgreesWithTheApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = awkward_table()
        with tempfile.TemporaryDirectory() as work:
            table_file, runner_file = Path(work) / "table.json", Path(work) / "runner.js"
            table_file.write_text(json.dumps(cls.table), encoding="utf-8")
            runner_file.write_text(RUNNER, encoding="utf-8")
            finished = subprocess.run(["node", str(runner_file), str(ROOT / "docs" / "plan.js"), str(table_file),
                                       json.dumps(AUDIENCES)], capture_output=True, text=True, encoding="utf-8")
        if finished.returncode != 0:
            raise AssertionError("The page's code failed to run:\n" + finished.stderr)
        cls.page = json.loads(finished.stdout)
        cls.api = []
        for p in range(1, 101):
            for audience in AUDIENCES:
                facts = handler.build_facts(cls.table, p, audience)
                cls.api.append({"facts": facts, "memo": memo.template_memo(facts)})

    def test_every_case_was_compared(self):
        self.assertEqual(len(self.page), 100 * len(AUDIENCES))
        self.assertEqual(len(self.page), len(self.api))

    def test_every_number_matches(self):
        for page, api in zip(self.page, self.api):
            self.assertEqual(page["facts"], api["facts"], f"top_percent {api['facts']['top_percent']}")

    def test_every_sentence_matches(self):
        for page, api in zip(self.page, self.api):
            self.assertEqual(page["memo"], api["memo"], f"top_percent {api['facts']['top_percent']}")

    def test_the_awkward_values_were_really_in_the_table(self):
        memos = [case["memo"] for case in self.api]
        self.assertTrue(any("essentially all" in m for m in memos))
        self.assertTrue(any("100.0%" in m for m in memos))
        self.assertTrue(any("0.0% to" in m for m in memos))
        self.assertTrue(any("4.2 times better" in m for m in memos))     # 4.25 rounded to even, not up


if __name__ == "__main__":
    unittest.main()
