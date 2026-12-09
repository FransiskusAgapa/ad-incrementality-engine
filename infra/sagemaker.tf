# sagemaker.tf
# Job of this file: the SageMaker pieces that must exist BEFORE a pipeline can run.
#   1. The model package group: the shelf where approved model versions are recorded.
#   2. Two log groups with an expiry, so job logs never pile up as storage cost.
#
# What is NOT here, on purpose:
#   - The pipeline itself. It is defined in Python (pipeline/pipeline.py), because its
#     steps change as the science changes. Terraform holds the slow-changing foundation.
#   - Any endpoint, notebook or tracking server. Those bill by the hour.
#
# Nothing in this file bills while idle.

# ---------------------------------------------------------------------------
# 1. Model Registry: the shelf
# ---------------------------------------------------------------------------
# Group = the shelf. Each registered model becomes a numbered version on it.
# Note for parking: AWS refuses to delete a shelf that still holds versions,
# so park.ps1 removes the versions first (added in the closing unit).
resource "aws_sagemaker_model_package_group" "main" {
  model_package_group_name        = local.model_package_group_name
  model_package_group_description = "Uplift models for the Ad Incrementality Engine. A version is added only when a pipeline run clears the gate."
}

# ---------------------------------------------------------------------------
# 2. Log groups with an expiry (cost guard)
# ---------------------------------------------------------------------------
# SageMaker writes every job's printed text to these two fixed log group names.
# If they do not exist, SageMaker creates them with NO expiry, and logs are kept
# (and billed as storage) forever. Creating them here first sets the expiry.
resource "aws_cloudwatch_log_group" "processing_jobs" {
  name              = "/aws/sagemaker/ProcessingJobs"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "training_jobs" {
  name              = "/aws/sagemaker/TrainingJobs"
  retention_in_days = var.log_retention_days
}
