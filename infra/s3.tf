# s3.tf
# Job of this file: the two storage buckets.
#   1. DATA bucket:            holds the dataset that Athena queries.
#   2. ATHENA RESULTS bucket:  where Athena writes the answer file of every query.
#
# Each bucket gets the same four parts:
#   bucket itself -> public access block -> encryption -> lifecycle (auto clean-up)
# The data bucket gets a fifth: versioning, so a bad targeting table can be rolled back.

# ---------------------------------------------------------------------------
# 1. DATA bucket
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "data" {
  bucket = local.data_bucket_name

  # Allows "terraform destroy" to delete the bucket even when it holds files.
  # Safe here ONLY because this data is re-fetchable: the original lives on the
  # D: drive and can be downloaded again. It is never the last copy.
  force_destroy = true
}

# Four switches that together guarantee nothing in the bucket can become public.
resource "aws_s3_bucket_public_access_block" "data" {
  bucket = aws_s3_bucket.data.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Encrypt every file at rest with S3's own keys (SSE-S3, "AES256").
# This costs nothing. A customer-managed KMS key would bill monthly, so it is not used.
resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# ROLLBACK: versioning keeps every past copy of a file when it is overwritten.
# The API answers from ONE file in this bucket, the targeting table. Without versioning,
# a bad table replaces the good one for good. With it, the last good table is one restore away.
resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id

  versioning_configuration {
    status = "Enabled"
  }
}

# COST GUARDS, three rules:
#   1. Big files upload in pieces ("multipart upload"). If an upload is interrupted, the pieces
#      stay behind, invisible, and are billed as storage. Delete abandoned pieces after 1 day.
#   2. Every pipeline run writes its outputs into its own folder under pipeline/runs/.
#      Nothing ever cleaned them up. Delete them after 30 days. The evidence that matters is
#      copied into the repo's reports/ folder by the run command.
#   3. Versioning keeps old copies forever unless told otherwise. Delete a past copy 30 days
#      after it was replaced.
resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  # Rule 3 is about versions, so versioning must be switched on first.
  depends_on = [aws_s3_bucket_versioning.data]

  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"

    filter {} # empty filter = the rule applies to the whole bucket

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  rule {
    id     = "expire-old-run-outputs"
    status = "Enabled"

    filter {
      prefix = "${local.pipeline_prefix}runs/"
    }

    expiration {
      days = 30
    }
  }

  rule {
    id     = "expire-replaced-copies"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

# ---------------------------------------------------------------------------
# 2. ATHENA RESULTS bucket
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "athena_results" {
  bucket = local.athena_results_bucket_name

  # Query results can always be produced again by re-running the query.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "athena_results" {
  bucket = aws_s3_bucket.athena_results.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "athena_results" {
  bucket = aws_s3_bucket.athena_results.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# COST GUARD: every Athena query leaves a result file here. Without a clean-up
# rule they pile up forever. This rule deletes result files after 7 days.
resource "aws_s3_bucket_lifecycle_configuration" "athena_results" {
  bucket = aws_s3_bucket.athena_results.id

  rule {
    id     = "expire-old-query-results"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}
