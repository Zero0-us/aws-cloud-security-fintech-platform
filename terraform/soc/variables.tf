variable "aws_profile" {
  description = "로컬 환경의 IAM 자격 증명을 특정하기 위한 AWS CLI 프로필 명칭"
  type        = string
  default     = "fintech-soc"
}

variable "organization_management_profile" {
  description = "AWS CLI profile for the AWS Organizations management account. Required when enable_aws_organizations_security_admin is true and the SOC profile is not the management account."
  type        = string
  default     = ""
}

variable "soc_account_id" {
  description = "SOC account ID to register as GuardDuty and Security Hub delegated admin. Leave empty to use the current provider account."
  type        = string
  default     = ""
}

variable "aws_region" {
  description = "AWS Region"
  type        = string
  default     = "ap-northeast-2"
}

variable "project_name" {
  description = "Project name for tagging"
  type        = string
  default     = "fintech-security-platform"
}

variable "environment" {
  description = "Environment name"
  type        = string
  default     = "audit"
}

variable "owner" {
  description = "Owner name for tagging"
  type        = string
  default     = "security-team"
}

variable "vpc_name" {
  description = "VPC name"
  type        = string
  default     = "fin-audit-vpc"
}

variable "vpc_cidr" {
  description = "CIDR block for VPC"
  type        = string
  default     = "10.10.0.0/16"
}

variable "enable_dns_support" {
  description = "Enable DNS support in VPC"
  type        = bool
  default     = true
}

variable "enable_dns_hostnames" {
  description = "Enable DNS hostnames in VPC"
  type        = bool
  default     = true
}

variable "peering_subnet_2a_cidr" {
  description = "CIDR block for peering subnet in 2a"
  type        = string
  default     = "10.10.100.0/24"
}

variable "peering_subnet_2c_cidr" {
  description = "CIDR block for peering subnet in 2c"
  type        = string
  default     = "10.10.101.0/24"
}

variable "soc_audit_log_bucket_name" {
  description = "SOC audit log archive bucket name"
  type        = string
  default     = "fin-prod-log-s3"
}

variable "stage_log_bucket_name" {
  description = "Staging log bucket name"
  type        = string
  default     = "fin-stg-log-s3"
}

variable "dev_log_bucket_name" {
  description = "Development log bucket name"
  type        = string
  default     = "fin-dev-log-s3"
}

variable "soc_athena_results_bucket_name" {
  description = "SOC Athena query results bucket name"
  type        = string
  default     = "fin-athena-result-s3"
}

variable "waf_log_bucket_name" {
  description = "Dedicated S3 bucket name for direct AWS WAF log delivery. AWS WAF requires the bucket name to start with aws-waf-logs-."
  type        = string
  default     = "aws-waf-logs-fin-prod-soc"

  validation {
    condition     = startswith(var.waf_log_bucket_name, "aws-waf-logs-")
    error_message = "AWS WAF log bucket names must start with aws-waf-logs-."
  }
}

variable "waf_log_source_regions" {
  description = "Regions allowed in AWS WAF direct S3 log delivery SourceArn conditions."
  type        = list(string)
  default     = ["ap-northeast-2", "us-east-1"]
}

# ============================================================================
# VPC Peering Variables
# ============================================================================

variable "prod_vpc_peering_connection_id" {
  description = "VPC peering connection ID from Audit/SOC VPC to Production VPC"
  type        = string
  default     = ""
}

variable "dev_vpc_peering_connection_id" {
  description = "VPC peering connection ID from Audit/SOC VPC to Development VPC"
  type        = string
  default     = ""
}

variable "stage_vpc_peering_connection_id" {
  description = "VPC peering connection ID from Audit/SOC VPC to Staging VPC"
  type        = string
  default     = ""
}

variable "prod_account_id" {
  description = "Production AWS account ID allowed to deliver logs into the SOC log archive"
  type        = string
  default     = "423401347162"
}

variable "dev_account_id" {
  description = "Development AWS account ID allowed to deliver logs into the SOC log archive"
  type        = string
  default     = ""
}

variable "stage_account_id" {
  description = "Staging AWS account ID allowed to deliver logs into the SOC log archive"
  type        = string
  default     = ""
}

