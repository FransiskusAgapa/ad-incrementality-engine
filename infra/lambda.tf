# lambda.tf
# Job of this file: the function that answers API requests, and everything it needs to run.
#   1. The code package (a zip built from three files in serving/)
#   2. A shared secret for callers
#   3. The function's own least-privilege role
#   4. A log group with an expiry
#   5. The function itself
#
# AWS Lambda runs this code only when a request arrives. No request, no bill.

# ---------------------------------------------------------------------------
# 1. The code package
# ---------------------------------------------------------------------------
# "archive_file" builds a zip on this machine. Only the three files the function
# needs are listed, so tests and evaluation cases never ship to AWS.
data "archive_file" "api" {
  type        = "zip"
  output_path = "${path.module}/.build/api.zip"

  source {
    content  = file("${path.module}/../serving/handler.py")
    filename = "handler.py"
  }
  source {
    content  = file("${path.module}/../serving/memo.py")
    filename = "memo.py"
  }
  source {
    content  = file("${path.module}/../serving/checks.py")
    filename = "checks.py"
  }
}

# ---------------------------------------------------------------------------
# 2. A shared secret
# ---------------------------------------------------------------------------
# Terraform invents a 32-character value. A caller must send it in the x-api-key header.
# It lives in Terraform's local state (git-ignored) and in the function's settings.
# Trade-off, stated plainly: AWS Secrets Manager is the stronger home for a secret,
# and it bills a monthly fee per secret even when idle. For a demo API whose only
# data is a public results table, a generated value plus a rate limit is proportionate.
resource "random_password" "api_token" {
  length  = 32
  special = false
}

# ---------------------------------------------------------------------------
# 3. The function's own role
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "api_trust" {
  statement {
    sid     = "LambdaMayWearThisBadge"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "api" {
  name               = local.api_name
  description        = "Worn by the who-to-target API function. Reads one file, writes its own logs."
  assume_role_policy = data.aws_iam_policy_document.api_trust.json
}

data "aws_iam_policy_document" "api_permissions" {
  # Read exactly ONE object: the published targeting table. Not the bucket, not the folder.
  statement {
    sid       = "ReadThePublishedTableOnly"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/${local.serving_table_key}"]
  }

  # Write to its own log group only.
  statement {
    sid       = "WriteItsOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }

  # Not here on purpose: permission to call Amazon Bedrock. It is added in the same
  # change that sets memo_writer to "bedrock", so the role never holds a permission it does not use.
}

resource "aws_iam_role_policy" "api" {
  name   = "${local.api_name}-least-privilege"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api_permissions.json
}

# ---------------------------------------------------------------------------
# 4. Log group with an expiry
# ---------------------------------------------------------------------------
# Created here first, for the same reason as the SageMaker log groups: if Lambda
# creates it itself, logs are kept (and billed as storage) with no end date.
resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.api_name}"
  retention_in_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# 5. The function
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "api" {
  function_name = local.api_name
  description   = "Who-to-target API. Looks up one row of the targeting table. Never runs the model."
  role          = aws_iam_role.api.arn

  runtime = "python3.13"
  handler = "handler.lambda_handler" # file handler.py, function lambda_handler

  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256 # a changed file means a new upload

  memory_size = 256 # megabytes. A lookup needs very little.
  timeout     = 10  # seconds. Hard stop for one request.

  environment {
    variables = {
      TABLE_BUCKET = aws_s3_bucket.data.bucket
      TABLE_KEY    = local.serving_table_key
      MEMO_WRITER  = var.memo_writer
      API_TOKEN    = random_password.api_token.result
    }
  }

  # The log group and the permissions must exist before the first request.
  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}
