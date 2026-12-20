# iam.tf
# Job of this file: the ROLES that this project's SageMaker pipeline and jobs run as.
#
# A job is a separate worker, not you. It needs its own badge (an IAM role).
# A role is made of two policies that answer two different questions:
#   1. TRUST policy       WHO may wear this badge?        -> the SageMaker service
#   2. PERMISSION policy  WHAT may the wearer do?         -> only what this project needs
#
# Two roles:
#   aie-sagemaker   worn by the pipeline (the conductor) and by the Prepare, Train and Grade jobs.
#                   It may NOT write the serving folder, the one place the API reads from.
#   aie-publisher   worn by the Plan job only. It is the one role that may write the serving folder.
#
# Why two: the Plan job sits behind the gate. Giving only that job the right to publish means the
# gate is enforced by permissions, not just by the order of steps. A job that never passed the gate
# cannot overwrite the table the API serves.
#
# Known limit: the pipeline and three of its jobs still share aie-sagemaker, and that role may hand
# the publisher badge to a job. Splitting the conductor from the jobs is the next hardening step.
#
# Nothing in this file costs money. IAM roles and policies are free.

# ---------------------------------------------------------------------------
# 1. TRUST policy: who may wear the badge
# ---------------------------------------------------------------------------
# "aws_iam_policy_document" is a data source: it only BUILDS the policy text (JSON)
# from readable blocks. It creates nothing in AWS by itself.
data "aws_iam_policy_document" "sagemaker_trust" {
  statement {
    sid     = "SageMakerMayWearThisBadge"
    effect  = "Allow"
    actions = ["sts:AssumeRole"] # "put the badge on"

    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sagemaker" {
  name               = local.sagemaker_role_name
  description        = "Worn by the Ad Incrementality Engine pipeline and its Prepare, Train and Grade jobs."
  assume_role_policy = data.aws_iam_policy_document.sagemaker_trust.json

  # A hung job cannot hold credentials longer than this. 3600 seconds = 1 hour.
  max_session_duration = 3600
}

# The publisher role is trusted by the same service: it is worn by a SageMaker job too.
resource "aws_iam_role" "publisher" {
  name               = local.publisher_role_name
  description        = "Worn only by the Plan job. The one role allowed to publish the targeting table the API serves."
  assume_role_policy = data.aws_iam_policy_document.sagemaker_trust.json

  max_session_duration = 3600
}

# ---------------------------------------------------------------------------
# 2. PERMISSION policies: what each wearer may do (least privilege)
# ---------------------------------------------------------------------------

# 2a. JOB BASICS: what ANY job needs in order to run. Both roles start from this.
#     Written once here, then reused below with "source_policy_documents".
data "aws_iam_policy_document" "job_basics" {

  # --- Storage: read the project's data, write only under the pipeline folder ---
  statement {
    sid       = "ListProjectBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.data.arn]
  }

  statement {
    sid       = "ReadProjectData"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/*"]
  }

  statement {
    sid       = "WriteOnlyUnderPipelineFolder"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${aws_s3_bucket.data.arn}/${local.pipeline_prefix}*"]
  }

  # --- Logs: a job's printed text goes to CloudWatch Logs ("the job's diary") ---
  statement {
    sid       = "WriteJobLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["arn:aws:logs:${var.aws_region}:${local.account_id}:log-group:/aws/sagemaker/*"]
  }

  # --- Metrics: this action cannot be limited to one resource, so it is limited
  #     by NAMESPACE instead (only SageMaker's own metric folders). ---
  statement {
    sid       = "PublishJobMetrics"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringLike"
      variable = "cloudwatch:namespace"
      values   = ["/aws/sagemaker/*", "aws/sagemaker/*"]
    }
  }

  # --- Image: pull AWS's ready-made scikit-learn image from its warehouse (ECR) ---
  statement {
    sid       = "LogInToImageWarehouse"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"] # this action only works on "*"
    resources = ["*"]
  }

  statement {
    sid       = "PullScikitLearnImageOnly"
    effect    = "Allow"
    actions   = ["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"]
    resources = ["arn:aws:ecr:${var.aws_region}:*:repository/sagemaker-scikit-learn"]
  }

}

# 2b. PIPELINE AND JOBS role: the basics, MINUS the serving folder, PLUS what a conductor needs.
data "aws_iam_policy_document" "sagemaker_permissions" {
  # Start from the basics above. Statements written below are added to them.
  source_policy_documents = [data.aws_iam_policy_document.job_basics.json]

  # --- THE WALL: this role may not write the serving folder. ---
  # An explicit Deny always wins over an Allow. The basics allow writing anywhere under
  # the pipeline folder, and this statement carves the serving folder back out.
  statement {
    sid       = "MayNotPublishTheServingTable"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.data.arn}/${local.pipeline_prefix}serving/*"]
  }

  # --- Jobs: the pipeline starts, watches and stops Processing and Training jobs ---
  statement {
    sid    = "RunProcessingAndTrainingJobs"
    effect = "Allow"
    actions = [
      "sagemaker:CreateProcessingJob", "sagemaker:DescribeProcessingJob", "sagemaker:StopProcessingJob",
      "sagemaker:CreateTrainingJob", "sagemaker:DescribeTrainingJob", "sagemaker:StopTrainingJob",
      "sagemaker:AddTags", "sagemaker:ListTags",
    ]
    resources = [
      "arn:aws:sagemaker:${var.aws_region}:${local.account_id}:processing-job/*",
      "arn:aws:sagemaker:${var.aws_region}:${local.account_id}:training-job/*",
    ]
  }

  # --- Registry: add model versions to THIS project's shelf only ---
  # CreateModelPackageGroup is here because the pipeline's Register step always asks
  # "create the shelf if it is missing" before adding a version, even when the shelf
  # exists already. Without it the step is refused. It is limited to this one shelf name.
  statement {
    sid    = "RegisterModelVersions"
    effect = "Allow"
    actions = [
      "sagemaker:CreateModelPackageGroup",
      "sagemaker:CreateModelPackage", "sagemaker:DescribeModelPackage", "sagemaker:UpdateModelPackage",
      "sagemaker:DescribeModelPackageGroup", "sagemaker:ListModelPackages",
      "sagemaker:AddTags", "sagemaker:ListTags",
    ]
    resources = [
      "arn:aws:sagemaker:${var.aws_region}:${local.account_id}:model-package-group/${local.model_package_group_name}",
      "arn:aws:sagemaker:${var.aws_region}:${local.account_id}:model-package/${local.model_package_group_name}/*",
    ]
  }

  # --- iam:PassRole: the pipeline hands a badge to each job it starts.
  #     Limited two ways: only this project's two roles, and only to the SageMaker service. ---
  statement {
    sid     = "HandABadgeToItsOwnJobs"
    effect  = "Allow"
    actions = ["iam:PassRole"]
    resources = [
      "arn:aws:iam::${local.account_id}:role/${local.sagemaker_role_name}",
      "arn:aws:iam::${local.account_id}:role/${local.publisher_role_name}",
    ]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["sagemaker.amazonaws.com"]
    }
  }
}

# An "inline" policy lives inside the role and is deleted with it.
resource "aws_iam_role_policy" "sagemaker" {
  name   = "${local.name_prefix}-sagemaker-least-privilege"
  role   = aws_iam_role.sagemaker.id
  policy = data.aws_iam_policy_document.sagemaker_permissions.json
}

# 2c. PUBLISHER role: the basics and nothing more. The basics allow writing under the
#     pipeline folder, and this role has no Deny on the serving folder, so it can publish.
#     It cannot start jobs, register models, or hand out badges.
resource "aws_iam_role_policy" "publisher" {
  name   = "${local.name_prefix}-publisher-least-privilege"
  role   = aws_iam_role.publisher.id
  policy = data.aws_iam_policy_document.job_basics.json
}
