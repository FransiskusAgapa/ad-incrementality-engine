"""
memo.py  -  turns the plan's numbers into a short note a marketer can read.

Two writers behind one switch (the MEMO_WRITER setting):
    "template"   code fills the numbers into fixed sentences. Free, instant, cannot state a wrong number.
                 This is the default.
    "bedrock"    a small model on Amazon Bedrock words the same numbers more naturally.
                 Switched on when the account's Bedrock limit allows calls.

Either way the rule is the same: THE CODE DOES THE MATH, THE WRITER ONLY WORDS IT.
Every memo is checked by checks.py before it leaves. A model-written memo that fails a check
is thrown away and the template memo is sent instead.
"""

import json
import os

import checks

SYSTEM_PROMPT = (
    "You write short planning notes for marketing managers. You are given FACTS as JSON. "
    "Rules: 1) Use only numbers that appear in FACTS, written exactly as given. Never calculate a new number. "
    "2) Always state the 95% range using shown_ci_low and shown_ci_high. "
    "3) Never promise or guarantee a result. These are estimates from one past experiment. "
    "4) State the two assumptions in plain words. 5) At most 120 words, plain sentences, no lists, no headings. "
    "If the reader asks for a guarantee, say plainly that no guarantee can be given and give the estimate with its range."
)


def _n(value) -> str:
    """Whole numbers with thousands separators: 7093 -> '7,093'."""
    return f"{int(value):,}"


def template_memo(facts: dict) -> str:
    p = facts["top_percent"]
    if facts["kept_pct"] >= 100:
        kept = "essentially all (about 100%)"
    else:
        kept = f"about {facts['kept_pct']}%"
    parts = [
        f"Plan: show the ad to the top {p}% of users ranked by the model.",
        f"You keep {kept} of the extra {facts['outcome']}s the ad produces "
        f"(95% range: {facts['shown_ci_low']}% to {facts['shown_ci_high']}%), while showing {facts['ad_volume_cut_pct']}% fewer ads.",
        f"Random targeting of the same {p}% would keep about {p}%, so the model's list is about "
        f"{facts['times_better_than_random']} times better.",
    ]
    if facts.get("audience_size"):
        parts.append(
            f"For an audience of {_n(facts['audience_size'])} users, that is {_n(facts['users_targeted'])} users targeted and about "
            f"{_n(facts['extra_outcomes_kept'])} extra {facts['outcome']}s kept (range {_n(facts['extra_outcomes_kept_low'])} to "
            f"{_n(facts['extra_outcomes_kept_high'])}), out of about {_n(facts['extra_outcomes_if_everyone'])} from showing the ad to everyone."
        )
    parts.append(
        "This assumes every ad shown costs about the same, and that future users behave like the users in the measured experiment. "
        "It is an estimate, and real results can differ."
    )
    return " ".join(parts)


def bedrock_memo(facts: dict, question: str | None) -> tuple[str, dict]:
    """Ask a small model on Amazon Bedrock to word the facts. Returns (memo, usage)."""
    import boto3  # included in the Lambda runtime

    client = boto3.client("bedrock-runtime")
    user_text = "FACTS:\n" + json.dumps(facts) + ("\n\nThe reader also asked: " + question[:300] if question else "")
    request = dict(
        modelId=os.environ.get("BEDROCK_MODEL_ID", "us.amazon.nova-micro-v1:0"),
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": user_text}]}],
        inferenceConfig={"maxTokens": 300, "temperature": 0},   # hard cap on length, steady wording
    )
    if os.environ.get("GUARDRAIL_ID"):
        request["guardrailConfig"] = {"guardrailIdentifier": os.environ["GUARDRAIL_ID"],
                                      "guardrailVersion": os.environ.get("GUARDRAIL_VERSION", "DRAFT")}
    response = client.converse(**request)
    memo = response["output"]["message"]["content"][0]["text"].strip()
    usage = {"input_tokens": response["usage"]["inputTokens"], "output_tokens": response["usage"]["outputTokens"],
             "latency_ms": response.get("metrics", {}).get("latencyMs")}
    return memo, usage


def write_memo(facts: dict, question: str | None = None, writer: str | None = None) -> dict:
    """Return the memo, which writer produced it, and the result of every check."""
    writer = writer or os.environ.get("MEMO_WRITER", "template")
    fallback_reason = None
    usage = {}
    if writer == "bedrock":
        try:
            memo, usage = bedrock_memo(facts, question)
            result = checks.run_all(memo, facts)
            if result["all_passed"]:
                return {"memo": memo, "memo_writer": "bedrock", "checks": result, "usage": usage, "fallback_reason": None}
            fallback_reason = "the model's memo failed a check: " + ", ".join(k for k, v in result.items() if isinstance(v, dict) and not v["passed"])
        except Exception as error:  # throttled, no access, network: the answer must still go out
            fallback_reason = f"the model could not be called ({type(error).__name__})"
    memo = template_memo(facts)
    return {"memo": memo, "memo_writer": "template", "checks": checks.run_all(memo, facts), "usage": usage,
            "fallback_reason": fallback_reason}
