# variables.tf
# Job of this file: declare every setting the project can be given.
# A variable is a named input. Declaring it here says "this input exists".
# Its VALUE comes from a default below, or from terraform.tfvars.

variable "aws_profile" {
  description = "Saved AWS CLI login that Terraform uses."
  type        = string
  default     = "portfolio"
}

variable "aws_region" {
  description = "Region every resource is created in."
  type        = string
  default     = "us-west-2"
}

variable "portfolio_account_id" {
  description = "The only AWS account this project may touch. Value lives in terraform.tfvars (not in git)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.portfolio_account_id))
    error_message = "portfolio_account_id must be exactly 12 digits."
  }
}

variable "project" {
  description = "Full project name. Used in the Project tag."
  type        = string
  default     = "ad-incrementality-engine"
}

variable "project_code" {
  description = "Short code placed at the start of every resource name."
  type        = string
  default     = "aie"
}

variable "environment" {
  description = "Which stage this is. Used in the Environment tag."
  type        = string
  default     = "dev"
}

variable "owner" {
  description = "Who is responsible. Used in the Owner tag."
  type        = string
  default     = "frans"
}

variable "alert_email" {
  description = "Where budget alarm emails are sent. Used by budget.tf. Value lives in terraform.tfvars (not in git)."
  type        = string
}

variable "athena_scan_limit_bytes" {
  description = "Athena cancels any query that scans more than this many bytes. 1073741824 bytes = 1 gigabyte."
  type        = number
  default     = 1073741824
}

variable "log_retention_days" {
  description = "Job logs are deleted after this many days, so log storage never piles up."
  type        = number
  default     = 7
}

variable "memo_writer" {
  description = "Who words the plan memo. template = fixed sentences filled by code (free). bedrock = a small model, switched on once the account may call one."
  type        = string
  default     = "template"

  validation {
    condition     = contains(["template", "bedrock"], var.memo_writer)
    error_message = "memo_writer must be template or bedrock."
  }
}

variable "api_rate_limit" {
  description = "Requests per second the API lets through. Extra requests get a 429. This caps what a stranger could cost."
  type        = number
  default     = 2
}

variable "api_burst_limit" {
  description = "How many requests may arrive in one short burst before the rate limit applies."
  type        = number
  default     = 5
}

variable "metric_namespace" {
  description = "The folder in CloudWatch that holds this project's own numbers (the fallback count and the drift score)."
  type        = string
  default     = "AIE"
}

variable "memo_fallback_alarm_count" {
  description = "How many rejected model notes in five minutes ring the alarm. One is the safety net working. Several means the writer needs attention."
  type        = number
  default     = 3
}

variable "drift_alarm_threshold" {
  description = "Drift score (PSI) of the worst feature above which the drift alarm rings. A common reading: under 0.10 stable, above 0.25 shifted."
  type        = number
  default     = 0.25
}