variable "prod_vpc_cidr" {
  description = "Production VPC CIDR block"
  type        = string
  default     = "10.20.0.0/16"
}

variable "dev_vpc_cidr" {
  description = "Development VPC CIDR block"
  type        = string
  default     = "10.30.0.0/16"
}

variable "stage_vpc_cidr" {
  description = "Staging VPC CIDR block"
  type        = string
  default     = "10.40.0.0/16"
}

# ============================================================================
# VPC Flow Logs Variables
# ============================================================================

variable "flow_logs_retention_days" {
  description = "CloudWatch Logs retention period for VPC Flow Logs (in days)"
  type        = number
  default     = 30
}

variable "flow_logs_traffic_type" {
  description = "VPC Flow Logs traffic type (ACCEPT, REJECT, or ALL)"
  type        = string
  default     = "ALL"
}

variable "athena_database_name" {
  description = "Athena/Glue database name for SOC log analysis"
  type        = string
  default     = "fin_soc_logs"
}

variable "athena_workgroup_name" {
  description = "Athena workgroup name for SOC log analysis"
  type        = string
  default     = "fin-soc-athena-wg"
}

variable "audit_notification_email" {
  description = "Email address for SOC compliance and monthly audit notifications. Leave empty to skip email subscription."
  type        = string
  default     = ""
}

variable "monthly_audit_schedule_expression" {
  description = "EventBridge schedule expression for monthly audit report notification"
  type        = string
  default     = "cron(0 0 1 * ? *)"
}

variable "cloudwatch_export_schedule_expression" {
  description = "EventBridge schedule expression for the central CloudWatch Logs export Lambda"
  type        = string
  default     = "cron(0 18 * * ? *)"
}

variable "cloudwatch_export_role_name" {
  description = "Cross-account IAM role name that the SOC export Lambda assumes in workload accounts"
  type        = string
  default     = "fin-cloudwatch-export-role"
}

variable "cloudwatch_export_log_group_prefixes" {
  description = "CloudWatch Log Group name prefixes exported by the central SOC Lambda"
  type        = list(string)
  default = [
    "aws-waf-logs-",
    "/aws/cloudtrail/",
    "/aws/config/",
    "/aws/vpc/flowlogs/",
    "/aws/application/",
    "/aws/elasticloadbalancing/",
    "aws-waf-logs-"
  ]
}

variable "cloudwatch_export_lookback_hours" {
  description = "Number of hours exported from CloudWatch Logs on each scheduled run"
  type        = number
  default     = 24
}

variable "cloudwatch_export_max_tasks_per_account" {
  description = "Maximum CloudWatch Logs export tasks to create per account per Lambda invocation"
  type        = number
  default     = 1
}

variable "iam_users" {
  description = "SOC 계정에 생성할 IAM 유저 목록. key = 유저명, value = groups(admin|security_ops|security_auditor) + tags."
  type = map(object({
    groups = list(string)
    tags   = map(string)
  }))
  default = {}
}

# ============================================================================
# Splunk SIEM Variables
# ============================================================================

variable "enable_splunk_siem" {
  description = "Whether to create the SOC Splunk SIEM EC2 host and CloudWatch Logs forwarder."
  type        = bool
  default     = true
}

variable "splunk_image" {
  description = "Splunk Enterprise Docker image used by the SOC SIEM host."
  type        = string
  default     = "splunk/splunk:latest"
}

variable "splunk_admin_password" {
  description = "Initial Splunk admin password. Change this before production use."
  type        = string
  default     = "ChangeMe123!"
  sensitive   = true
}

variable "splunk_hec_token" {
  description = "Splunk HTTP Event Collector token used by the CloudWatch Logs forwarder Lambda."
  type        = string
  default     = "11111111-2222-3333-4444-555555555555"
  sensitive   = true
}

variable "splunk_index" {
  description = "Splunk index used for CloudWatch Logs forwarded through HEC."
  type        = string
  default     = "main"
}

variable "siem_public_egress_subnet_cidr" {
  description = "CIDR block for the public egress subnet that hosts the NAT Gateway for the private Splunk SIEM subnet."
  type        = string
  default     = "10.10.10.0/24"
}

variable "siem_private_subnet_cidr" {
  description = "CIDR block for the private subnet that hosts Splunk and the Splunk forwarder Lambda ENIs."
  type        = string
  default     = "10.10.11.0/24"
}

