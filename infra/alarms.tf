# alarms.tf
# Job of this file: the WATCHER. It rings a bell when the running system misbehaves.
#
# Everything else in this project checks the code BEFORE it runs. This file watches it WHILE it runs.
#
# An alarm is a rule on one number that AWS measures over time (a "metric"). The rule has three parts:
#   WHAT to watch  +  the LINE it must not cross  +  for HOW LONG
#
# Four parts in this file:
#   1. the loudspeaker   an SNS topic that emails a person when an alarm changes state
#   2. a counter         turns one kind of log line into a number, so it can be alarmed on
#   3. three alarms      on the running API
#   4. one alarm         on drift: new users looking unlike the users the model learned from
#
# Every alarm below is told that SILENCE IS FINE (treat_missing_data = "notBreaching").
# This project is parked most of the time and sends no numbers at all. Without that setting,
# an alarm cannot tell "no errors" from "no data" and may ring for nothing.
#
# Cost: four standard alarms and one custom number sit inside CloudWatch's free allowance.
# All of it is removed by park, with everything else.

# ---------------------------------------------------------------------------
# 1. THE LOUDSPEAKER
# An alarm by itself only changes colour. To reach a person it sends a message to an SNS topic,
# and the topic forwards a copy to every subscriber.
# ---------------------------------------------------------------------------
resource "aws_sns_topic" "alerts" {
  name = "${local.name_prefix}-alerts"
}

# AWS emails this address once, asking it to confirm. Until the link in that email is clicked,
# alarm emails are not delivered. The alarms themselves still work and can be read from the CLI.
resource "aws_sns_topic_subscription" "alerts_email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# ---------------------------------------------------------------------------
# 2. A COUNTER MADE FROM LOG LINES
# When the model's note fails a check, the API sends the safe memo and the caller sees no error.
# So no built-in number moves. The API does write one log line starting with MEMO_FALLBACK.
# A metric filter counts those lines and turns the count into a number.
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_metric_filter" "memo_fallbacks" {
  name           = "${local.api_name}-memo-fallbacks"
  log_group_name = aws_cloudwatch_log_group.api.name
  pattern        = "\"MEMO_FALLBACK\""

  metric_transformation {
    name      = "MemoFallbacks"
    namespace = var.metric_namespace
    value     = "1" # each matching line adds 1
    unit      = "Count"
  }
}

# ---------------------------------------------------------------------------
# 3. ALARMS ON THE RUNNING API
# ---------------------------------------------------------------------------

# The API answered with a server error (a status from 500 to 599). That covers a crash in the
# code, a timeout, and the 503 it returns when it has no table to read.
resource "aws_cloudwatch_metric_alarm" "api_server_errors" {
  alarm_name        = "${local.api_name}-server-errors"
  alarm_description = "The API returned at least one server error (5xx) in a minute. Callers are getting failures. Runbook: RUNBOOK.md, 'The API returns errors'."

  namespace   = "AWS/ApiGateway"
  metric_name = "5xx"
  dimensions  = { ApiId = aws_apigatewayv2_api.main.id }

  statistic           = "Sum"                  # add up the errors in each time slice
  period              = 60                     # each time slice is 60 seconds
  evaluation_periods  = 1                      # one bad slice is enough
  comparison_operator = "GreaterThanThreshold" # ring when the sum is above ...
  threshold           = 0                      # ... zero
  treat_missing_data  = "notBreaching"         # no requests at all is not a problem

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn] # also say when it is over
}

# Lambda refused to start the function because too many copies were already running.
# Real callers are being turned away for lack of capacity. (This is not the rate limit:
# the rate limit refuses on purpose, earlier, at the front door.)
resource "aws_cloudwatch_metric_alarm" "api_out_of_capacity" {
  alarm_name        = "${local.api_name}-out-of-capacity"
  alarm_description = "Lambda throttled the API function at least once in a minute: no capacity left to run it. Runbook: RUNBOOK.md, 'The API is out of capacity'."

  namespace   = "AWS/Lambda"
  metric_name = "Throttles"
  dimensions  = { FunctionName = aws_lambda_function.api.function_name }

  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# The model's notes keep getting thrown away. One fallback is the safety net working.
# Several in five minutes means the model writer itself needs attention.
resource "aws_cloudwatch_metric_alarm" "memo_fallbacks" {
  alarm_name        = "${local.api_name}-memo-fallbacks"
  alarm_description = "The model's note was rejected ${var.memo_fallback_alarm_count} or more times in five minutes. Readers still get the safe memo. Runbook: RUNBOOK.md, 'The model's notes keep failing'."

  namespace   = var.metric_namespace
  metric_name = aws_cloudwatch_log_metric_filter.memo_fallbacks.metric_transformation[0].name

  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.memo_fallback_alarm_count
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# ---------------------------------------------------------------------------
# 4. ALARM ON DRIFT
# The drift check (scripts/12_drift_check.py) compares new users with the users the model
# learned from, one feature at a time, and sends the WORST feature's score here as one number.
# A common reading of that score: under 0.10 stable, 0.10 to 0.25 moving, above 0.25 shifted.
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "feature_drift" {
  alarm_name        = "${local.name_prefix}-feature-drift"
  alarm_description = "New users look unlike the users the model learned from (worst feature's drift score above ${var.drift_alarm_threshold}). The targeting table may no longer be trustworthy. Runbook: RUNBOOK.md, 'Drift alarm'."

  namespace   = var.metric_namespace
  metric_name = "MaxFeaturePSI"

  statistic           = "Maximum" # the worst reading in the slice
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.drift_alarm_threshold
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}
