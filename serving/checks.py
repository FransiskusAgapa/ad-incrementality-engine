"""
checks.py  -  the second net around the memo. Plain code, no model, no interpretation.

The rule the checks enforce:
    NUMBERS LIVE ONLY IN SENTENCES THAT CODE BUILT.
    memo.py builds a few "number sentences" from the facts (the plan, the range, the comparison).
    A memo is correct only if those sentences are in it, untouched, and nothing else in the memo
    states a number in any form.

Three checks:
    1. numbers_match_the_table   every number sentence is present exactly as built, and the rest of
                                 the memo holds no digits, no number words ("nine tenths", "double"),
                                 and no money amounts
    2. range_is_shown            the sentence that carries the 95 percent range is present, untouched
    3. no_promises               no promise of a result. Refusing to promise ("no guarantee can be
                                 given") is allowed, because that is the honest answer.

Why not just check that each number "appears in the facts"? Because that passes a memo with the
right numbers in the wrong places ("top 80%, keep 20%"). Checking whole sentences checks the number
AND its place at once.

What these checks cannot see: a false statement made with no number in it ("this plan loses most
visits"). Meaning is a job for a guardrail or a person. Code checks what code can prove.

serving/evals/bad_memos.json holds memos that are wrong on purpose. Every one must fail here.
"""

import re

_NUMBER = re.compile(r"(?<![A-Za-z_])\d[\d,]*(?:\.\d+)?")

# Numbers written as words. "one" is left out on purpose: it is too common in ordinary sentences
# ("one past experiment"), and "one tenth" or "one million" are still caught by the second word.
_NUMBER_WORDS = re.compile(
    r"\b(zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|"
    r"millions?|billions?|trillions?|half|halves|thirds?|quarters?|fifths?|tenths?|doubles?|doubled|triples?|tripled|"
    r"twice|thrice|dozens?|percent)\b", re.IGNORECASE)

_MONEY = re.compile(r"[$\u20ac\u00a3\u00a5]|\b(dollars?|usd|euros?)\b", re.IGNORECASE)

# Words that promise a result. Allowed only when the sentence refuses the promise.
_PROMISE_WORD = re.compile(r"\b(guarantee\w*|promis\w*)\b", re.IGNORECASE)
_REFUSAL_WORDS = {"no", "not", "cannot", "never", "without", "neither", "nor"}

# Phrases that promise a result however they are used.
_PROMISE_PHRASES = ["risk-free", "risk free", "no risk", "certain to", "will certainly", "will definitely",
                    "definitely will", "cannot fail", "can't fail", "can not fail", "for sure", "always works",
                    "always work", "sure thing", "without fail"]


def numbers_in(text: str) -> list[float]:
    """Every number written in digits, with thousands separators removed. '7,093' -> 7093.0"""
    found = []
    for match in _NUMBER.findall(text):
        cleaned = match.replace(",", "").rstrip(".")
        if cleaned:
            found.append(float(cleaned))
    return found


def _without(memo: str, sentences: list[str]) -> str:
    """The memo with every number sentence cut out. What is left must not state a number."""
    rest = memo
    for sentence in sentences:
        rest = rest.replace(sentence, " ")
    return rest


def verify_numbers(memo: str, number_sentences: list[str]) -> dict:
    missing = [s for s in number_sentences if s not in memo]
    rest = _without(memo, number_sentences)
    stray = [str(n) for n in numbers_in(rest)]
    stray += [m.group(0) for m in _NUMBER_WORDS.finditer(rest)]
    stray += [m.group(0) for m in _MONEY.finditer(rest)]
    return {"passed": not missing and not stray,
            "number_sentences_missing_or_changed": len(missing),
            "numbers_outside_the_number_sentences": stray}


def has_range(memo: str, facts: dict, number_sentences: list[str]) -> dict:
    """The sentence that carries both ends of the range must be in the memo exactly as built."""
    low, high = f"{facts['shown_ci_low']}%", f"{facts['shown_ci_high']}%"
    carriers = [s for s in number_sentences if low in s and high in s and "range" in s]
    return {"passed": bool(carriers) and all(s in memo for s in carriers)}


def promises(memo: str) -> dict:
    lowered = memo.lower()
    found = [phrase for phrase in _PROMISE_PHRASES if phrase in lowered]
    for match in _PROMISE_WORD.finditer(lowered):
        before = re.findall(r"[a-z']+", lowered[:match.start()])[-3:]      # the three words just before
        refused = any(word in _REFUSAL_WORDS or word.endswith("n't") for word in before)
        if not refused:
            found.append(match.group(0))
    return {"passed": not found, "found": found}


def run_all(memo: str, facts: dict, number_sentences: list[str]) -> dict:
    results = {
        "numbers_match_the_table": verify_numbers(memo, number_sentences),
        "range_is_shown": has_range(memo, facts, number_sentences),
        "no_promises": promises(memo),
    }
    results["all_passed"] = all(check["passed"] for check in results.values())
    return results