variable "siem_instance_type" {
  description = "EC2 instance type for the Splunk single-node deployment."
  type        = string
  default     = "t3.medium"
}

variable "siem_root_volume_size" {
  description = "Root EBS volume size in GiB for Splunk data and Docker volumes."
  type        = number
  default     = 100
}

variable "siem_key_name" {
  description = "Deprecated. SSH is disabled for SIEM hosts; use SSM Session Manager instead."
  type        = string
  default     = ""
}

variable "siem_dashboard_allowed_cidr_blocks" {
  description = "Private, VPN, or peered CIDR blocks allowed to access Splunk Web on TCP/8000."
  type        = list(string)
  default     = ["10.0.0.0/8"]
}

variable "siem_cloudwatch_log_groups" {
  description = "Existing centralized SOC CloudWatch Log Group names to forward into Splunk. These must be exact log group names, not prefixes."
  type        = list(string)
  default     = []
}

variable "enable_splunk_s3_log_forwarding" {
  description = "Whether to forward S3-only log objects from SOC log buckets into Splunk through an S3 ObjectCreated Lambda."
  type        = bool
  default     = true
}

variable "splunk_s3_forwarder_max_events_per_object" {
  description = "Maximum number of Splunk events emitted from one S3 object to avoid runaway ingestion."
  type        = number
  default     = 5000
}

variable "splunk_license_group" {
  description = "Splunk license group to activate. Free gives the 500MB/day self-managed license mode."
  type        = string
  default     = "Free"
}

variable "splunk_tls_certificate_pem" {
  description = "PKI-issued PEM certificate for Splunk Web and HEC. Leave empty to keep Splunk's generated certificate."
  type        = string
  default     = ""
  sensitive   = true
}

variable "splunk_tls_private_key_pem" {
  description = "Private key for splunk_tls_certificate_pem."
  type        = string
  default     = ""
  sensitive   = true
}

variable "splunk_tls_ca_pem" {
  description = "Optional CA chain for the PKI-issued Splunk certificate."
  type        = string
  default     = ""
  sensitive   = true
}

variable "splunk_snapshot_time_utc" {
  description = "UTC time for daily Splunk EBS snapshots in HH:MM format."
  type        = string
  default     = "18:00"
}

variable "splunk_snapshot_retention_count" {
  description = "Number of daily Splunk EBS snapshots retained by DLM."
  type        = number
  default     = 7
}

variable "enable_guardduty" {
  description = "Whether to enable GuardDuty in the SOC account."
  type        = bool
  default     = true
}

variable "enable_aws_organizations_security_admin" {
  description = "Whether to use AWS Organizations delegated admin for GuardDuty and Security Hub instead of manual member invitations."
  type        = bool
  default     = true
}

variable "guardduty_finding_publishing_frequency" {
  description = "GuardDuty finding publishing frequency."
  type        = string
  default     = "FIFTEEN_MINUTES"
}

variable "guardduty_disable_email_notification" {
  description = "Whether GuardDuty member invitation emails should be suppressed."
  type        = bool
  default     = false
}

variable "prod_security_email" {
  description = "Security contact email for the prod GuardDuty member account invitation."
  type        = string
  default     = ""
}

variable "dev_security_email" {
  description = "Security contact email for the dev GuardDuty member account invitation."
  type        = string
  default     = ""
}

variable "stage_security_email" {
  description = "Security contact email for the stg GuardDuty member account invitation."
  type        = string
  default     = ""
}

variable "enable_security_hub" {
  description = "Whether to enable Security Hub in the SOC account and forward imported findings to Splunk."
  type        = bool
  default     = true
}

variable "securityhub_finding_aggregator_linking_mode" {
  description = "Security Hub finding aggregator linking mode for cross-region finding aggregation."
  type        = string
  default     = "ALL_REGIONS"
}

variable "securityhub_auto_enable_standards" {
  description = "Security Hub standards behavior for organization member accounts."
  type        = string
  default     = "DEFAULT"
}

variable "guardduty_auto_enable_organization_members" {
  description = "GuardDuty organization auto-enable behavior for organization members."
  type        = string
  default     = "ALL"
}
