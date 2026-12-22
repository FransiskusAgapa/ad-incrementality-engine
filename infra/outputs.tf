# outputs.tf
# Job of this file: print useful values after "terraform apply",
# and let other commands read them with "terraform output".
# Commands read names from here, so nothing is typed by hand.

output "data_bucket" {
  description = "Name of the bucket that holds the dataset."
  value       = aws_s3_bucket.data.bucket
}

output "athena_results_bucket" {
  description = "Name of the bucket where Athena writes query results."
  value       = aws_s3_bucket.athena_results.bucket
}

output "build_s3_uri" {
  description = "Full S3 address of the folder holding the build set."
  value       = "s3://${aws_s3_bucket.data.bucket}/${local.build_prefix}"
}

output "glue_database" {
  description = "Name of the catalog database."
  value       = aws_glue_catalog_database.main.name
}

output "glue_table" {
  description = "Name of the build table."
  value       = aws_glue_catalog_table.build.name
}

output "athena_workgroup" {
  description = "Name of the Athena workgroup queries must run in."
  value       = aws_athena_workgroup.main.name
}

output "sagemaker_role_arn" {
  description = "Full address (ARN) of the role the pipeline and its jobs run as."
  value       = aws_iam_role.sagemaker.arn
}

output "publisher_role_arn" {
  description = "Full address (ARN) of the role worn only by the Plan job, the one job allowed to publish the targeting table."
  value       = aws_iam_role.publisher.arn
}

output "model_package_group" {
  description = "Name of the model registry shelf."
  value       = aws_sagemaker_model_package_group.main.model_package_group_name
}

output "pipeline_s3_uri" {
  description = "Full S3 address of the folder where pipeline runs write outputs."
  value       = "s3://${aws_s3_bucket.data.bucket}/${local.pipeline_prefix}"
}

output "api_url" {
  description = "Web address of the who-to-target API."
  value       = aws_apigatewayv2_api.main.api_endpoint
}

output "api_function" {
  description = "Name of the Lambda function behind the API."
  value       = aws_lambda_function.api.function_name
}

output "api_token" {
  description = "Shared secret a caller sends in the x-api-key header. Marked sensitive so Terraform never prints it by accident."
  value       = random_password.api_token.result
  sensitive   = true
}

output "alarm_names" {
  description = "The four alarms that watch the running system."
  value = [
    aws_cloudwatch_metric_alarm.api_server_errors.alarm_name,
    aws_cloudwatch_metric_alarm.api_out_of_capacity.alarm_name,
    aws_cloudwatch_metric_alarm.memo_fallbacks.alarm_name,
    aws_cloudwatch_metric_alarm.feature_drift.alarm_name,
  ]
}

output "metric_namespace" {
  description = "Where this project's own numbers are sent in CloudWatch."
  value       = var.metric_namespace
}
