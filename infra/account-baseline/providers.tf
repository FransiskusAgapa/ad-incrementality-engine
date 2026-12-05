# providers.tf (account baseline)
# Job of this file: tell Terraform which tools it needs and how to reach AWS.
# This folder holds things that belong to the WHOLE portfolio account,
# not to one project. It has its own Terraform state, so tearing down
# a project can never remove the account's safety alarms.

terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
  }
}

provider "aws" {
  profile = var.aws_profile
  region  = var.aws_region

  # SAFETY WALL: refuse to run in any account except the portfolio account.
  allowed_account_ids = [var.portfolio_account_id]

  default_tags {
    tags = {
      Project     = "portfolio-account-baseline"
      Environment = "shared"
      Owner       = var.owner
      ManagedBy   = "terraform"
      CostCenter  = "portfolio"
    }
  }
}
