output "account_id" {
  description = "Workload account ID."
  value       = data.aws_caller_identity.current.account_id
}

output "guardduty_detector_id" {
  description = "GuardDuty detector ID in this workload account."
  value       = var.enable_guardduty ? aws_guardduty_detector.this[0].id : null
}

output "securityhub_enabled" {
  description = "Whether Security Hub is enabled by this baseline."
  value       = var.enable_security_hub
}

output "cloudtrail_name" {
  description = "Workload CloudTrail name."
  value       = var.enable_cloudtrail ? aws_cloudtrail.this[0].name : null
}

output "cloudtrail_log_group_name" {
  description = "Local CloudWatch Log Group receiving CloudTrail events."
  value       = var.enable_cloudtrail ? aws_cloudwatch_log_group.cloudtrail[0].name : null
}

output "vpc_flow_log_group_name" {
  description = "Local CloudWatch Log Group receiving VPC Flow Logs."
  value       = var.enable_vpc_flow_logs && length(var.vpc_ids) > 0 ? aws_cloudwatch_log_group.vpc_flow_logs[0].name : null
}

output "central_log_bucket_name" {
  description = "SOC central S3 bucket used by this workload baseline."
  value       = var.central_log_bucket_name
}

output "soc_vpc_peering_connection_ids" {
  description = "VPC peering connection IDs requested from workload VPCs to the SOC VPC."
  value = {
    for vpc_id, peering in aws_vpc_peering_connection.soc : vpc_id => peering.id
  }
}

output "soc_vpc_peering_connection_statuses" {
  description = "Current VPC peering connection statuses for workload-to-SOC peering."
  value = {
    for vpc_id, peering in aws_vpc_peering_connection.soc : vpc_id => peering.accept_status
  }
}

output "prod_waf_splunk_forwarder_function_name" {
  description = "Production WAF to Splunk forwarder Lambda function name."
  value       = var.enable_prod_waf_splunk_forwarder ? aws_lambda_function.prod_waf_splunk_forwarder[0].function_name : null
}

output "prod_waf_splunk_subscription_filter_name" {
  description = "CloudWatch Logs subscription filter forwarding production WAF events to Splunk."
  value       = var.enable_prod_waf_splunk_forwarder ? aws_cloudwatch_log_subscription_filter.prod_waf_to_splunk[0].name : null
}
