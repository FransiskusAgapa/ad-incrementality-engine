# budget.tf (account baseline)
# Job of this file: the money alarms for the WHOLE portfolio account.
# Created before any other resource, on purpose.
#
# A budget does not block spending. It WATCHES spending and sends email.
# Budgets without actions are free.

resource "aws_budgets_budget" "account_monthly" {
  name        = "portfolio-account-monthly"
  budget_type = "COST"    # watch dollars (not usage hours or gigabytes)
  time_unit   = "MONTHLY" # the count resets on the 1st of each month

  limit_amount = tostring(var.monthly_limit_usd)
  limit_unit   = "USD"

  # WHAT COUNTS AS "SPEND".
  # Credits and refunds are switched OFF here, so the alarm sees real usage
  # even if a credit quietly pays for it. Otherwise a credit could hide a
  # charge and the alarm would stay silent.
  cost_types {
    include_credit = false
    include_refund = false
  }

  # ALARM 1: early warning. Actual spend this month passed the first-alert amount.
  notification {
    notification_type          = "ACTUAL"
    comparison_operator        = "GREATER_THAN"
    threshold                  = var.first_alert_usd
    threshold_type             = "ABSOLUTE_VALUE" # a dollar amount, not a percent
    subscriber_email_addresses = [var.alert_email]
  }

  # ALARM 2: actual spend this month passed the full monthly limit.
  notification {
    notification_type          = "ACTUAL"
    comparison_operator        = "GREATER_THAN"
    threshold                  = var.monthly_limit_usd
    threshold_type             = "ABSOLUTE_VALUE"
    subscriber_email_addresses = [var.alert_email]
  }

  # ALARM 3: AWS predicts the month will END above the limit, before it happens.
  notification {
    notification_type          = "FORECASTED"
    comparison_operator        = "GREATER_THAN"
    threshold                  = var.monthly_limit_usd
    threshold_type             = "ABSOLUTE_VALUE"
    subscriber_email_addresses = [var.alert_email]
  }
}
