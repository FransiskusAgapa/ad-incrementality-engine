# s3.tf
# Job of this file: the two storage buckets.
#   1. DATA bucket:            holds the dataset that Athena queries.
#   2. ATHENA RESULTS bucket:  where Athena writes the answer file of every query.
#
# Each bucket gets the same four parts:
#   bucket itself -> public access block -> encryption -> lifecycle (auto clean-up)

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

# COST GUARD: big files upload in pieces ("multipart upload"). If an upload is
# interrupted, the pieces stay behind, invisible, and are billed as storage.
# This rule deletes abandoned pieces after 1 day.
resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"

    filter {} # empty filter = the rule applies to the whole bucket

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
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
