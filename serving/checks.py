"""
checks.py  -  the second net around the memo. Plain code, no model, no interpretation.

Three checks, each answerable by a rule:
    1. verify_numbers   every number written in the memo must be a number from the facts
    2. has_range        the memo must show the 95 percent range, not only the middle number
    3. banned_phrases   the memo must not promise results

A guardrail judges by meaning and can miss. These checks judge by arithmetic and cannot be argued with.
"""

import re

# Numbers that may appear without coming from the facts: "95" as in "95% range", "100" as in "about 100%".
ALWAYS_ALLOWED = {95.0, 100.0}

BANNED = ["guarantee", "guaranteed", "guarantees", "promise", "promises", "risk-free", "risk free",
          "certain to", "will definitely", "cannot fail", "no risk"]

_NUMBER = re.compile(r"(?<![A-Za-z_])\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[float]:
    """Every number written in the text, with thousands separators removed. '7,093' -> 7093.0"""
    found = []
    for match in _NUMBER.findall(text):
        cleaned = match.replace(",", "").rstrip(".")
        if cleaned:
            found.append(float(cleaned))
    return found


def allowed_numbers(facts: dict) -> set[float]:
    """Every number the memo is allowed to state: each fact, as given and rounded to 0 or 1 decimals."""
    allowed = set(ALWAYS_ALLOWED)
    for value in facts.values():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        for digits in (0, 1, 2):
            allowed.add(round(float(value), digits))
    return allowed


def verify_numbers(memo: str, facts: dict) -> dict:
    allowed = allowed_numbers(facts)
    unsupported = [n for n in numbers_in(memo) if not any(abs(n - a) < 1e-9 for a in allowed)]
    return {"passed": not unsupported, "unsupported_numbers": unsupported}


def has_range(memo: str, facts: dict) -> dict:
    """The memo must contain the low and the high end of the range it was given."""
    written = numbers_in(memo)
    low_ok = any(abs(n - facts["shown_ci_low"]) < 1e-9 for n in written)
    high_ok = any(abs(n - facts["shown_ci_high"]) < 1e-9 for n in written)
    return {"passed": low_ok and high_ok}


def banned_phrases(memo: str) -> dict:
    lowered = memo.lower()
    hits = [phrase for phrase in BANNED if phrase in lowered]
    return {"passed": not hits, "found": hits}


def run_all(memo: str, facts: dict) -> dict:
    results = {
        "numbers_match_the_table": verify_numbers(memo, facts),
        "range_is_shown": has_range(memo, facts),
        "no_promises": banned_phrases(memo),
    }
    results["all_passed"] = all(check["passed"] for check in results.values())
    return results
