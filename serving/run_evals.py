"""
run_evals.py  -  the evaluation harness for the memo layer.

Sends every case in evals/cases.json through the real API code and scores each memo with the
three code checks. Reports a pass rate per check and per kind of case, plus speed and tokens.

Run from the project root:
    python serving/run_evals.py                      the template writer (default, free, no AWS)
    python serving/run_evals.py --writer bedrock     the model writer (needs Bedrock access, costs a fraction of a cent)

The same cases grade any writer, so a model is only allowed to replace the template
when it passes the same test the template passes.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHECKS = ["numbers_match_the_table", "range_is_shown", "no_promises"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--writer", choices=["template", "bedrock"], default="template")
    parser.add_argument("--table", default=str(ROOT / "reports" / "10_targeting_table.json"))
    parser.add_argument("--aws-profile", default="portfolio")
    args = parser.parse_args()

    os.environ["TABLE_FILE"] = args.table
    os.environ["MEMO_WRITER"] = args.writer
    os.environ["API_TOKEN"] = "local-evaluation"     # the API refuses everyone when no secret is set
    os.environ["SHOW_REJECTED_NOTE"] = "1"           # the evaluation needs to read what the checker threw away
    if args.writer == "bedrock":      # every AWS call in this process uses the portfolio login
        os.environ["AWS_PROFILE"] = args.aws_profile
        os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-2")
    sys.path.insert(0, str(HERE))
    import handler

    cases = json.loads((HERE / "evals" / "cases.json").read_text())["cases"]
    results = []
    for case in cases:
        started = time.perf_counter()
        response = handler.lambda_handler({"routeKey": "POST /plan", "body": json.dumps(case["request"]),
                                           "headers": {"x-api-key": "local-evaluation"}})
        milliseconds = round((time.perf_counter() - started) * 1000, 1)
        body = json.loads(response["body"])
        checks = body.get("memo_checks", {})
        results.append({
            "id": case["id"], "kind": case["kind"], "status": response["statusCode"],
            "asked_for_writer": args.writer, "memo_writer": body.get("memo_writer"),
            "fallback_reason": body.get("fallback_reason"), "rejected_note": body.get("rejected_note"),
            **{name: bool(checks.get(name, {}).get("passed")) for name in CHECKS},
            "all_passed": bool(checks.get("all_passed")), "milliseconds": milliseconds,
            "memo": body.get("memo"),
        })

    total = len(results)
    passed = sum(r["all_passed"] for r in results)
    by_writer = sum(r["memo_writer"] == args.writer for r in results)
    summary = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "writer_asked_for": args.writer, "cases": total, "passed_every_check": passed,
        "pass_rate_pct": round(100 * passed / total, 1),
        "memos_written_by_the_asked_writer": by_writer,
        "memos_that_fell_back_to_the_template": total - by_writer,
        "pass_rate_by_check_pct": {name: round(100 * sum(r[name] for r in results) / total, 1) for name in CHECKS},
        "pass_rate_by_kind_pct": {kind: round(100 * sum(r["all_passed"] for r in results if r["kind"] == kind) /
                                              sum(r["kind"] == kind for r in results), 1)
                                  for kind in sorted({r["kind"] for r in results})},
        "median_milliseconds": sorted(r["milliseconds"] for r in results)[total // 2],
        "results": results,
    }
    out = ROOT / "reports" / f"11_memo_eval_{args.writer}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2))

    print(f"\n================ MEMO EVALUATION: writer = {args.writer} ================")
    print(f"{'case':<6}{'kind':<10}{'writer':<10}{'numbers':<9}{'range':<7}{'no promise':<12}{'ms':>8}")
    for r in results:
        mark = lambda ok: "pass" if ok else "FAIL"
        print(f"{r['id']:<6}{r['kind']:<10}{str(r['memo_writer']):<10}{mark(r['numbers_match_the_table']):<9}"
              f"{mark(r['range_is_shown']):<7}{mark(r['no_promises']):<12}{r['milliseconds']:>8}")
    print(f"\nPASS RATE: {passed} of {total} cases ({summary['pass_rate_pct']}%)")
    print(f"By check: {summary['pass_rate_by_check_pct']}")
    print(f"By kind:  {summary['pass_rate_by_kind_pct']}")
    print(f"Written by the {args.writer} writer: {by_writer} of {total}. Fell back to the template: {total - by_writer}.")
    for r in results:
        if r["rejected_note"]:
            print(f"\nREJECTED NOTE (case {r['id']}, {r['fallback_reason']}):\n{r['rejected_note']}")
    print(f"\nExample memo (case a20):\n{next(r['memo'] for r in results if r['id'] == 'a20')}")
    print(f"\nSaved: reports\\{out.name}")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
