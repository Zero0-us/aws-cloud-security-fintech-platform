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
  description = "Workload environment name, such as prod or stg."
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
  description = "Enable GuardDuty in this workload account."
  type        = bool
  default     = true
}

variable "enable_security_hub" {
  description = "Enable Security Hub in this workload account."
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

# ============================================================
# VPC Peering — workload → SOC
# ============================================================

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
  description = "SOC VPC region."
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

# ============================================================
# WAF → SOC Splunk HEC 실시간 포워더
# ============================================================

variable "enable_waf_splunk_forwarder" {
  description = "WAF CloudWatch Logs → SOC Splunk HEC 실시간 포워더 Lambda 생성 여부."
  type        = bool
  default     = false
}

variable "waf_log_group_name" {
  description = "WAF CloudWatch Logs 로그 그룹 이름. 비워두면 aws-waf-logs-fin-{environment}-waf 로 자동 설정."
  type        = string
  default     = ""
}

variable "waf_splunk_forwarder_name" {
  description = "WAF → Splunk 포워더 Lambda 함수 이름. 비워두면 fin-{environment}-waf-splunk-forwarder 로 자동 설정."
  type        = string
  default     = ""
}

variable "waf_splunk_subscription_filter_name" {
  description = "WAF 포워더 구독 필터 이름. 비워두면 fin-{environment}-waf-to-splunk 으로 자동 설정."
  type        = string
  default     = ""
}

variable "waf_splunk_forwarder_vpc_id" {
  description = "Lambda ENI를 붙일 워크로드 VPC ID. VPC Peering으로 SOC Splunk private 엔드포인트에 전송할 때 필요."
  type        = string
  default     = ""

  validation {
    condition     = !var.enable_waf_splunk_forwarder || var.waf_splunk_forwarder_vpc_id != ""
    error_message = "waf_splunk_forwarder_vpc_id is required when enable_waf_splunk_forwarder is true."
  }
}

variable "waf_splunk_forwarder_subnet_ids" {
  description = "WAF → Splunk 포워더 Lambda의 private 서브넷 ID 목록."
  type        = list(string)
  default     = []

  validation {
    condition     = !var.enable_waf_splunk_forwarder || length(var.waf_splunk_forwarder_subnet_ids) > 0
    error_message = "At least one waf_splunk_forwarder_subnet_ids value is required when enable_waf_splunk_forwarder is true."
  }
}

variable "waf_splunk_hec_url" {
  description = "WAF 이벤트를 수신하는 SOC Splunk HEC 엔드포인트 URL."
  type        = string
  default     = "https://10.10.11.165:8088/services/collector/event"
}

variable "waf_splunk_hec_token" {
  description = "WAF 포워더에서 사용하는 Splunk HEC 토큰."
  type        = string
  sensitive   = true
  default     = ""

  validation {
    condition     = !var.enable_waf_splunk_forwarder || var.waf_splunk_hec_token != ""
    error_message = "waf_splunk_hec_token is required when enable_waf_splunk_forwarder is true."
  }
}

variable "waf_splunk_hec_cidr_blocks" {
  description = "포워더 Lambda 보안 그룹에서 Splunk HEC로 허용할 목적지 CIDR 목록."
  type        = list(string)
  default     = ["10.10.11.165/32"]
}

variable "waf_splunk_hec_port" {
  description = "Splunk HEC TCP 포트."
  type        = number
  default     = 8088
}

variable "waf_splunk_index" {
  description = "WAF 이벤트를 저장할 Splunk 인덱스."
  type        = string
  default     = "main"
}

variable "waf_splunk_verify_ssl" {
  description = "포워더가 Splunk HEC TLS 인증서를 검증할지 여부."
  type        = bool
  default     = false
}

variable "waf_splunk_lambda_timeout" {
  description = "WAF 포워더 Lambda 타임아웃(초)."
  type        = number
  default     = 60
}

variable "waf_splunk_lambda_memory_size" {
  description = "WAF 포워더 Lambda 메모리(MB)."
  type        = number
  default     = 256
}
