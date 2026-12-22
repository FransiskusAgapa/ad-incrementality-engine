"""
memo.py  -  turns the plan's numbers into a short note a marketer can read.

The rule: THE CODE DOES THE MATH AND WRITES EVERY SENTENCE THAT HOLDS A NUMBER.

    number_sentences(facts)   builds the sentences that state the plan, the range and the comparison.
                              These are the only places a number may appear.

Two writers behind one switch (the MEMO_WRITER setting):
    "template"   the number sentences plus a fixed closing line. Free, instant. This is the default.
                 It does not read the reader's question.
    "bedrock"    a small model on Amazon Bedrock adds a short opening note in plain words, for example
                 to answer the reader's question. The note may not contain any number. The number
                 sentences and the closing line are then added by code.
                 Switched on when the account's Bedrock limit allows calls.

Every memo is checked by checks.py before it leaves. A memo that fails a check is thrown away
and the template memo is sent instead.

A note that is thrown away is still WRITTEN TO THE LOG, with the check it failed. Without that,
nobody could read it afterward to tell a real mistake by the model from a mistake by the checker.
The reader of the memo never sees a rejected note.
"""

import json
import os

import checks

SYSTEM_PROMPT = (
    "You write a short opening note for a marketing manager who is planning who should see an ad. "
    "The system adds the plan's numbers right after your note, so you must not state any number: "
    "no digits, no percentages, no amounts of money, and no number words such as 'half', 'double' or 'twenty'. "
    "In at most 60 words and plain sentences, say what this kind of plan does, and answer the reader's question if there is one. "
    "The plan is an estimate from a past experiment. Never promise a result. "
    "If the reader asks for a promise or for certainty, say plainly that no guarantee can be given. "
    "No lists, no headings."
)

CLOSING = ("This assumes every ad shown costs about the same, and that future users behave like the users in the measured experiment. "
           "It is an estimate, and real results can differ.")


def _n(value) -> str:
    """Whole numbers with thousands separators: 7093 -> '7,093'."""
    return f"{int(value):,}"


def number_sentences(facts: dict) -> list[str]:
    """The sentences that carry numbers. Built here, from the facts, and nowhere else."""
    p = facts["top_percent"]
    if facts["kept_pct"] >= 100:
        kept = "essentially all (about 100%)"
    else:
        kept = f"about {facts['kept_pct']}%"
    sentences = [
        f"Plan: show the ad to the top {p}% of users ranked by the model.",
        f"You keep {kept} of the extra {facts['outcome']}s the ad produces "
        f"(95% range: {facts['shown_ci_low']}% to {facts['shown_ci_high']}%), while showing {facts['ad_volume_cut_pct']}% fewer ads.",
        f"Random targeting of the same {p}% would keep about {p}%, so the model's list is about "
        f"{facts['times_better_than_random']} times better.",
    ]
    if facts.get("audience_size"):
        sentences.append(
            f"For an audience of {_n(facts['audience_size'])} users, that is {_n(facts['users_targeted'])} users targeted and about "
            f"{_n(facts['extra_outcomes_kept'])} extra {facts['outcome']}s kept (range {_n(facts['extra_outcomes_kept_low'])} to "
            f"{_n(facts['extra_outcomes_kept_high'])}), out of about {_n(facts['extra_outcomes_if_everyone'])} from showing the ad to everyone."
        )
    return sentences


def template_memo(facts: dict) -> str:
    return " ".join(number_sentences(facts) + [CLOSING])


def bedrock_note(facts: dict, question: str | None) -> tuple[str, dict]:
    """Ask a small model on Amazon Bedrock for a short opening note with NO numbers in it. Returns (note, usage).
    The model is told what kind of plan this is and what the reader asked. It is not given the numbers,
    because its job is the wording around them."""
    import boto3  # included in the Lambda runtime

    client = boto3.client("bedrock-runtime")
    context = {"outcome_being_counted": facts["outcome"], "plan_is_sized_for_a_named_audience": bool(facts.get("audience_size"))}
    user_text = "CONTEXT:\n" + json.dumps(context) + ("\n\nThe reader asked: " + question[:300] if question else "")
    request = dict(
        modelId=os.environ.get("BEDROCK_MODEL_ID", "us.amazon.nova-micro-v1:0"),
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": user_text}]}],
        inferenceConfig={"maxTokens": 150, "temperature": 0},   # hard cap on length, steady wording
    )
    if os.environ.get("GUARDRAIL_ID"):
        request["guardrailConfig"] = {"guardrailIdentifier": os.environ["GUARDRAIL_ID"],
                                      "guardrailVersion": os.environ.get("GUARDRAIL_VERSION", "DRAFT")}
    response = client.converse(**request)
    note = response["output"]["message"]["content"][0]["text"].strip()
    usage = {"input_tokens": response["usage"]["inputTokens"], "output_tokens": response["usage"]["outputTokens"],
             "latency_ms": response.get("metrics", {}).get("latencyMs")}
    return note, usage


def _log(record: dict) -> None:
    """One line in the function's log per fallback. In AWS, printed lines land in CloudWatch Logs.
    The fixed first word makes these lines easy to count and to search for."""
    print("MEMO_FALLBACK " + json.dumps(record))


def write_memo(facts: dict, question: str | None = None, writer: str | None = None) -> dict:
    """Return the memo, which writer produced it, and the result of every check."""
    writer = writer or os.environ.get("MEMO_WRITER", "template")
    sentences = number_sentences(facts)
    fallback_reason = None
    rejected_note = None
    usage = {}
    if writer == "bedrock":
        try:
            note, usage = bedrock_note(facts, question)
            memo = " ".join([note] + sentences + [CLOSING])
            result = checks.run_all(memo, facts, sentences)
            if result["all_passed"]:
                return {"memo": memo, "memo_writer": "bedrock", "checks": result, "usage": usage, "fallback_reason": None,
                        "rejected_note": None}
            failed = [k for k, v in result.items() if isinstance(v, dict) and not v["passed"]]
            fallback_reason = "the model's note failed a check: " + ", ".join(failed)
            rejected_note = note
            # Keep what was thrown away, and exactly what each failed check found in it.
            _log({"reason": "note_failed_a_check", "failed_checks": failed, "rejected_note": note,
                  "found": {k: result[k] for k in failed}, "top_percent": facts["top_percent"]})
        except Exception as error:  # throttled, no access, network: the answer must still go out
            fallback_reason = f"the model could not be called ({type(error).__name__})"
            _log({"reason": "model_could_not_be_called", "error_type": type(error).__name__})
    memo = template_memo(facts)
    return {"memo": memo, "memo_writer": "template", "checks": checks.run_all(memo, facts, sentences), "usage": usage,
            "fallback_reason": fallback_reason, "rejected_note": rejected_note}
