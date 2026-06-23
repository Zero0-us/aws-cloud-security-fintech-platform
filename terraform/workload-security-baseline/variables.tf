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

variable "enable_soc_vpc_peering" {
  description = "Create VPC peering requests from each workload VPC to the SOC VPC."
  type        = bool
  default     = false
}

variable "soc_vpc_id" {
  description = "SOC VPC ID to peer with workload VPCs."
  type        = string
  default     = ""
}

variable "soc_vpc_region" {
  description = "SOC VPC region. Defaults to the workload region."
  type        = string
  default     = "ap-northeast-2"
}

variable "soc_vpc_cidr" {
  description = "SOC VPC CIDR block routed from workload route tables through VPC peering."
  type        = string
  default     = "10.10.0.0/16"
}

variable "soc_vpc_peering_route_table_map" {
  description = "Map of workload route table IDs to workload VPC IDs. Each route table receives a route to soc_vpc_cidr through that VPC's peering connection."
  type        = map(string)
  default     = {}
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

variable "enable_prod_waf_splunk_forwarder" {
  description = "Create the production WAF CloudWatch Logs to SOC Splunk HEC forwarder Lambda."
  type        = bool
  default     = false
}

variable "prod_waf_log_group_name" {
  description = "Existing production AWS WAF CloudWatch Logs log group name."
  type        = string
  default     = "aws-waf-logs-fin-prod-waf"
}

variable "prod_waf_splunk_forwarder_name" {
  description = "Lambda function name for production WAF to Splunk forwarding."
  type        = string
  default     = "fin-prod-waf-splunk-forwarder"
}

variable "prod_waf_splunk_subscription_filter_name" {
  description = "CloudWatch Logs subscription filter name for production WAF forwarding."
  type        = string
  default     = "fin-prod-waf-to-splunk"
}

variable "prod_waf_splunk_forwarder_vpc_id" {
  description = "Production VPC ID where the Lambda ENI is attached. Required when forwarding to a private SOC Splunk endpoint through peering."
  type        = string
  default     = ""

  validation {
    condition     = !var.enable_prod_waf_splunk_forwarder || var.prod_waf_splunk_forwarder_vpc_id != ""
    error_message = "prod_waf_splunk_forwarder_vpc_id is required when enable_prod_waf_splunk_forwarder is true."
  }
}

variable "prod_waf_splunk_forwarder_subnet_ids" {
  description = "Private production subnet IDs for the WAF to Splunk forwarder Lambda."
  type        = list(string)
  default     = []

  validation {
    condition     = !var.enable_prod_waf_splunk_forwarder || length(var.prod_waf_splunk_forwarder_subnet_ids) > 0
    error_message = "At least one prod_waf_splunk_forwarder_subnet_ids value is required when enable_prod_waf_splunk_forwarder is true."
  }
}

variable "prod_waf_splunk_hec_url" {
  description = "SOC Splunk HEC endpoint that receives production WAF events."
  type        = string
  default     = "https://10.10.11.165:8088/services/collector/event"
}

variable "prod_waf_splunk_hec_token" {
  description = "Splunk HEC token used by the production WAF forwarder."
  type        = string
  sensitive   = true
  default     = ""

  validation {
    condition     = !var.enable_prod_waf_splunk_forwarder || var.prod_waf_splunk_hec_token != ""
    error_message = "prod_waf_splunk_hec_token is required when enable_prod_waf_splunk_forwarder is true."
  }
}

variable "prod_waf_splunk_hec_cidr_blocks" {
  description = "Destination CIDR blocks allowed from the forwarder Lambda security group to Splunk HEC."
  type        = list(string)
  default     = ["10.10.11.165/32"]
}

variable "prod_waf_splunk_hec_port" {
  description = "Splunk HEC TCP port."
  type        = number
  default     = 8088
}

variable "prod_waf_splunk_index" {
  description = "Splunk index for production WAF events."
  type        = string
  default     = "main"
}

variable "prod_waf_splunk_verify_ssl" {
  description = "Whether the forwarder verifies Splunk HEC TLS certificates."
  type        = bool
  default     = false
}

variable "prod_waf_splunk_lambda_timeout" {
  description = "Timeout seconds for the production WAF forwarder Lambda."
  type        = number
  default     = 60
}

variable "prod_waf_splunk_lambda_memory_size" {
  description = "Memory size for the production WAF forwarder Lambda."
  type        = number
  default     = 256
}
