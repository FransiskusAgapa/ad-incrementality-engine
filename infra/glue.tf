# glue.tf
# Job of this file: the DATA CATALOG entries.
#
# The files in S3 are just bytes. A query engine needs to be told:
#   "there is a table called build, its files are in THIS folder,
#    they are Parquet, and these are the columns."
# That description is called metadata, and the Glue Data Catalog stores it.
# Nothing here moves or copies data. It only describes data that is already in S3.
#
# SCHEMA FIRST: the columns are declared here in code, on purpose,
# instead of letting a tool guess them. The schema is a reviewed decision.

# The columns of the build table, in file order.
# name = the column's name inside the Parquet file. type = how Athena should read it.
locals {
  build_columns = concat(
    [{ name = "row_id", type = "bigint" }],                             # position in the original file
    [for i in range(12) : { name = "f${i}", type = "float" }],          # f0 ... f11, the 12 features
    [
      { name = "treatment", type = "tinyint" },  # 1 = assigned to the ad group
      { name = "exposure", type = "tinyint" },   # 1 = actually saw an ad
      { name = "visit", type = "tinyint" },      # 1 = visited
      { name = "conversion", type = "tinyint" }, # 1 = converted
    ]
  )
}

# A database is a named group of tables. It holds no data itself.
resource "aws_glue_catalog_database" "main" {
  name        = "${local.name_prefix}_db"
  description = "Tables for the Ad Incrementality Engine."
}

# The table: a description that points at the build folder in S3.
resource "aws_glue_catalog_table" "build" {
  name          = "build"
  database_name = aws_glue_catalog_database.main.name
  description   = "Build set (about 80 percent of the Criteo uplift data). The sealed replay set is NOT in this table."

  # EXTERNAL = the data lives in S3 and is not owned by the table.
  # Dropping the table would remove only this description, never the files.
  table_type = "EXTERNAL_TABLE"

  parameters = {
    EXTERNAL       = "TRUE"
    classification = "parquet"
  }

  storage_descriptor {
    # Athena reads EVERY file in this folder.
    location = "s3://${aws_s3_bucket.data.bucket}/${local.build_prefix}"

    # These three lines say "the files are Parquet" in the wording the catalog expects.
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    # "dynamic" writes one columns block per entry in local.build_columns,
    # so 17 near-identical blocks do not have to be typed by hand.
    dynamic "columns" {
      for_each = local.build_columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }
}
