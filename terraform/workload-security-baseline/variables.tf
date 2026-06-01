variable "aws_profile" {
  description = "AWS CLI profile for the workload account."
  type        = string
}

variable "aws_region" {
  description = "AWS region."
  type        = string
  default     = "ap-northeast-2"
}

variable "project_name" {
  description = "Project name for tagging."
  type        = string
  default     = "fintech-security-platform"
}

variable "environment" {
  description = "Workload environment name, such as prod, stg, or dev."
  type        = string
}

variable "owner" {
  description = "Owner name for tagging."
  type        = string
  default     = "security-team"
}

variable "soc_account_id" {
  description = "SOC account ID. Used for trust and documentation outputs."
  type        = string
}

variable "central_log_bucket_name" {
  description = "SOC S3 bucket name where this workload account delivers CloudTrail, Config, and VPC Flow Logs."
  type        = string
}

variable "central_log_bucket_prefix" {
  description = "Prefix inside the SOC central log bucket for this account."
  type        = string
  default     = "AWSLogs"
}

variable "enable_guardduty" {
  description = "Enable GuardDuty in this workload account. Organization delegated admin may also auto-enable it."
  type        = bool
  default     = true
}

variable "enable_security_hub" {
  description = "Enable Security Hub in this workload account. Organization delegated admin may also auto-enable it."
  type        = bool
  default     = true
}

variable "enable_security_hub_standards" {
  description = "Enable default Security Hub standards in this workload account."
  type        = bool
  default     = true
}

variable "enable_aws_config" {
  description = "Enable AWS Config recorder and delivery channel."
  type        = bool
  default     = true
}

variable "enable_cloudtrail" {
  description = "Enable account-level multi-region CloudTrail delivery to the SOC S3 bucket and local CloudWatch Logs."
  type        = bool
  default     = true
}

variable "enable_vpc_flow_logs" {
  description = "Enable VPC Flow Logs for vpc_ids."
  type        = bool
  default     = true
}

variable "vpc_ids" {
  description = "Existing VPC IDs in this workload account to attach VPC Flow Logs to."
  type        = list(string)
  default     = []
}

variable "cloudwatch_log_retention_days" {
  description = "Retention days for local workload CloudWatch log groups."
  type        = number
  default     = 30
}

variable "vpc_flow_logs_traffic_type" {
  description = "VPC Flow Logs traffic type."
  type        = string
  default     = "ALL"
}

variable "cloudtrail_log_group_name" {
  description = "Local CloudWatch Log Group for CloudTrail."
  type        = string
  default     = ""
}

variable "vpc_flow_log_group_name" {
  description = "Local CloudWatch Log Group for VPC Flow Logs."
  type        = string
  default     = ""
}

variable "config_delivery_frequency" {
  description = "AWS Config snapshot delivery frequency."
  type        = string
  default     = "TwentyFour_Hours"
}
