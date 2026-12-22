"""
handler.py  -  the "who to target" API. One small AWS Lambda function behind API Gateway.

    GET  /health                       -> is the service up, and which table is it reading
    POST /plan  {"top_percent": 20}    -> the plan for that budget, with its 95 percent range and a short memo
                optional: "audience_size": 1000000   adds user counts and extra outcomes
                optional: "question": "..."          passed to the model writer, when that writer is on

The function NEVER runs the uplift model. It looks up one row of the targeting table that the
pipeline wrote after a model passed the gate. That is why it needs no heavy libraries and costs
nothing while idle.

Where the table comes from:
    in AWS      S3, at TABLE_BUCKET / TABLE_KEY (the fixed "serving" location)
    on a laptop a local file named by TABLE_FILE (used by the tests)

Who may call POST /plan:
    only a caller that sends the shared secret in the x-api-key header.
    If the secret was never set on the function, EVERY request is refused (the API "fails closed").
"""

import hmac
import json
import os
import time

import memo as memo_writer

# The table is kept between calls while the function stays warm, so S3 is not read on every request.
# It is read again once the kept copy is older than this, so a newly published table, or a table
# restored during a rollback, is served within about a minute.
TABLE_MAX_AGE_SECONDS = int(os.environ.get("TABLE_MAX_AGE_SECONDS", "60"))
_TABLE = None
_TABLE_READ_AT = 0.0


def load_table() -> dict:
    global _TABLE, _TABLE_READ_AT
    if _TABLE is None or time.time() - _TABLE_READ_AT > TABLE_MAX_AGE_SECONDS:
        if os.environ.get("TABLE_FILE"):
            with open(os.environ["TABLE_FILE"], encoding="utf-8") as handle:
                _TABLE = json.load(handle)
        else:
            import boto3
            body = boto3.client("s3").get_object(Bucket=os.environ["TABLE_BUCKET"], Key=os.environ["TABLE_KEY"])["Body"].read()
            _TABLE = json.loads(body)
        _TABLE_READ_AT = time.time()
    return _TABLE


def reply(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def build_facts(table: dict, top_percent: int, audience_size: int | None) -> dict:
    """ALL the arithmetic happens here, in code. The memo writer only words these facts."""
    row = next(r for r in table["rows"] if r["top_percent"] == top_percent)
    facts = {
        "outcome": table["outcome"],
        "top_percent": top_percent,
        "kept_pct": row["kept_pct"],
        "ci_low": row["ci_low"],
        "ci_high": row["ci_high"],
        # A share below 0 or above 100 is noise around the edge, so what is SHOWN stays inside 0 to 100.
        # The raw values stay in ci_low and ci_high.
        "shown_ci_low": max(0.0, min(row["ci_low"], 100.0)),
        "shown_ci_high": max(0.0, min(row["ci_high"], 100.0)),
        "random_pct": row["random_pct"],
        "times_better_than_random": round(row["times_better_than_random"], 1),
        "ad_volume_cut_pct": 100 - top_percent,
        "uplift_points_in_target": row["uplift_points_in_target"],
        "score_threshold": row["score_threshold"],
    }
    if audience_size:
        everyone = audience_size * table["total_effect_points"] / 100.0
        facts.update({
            "audience_size": audience_size,
            "users_targeted": round(audience_size * top_percent / 100.0),
            "extra_outcomes_if_everyone": round(everyone),
            "extra_outcomes_kept": round(everyone * min(row["kept_pct"], 100.0) / 100.0),
            "extra_outcomes_kept_low": round(everyone * facts["shown_ci_low"] / 100.0),
            "extra_outcomes_kept_high": round(everyone * facts["shown_ci_high"] / 100.0),
        })
    return facts


def plan(event: dict) -> dict:
    # FAIL CLOSED: with no secret configured, nobody gets in. The other choice (let everyone in
    # when the setting is missing) would turn one deployment mistake into an open API.
    expected = os.environ.get("API_TOKEN")
    if not expected:
        return reply(503, {"error": "The API is not configured yet: no secret is set, so every request is refused."})
    given = (event.get("headers") or {}).get("x-api-key") or ""
    # compare_digest takes the same time whether the first or the last character is wrong,
    # so the response time gives no hint about how much of a guess was right.
    if not hmac.compare_digest(given.encode(), expected.encode()):
        return reply(401, {"error": "Missing or wrong x-api-key header."})
    try:
        request = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return reply(400, {"error": "The request body must be JSON, for example {\"top_percent\": 20}."})

    top_percent = request.get("top_percent")
    if isinstance(top_percent, bool) or not isinstance(top_percent, int) or not 1 <= top_percent <= 100:
        return reply(400, {"error": "top_percent must be a whole number from 1 to 100."})
    audience_size = request.get("audience_size")
    if audience_size is not None and (isinstance(audience_size, bool) or not isinstance(audience_size, int)
                                      or not 1 <= audience_size <= 1_000_000_000):
        return reply(400, {"error": "audience_size, when given, must be a whole number from 1 to 1,000,000,000."})
    question = request.get("question")
    if question is not None and not isinstance(question, str):
        return reply(400, {"error": "question, when given, must be text."})

    table = load_table()
    facts = build_facts(table, top_percent, audience_size)
    written = memo_writer.write_memo(facts, question)
    body = {
        "plan": facts,
        "memo": written["memo"],
        "memo_writer": written["memo_writer"],
        "memo_checks": written["checks"],
        "fallback_reason": written["fallback_reason"],
        "assumptions": table["assumptions"],
        "model": {"learner": table["learner"], "outcome": table["outcome"], "graded_users": table["graded_rows"],
                  "table_created_at_utc": table["created_at_utc"]},
    }
    # A rejected note goes to the log, never to the caller. The evaluation tool switches this on
    # for itself so the rejected text can be read and graded.
    if os.environ.get("SHOW_REJECTED_NOTE") == "1":
        body["rejected_note"] = written.get("rejected_note")
    return reply(200, body)


def lambda_handler(event: dict, context=None) -> dict:
    route = event.get("routeKey") or f"{event.get('requestContext', {}).get('http', {}).get('method', '')} {event.get('rawPath', '')}"
    try:
        if route == "GET /health":
            table = load_table()
            return reply(200, {"status": "ok", "rows": len(table["rows"]), "learner": table["learner"],
                               "table_created_at_utc": table["created_at_utc"],
                               "memo_writer": os.environ.get("MEMO_WRITER", "template")})
        if route == "POST /plan":
            return plan(event)
        return reply(404, {"error": f"No such route: {route}"})
    except Exception as error:  # never leak a stack trace to a caller
        print(f"ERROR {type(error).__name__}: {error}")
        code = getattr(error, "response", {}).get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "AccessDenied"):
            # The table file is not there yet. The role may read that one file only, so a missing
            # file can also show up as AccessDenied.
            return reply(503, {"error": "No targeting table has been published yet. A model must pass the pipeline's gate first."})
        return reply(500, {"error": "The service hit an internal error."})
