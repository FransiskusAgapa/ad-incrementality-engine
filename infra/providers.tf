# providers.tf
# Job of this file: tell Terraform WHICH tools it needs and HOW to reach AWS.
# Nothing in this file creates an AWS resource.

terraform {
  # The Terraform program itself must be at least this version.
  required_version = ">= 1.9.0"

  required_providers {
    # A "provider" is the plugin that knows how to talk to one platform.
    # This one talks to AWS. It is downloaded by `terraform init`.
    aws = {
      source = "hashicorp/aws"
      # "~> 6.0" means any 6.x release, never 7. A new major version can change how
      # resources behave, so it should arrive by choice, not by surprise.
      version = "~> 6.0"
    }
    # Builds a zip file from local files. Used to package the API function's code.
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4"
    }
    # Generates random values. Used for the API's shared secret, so no secret is ever typed or committed.
    random = {
      source  = "hashicorp/random"
      version = ">= 3.5"
    }
  }
}

provider "aws" {
  # Which saved login to use, and which region resources land in.
  profile = var.aws_profile
  region  = var.aws_region

  # SAFETY WALL: Terraform refuses to do anything unless the login
  # lands in exactly this account. A wrong profile cannot touch any other account.
  allowed_account_ids = [var.portfolio_account_id]

  # TAG EVERYTHING: written once here, stamped on every resource
  # this project creates. Nothing can be forgotten.
  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      Owner       = var.owner
      ManagedBy   = "terraform"
      CostCenter  = "portfolio"
    }
  }
}
