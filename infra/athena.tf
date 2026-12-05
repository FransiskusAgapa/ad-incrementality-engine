# athena.tf
# Job of this file: the WORKGROUP that every query for this project runs in.
#
# Athena is the query engine: you send SQL, it reads the files in S3, you pay
# per amount of data scanned. There is no server and nothing bills while idle.
#
# A workgroup is a named set of rules for queries. Ours enforces three things:
#   1. where result files are written
#   2. that results are encrypted
#   3. a HARD LIMIT on how much data one query may scan  (the cost guard)

resource "aws_athena_workgroup" "main" {
  name        = "${local.name_prefix}-wg"
  description = "Queries for the Ad Incrementality Engine. Enforces a per-query scan limit."

  # Allows "terraform destroy" to remove the workgroup even if it has query history.
  force_destroy = true

  configuration {
    # true = these settings cannot be overridden by whoever runs a query.
    enforce_workgroup_configuration = true

    # Publish query counts, scan sizes and run times to CloudWatch,
    # so the project's query activity can be measured later.
    publish_cloudwatch_metrics_enabled = true

    # COST GUARD: Athena cancels any query that tries to scan more than this.
    # At 5 dollars per terabyte, 1 gigabyte is about half a cent.
    # So no single query in this workgroup can cost more than about half a cent.
    bytes_scanned_cutoff_per_query = var.athena_scan_limit_bytes

    result_configuration {
      output_location = "s3://${aws_s3_bucket.athena_results.bucket}/results/"

      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
