# variables.tf (account baseline)
# Job of this file: declare every setting this folder accepts.

variable "aws_profile" {
  description = "Saved AWS CLI login that Terraform uses."
  type        = string
  default     = "portfolio"
}

variable "aws_region" {
  description = "Region for anything regional in this folder."
  type        = string
  default     = "us-west-2"
}

variable "portfolio_account_id" {
  description = "The only AWS account this folder may touch. Value lives in terraform.tfvars (not in git)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.portfolio_account_id))
    error_message = "portfolio_account_id must be exactly 12 digits."
  }
}

variable "owner" {
  description = "Who is responsible. Used in the Owner tag."
  type        = string
  default     = "frans"
}

variable "alert_email" {
  description = "Where budget alarm emails are sent. Value lives in terraform.tfvars (not in git)."
  type        = string
}

variable "first_alert_usd" {
  description = "Early warning: email when actual spend this month passes this many dollars."
  type        = number
  default     = 1
}

variable "monthly_limit_usd" {
  description = "The monthly budget for the whole portfolio account, in dollars."
  type        = number
  default     = 5
}
