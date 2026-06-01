output "s3_vpc_endpoint_id" {
  description = "S3 VPC Endpoint ID"
  value       = aws_vpc_endpoint.s3.id
}

output "waf_log_bucket_name" {
  description = "Dedicated SOC bucket prepared for direct AWS WAF S3 log delivery"
  value       = aws_s3_bucket.waf_log_bucket.id
}

output "waf_log_bucket_arn" {
  description = "ARN to use as the AWS WAF logging destination in workload accounts"
  value       = aws_s3_bucket.waf_log_bucket.arn
}

output "prod_cloudwatch_export_bucket_name" {
  description = "SOC bucket used by CloudWatch Logs export tasks for production log groups"
  value       = aws_s3_bucket.soc_audit_log_bucket.id
}

output "splunk_siem_instance_id" {
  description = "Splunk SIEM EC2 instance ID"
  value       = var.enable_splunk_siem ? aws_instance.splunk_siem[0].id : null
}

output "splunk_siem_private_ip" {
  description = "Private IPv4 address for the Splunk SIEM EC2 instance"
  value       = var.enable_splunk_siem ? aws_instance.splunk_siem[0].private_ip : null
}

output "splunk_web_url_via_ssm" {
  description = "Local Splunk Web URL after starting the SSM port forwarding session"
  value       = var.enable_splunk_siem ? "https://localhost:8000" : null
}

output "splunk_hec_url" {
  description = "Splunk HTTP Event Collector URL used by the CloudWatch Logs forwarder"
  value       = var.enable_splunk_siem ? "https://${aws_instance.splunk_siem[0].private_ip}:8088/services/collector/event" : null
}

output "splunk_siem_cloudwatch_log_groups" {
  description = "CloudWatch Log Groups configured for Splunk forwarding"
  value       = local.siem_cloudwatch_log_groups
}

output "splunk_s3_forwarder_function_name" {
  description = "Lambda function that forwards S3-only log objects to Splunk HEC"
  value       = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? aws_lambda_function.splunk_s3_forwarder[0].function_name : null
}

output "splunk_siem_ssm_start_session_command" {
  description = "AWS CLI command for SSM access to the Splunk SIEM host"
  value       = var.enable_splunk_siem ? "aws ssm start-session --target ${aws_instance.splunk_siem[0].id} --region ${var.aws_region} --profile ${var.aws_profile}" : null
}

output "splunk_web_ssm_port_forward_command" {
  description = "AWS CLI command to open Splunk Web locally through SSM Session Manager"
  value       = var.enable_splunk_siem ? "aws ssm start-session --target ${aws_instance.splunk_siem[0].id} --region ${var.aws_region} --profile ${var.aws_profile} --document-name AWS-StartPortForwardingSession --parameters '{\"portNumber\":[\"8000\"],\"localPortNumber\":[\"8000\"]}'" : null
}
