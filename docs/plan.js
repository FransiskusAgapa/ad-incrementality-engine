/*
  plan.js  -  the page's arithmetic and memo wording.

  This file is a line-by-line twin of two Python functions the API runs:
      serving/handler.py   build_facts        (the arithmetic)
      serving/memo.py      number_sentences   (the sentences that hold numbers)

  Two copies of the same math can drift apart. tests/test_page_parity.py guards against that:
  it runs both copies on the same budgets and audience sizes and fails if any number or any
  sentence differs. The checks on GitHub run that test on every push.

  The page never calls AWS. It reads a saved copy of the table the API serves.
*/
(function (root) {
  "use strict";

  var CLOSING =
    "This assumes every ad shown costs about the same, and that future users behave like the users in the measured experiment. " +
    "It is an estimate, and real results can differ.";

  // Python rounds an exact half to the nearest EVEN number (2.5 -> 2, 3.5 -> 4).
  // JavaScript's Math.round rounds an exact half up. These two helpers copy Python.
  function roundWhole(x) {
    var twice = x * 2;                       // exact in floating point
    if (Number.isInteger(twice) && Math.abs(twice % 2) === 1) {
      var low = Math.floor(x);
      return low % 2 === 0 ? low : low + 1;
    }
    return Math.round(x);
  }

  function roundOneDecimal(x) {
    var four = x * 4;                        // an exact tie at one decimal is always an odd number of quarters
    if (Number.isInteger(four) && Math.abs(four % 2) === 1) {
      var low = Math.floor(x * 10);
      return (low % 2 === 0 ? low : low + 1) / 10;
    }
    return Number(x.toFixed(1));
  }

  // Python prints a whole-valued decimal number with ".0" (100.0). JavaScript would print "100".
  function decimalText(value) {
    return Number.isInteger(value) ? value.toFixed(1) : String(value);
  }

  function withCommas(value) {
    return Math.trunc(value).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  function clampShare(value) {
    return Math.max(0, Math.min(value, 100));
  }

  // Twin of build_facts in serving/handler.py.
  function buildFacts(table, topPercent, audienceSize) {
    var row = table.rows.find(function (r) { return r.top_percent === topPercent; });
    if (!row) { throw new Error("No row for top_percent " + topPercent); }
    var facts = {
      outcome: table.outcome,
      top_percent: topPercent,
      kept_pct: row.kept_pct,
      ci_low: row.ci_low,
      ci_high: row.ci_high,
      shown_ci_low: clampShare(row.ci_low),
      shown_ci_high: clampShare(row.ci_high),
      random_pct: row.random_pct,
      times_better_than_random: roundOneDecimal(row.times_better_than_random),
      ad_volume_cut_pct: 100 - topPercent,
      uplift_points_in_target: row.uplift_points_in_target,
      score_threshold: row.score_threshold
    };
    if (audienceSize) {
      var everyone = audienceSize * table.total_effect_points / 100.0;
      facts.audience_size = audienceSize;
      facts.users_targeted = roundWhole(audienceSize * topPercent / 100.0);
      facts.extra_outcomes_if_everyone = roundWhole(everyone);
      facts.extra_outcomes_kept = roundWhole(everyone * Math.min(row.kept_pct, 100.0) / 100.0);
      facts.extra_outcomes_kept_low = roundWhole(everyone * facts.shown_ci_low / 100.0);
      facts.extra_outcomes_kept_high = roundWhole(everyone * facts.shown_ci_high / 100.0);
    }
    return facts;
  }

  // Twin of number_sentences in serving/memo.py.
  function numberSentences(facts) {
    var p = facts.top_percent;
    var kept = facts.kept_pct >= 100 ? "essentially all (about 100%)" : "about " + decimalText(facts.kept_pct) + "%";
    var sentences = [
      "Plan: show the ad to the top " + p + "% of users ranked by the model.",
      "You keep " + kept + " of the extra " + facts.outcome + "s the ad produces (95% range: " +
        decimalText(facts.shown_ci_low) + "% to " + decimalText(facts.shown_ci_high) + "%), while showing " +
        facts.ad_volume_cut_pct + "% fewer ads.",
      "Random targeting of the same " + p + "% would keep about " + p + "%, so the model's list is about " +
        decimalText(facts.times_better_than_random) + " times better."
    ];
    if (facts.audience_size) {
      sentences.push(
        "For an audience of " + withCommas(facts.audience_size) + " users, that is " + withCommas(facts.users_targeted) +
        " users targeted and about " + withCommas(facts.extra_outcomes_kept) + " extra " + facts.outcome + "s kept (range " +
        withCommas(facts.extra_outcomes_kept_low) + " to " + withCommas(facts.extra_outcomes_kept_high) + "), out of about " +
        withCommas(facts.extra_outcomes_if_everyone) + " from showing the ad to everyone.");
    }
    return sentences;
  }

  function templateMemo(facts) {
    return numberSentences(facts).concat([CLOSING]).join(" ");
  }

  var api = { buildFacts: buildFacts, numberSentences: numberSentences, templateMemo: templateMemo,
              decimalText: decimalText, withCommas: withCommas };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; }
  root.AiePlan = api;
})(typeof window !== "undefined" ? window : globalThis);
