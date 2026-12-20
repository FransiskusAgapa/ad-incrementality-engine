# locals.tf
# Job of this file: build the names that several other files share.
# A "local" is a value computed once and reused, so a name is never typed twice.

# A "data source" READS something that already exists. It creates nothing.
# This one asks AWS: "which account am I logged in to?"
data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id

  # Every resource name starts with the project's short code (aie).
  name_prefix = var.project_code

  # S3 bucket names must be unique across ALL of AWS, worldwide.
  # Adding the account number and region makes ours unique and self-describing.
  data_bucket_name           = "${local.name_prefix}-data-${local.account_id}-${var.aws_region}"
  athena_results_bucket_name = "${local.name_prefix}-athena-results-${local.account_id}-${var.aws_region}"

  # Folder (prefix) inside the data bucket where the BUILD set lives.
  build_prefix = "curated/build/"

  # Folder inside the data bucket where pipeline runs write their outputs
  # (prepared sets, model files, evaluation reports). The job role may write ONLY here.
  pipeline_prefix = "pipeline/"

  # The ONE file the API may read: the newest targeting table from a model that passed the gate.
  serving_table_key = "${local.pipeline_prefix}serving/targeting_table.json"
  api_name          = "${local.name_prefix}-api"

  # Names shared by iam.tf and sagemaker.tf.
  sagemaker_role_name      = "${local.name_prefix}-sagemaker"
  publisher_role_name      = "${local.name_prefix}-publisher"
  model_package_group_name = "${local.name_prefix}-uplift-models"
}
