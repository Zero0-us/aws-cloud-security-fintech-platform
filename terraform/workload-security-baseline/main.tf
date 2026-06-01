data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

locals {
  account_id                = data.aws_caller_identity.current.account_id
  normalized_bucket_prefix  = trim(var.central_log_bucket_prefix, "/")
  cloudtrail_log_group_name = var.cloudtrail_log_group_name != "" ? var.cloudtrail_log_group_name : "/aws/cloudtrail/${var.environment}"
  vpc_flow_log_group_name   = var.vpc_flow_log_group_name != "" ? var.vpc_flow_log_group_name : "/aws/vpc/flowlogs/${var.environment}"
}

# ============================================================================
# GuardDuty / Security Hub
# ============================================================================

resource "aws_guardduty_detector" "this" {
  count  = var.enable_guardduty ? 1 : 0
  enable = true

  finding_publishing_frequency = "FIFTEEN_MINUTES"

  tags = {
    Name = "fin-${var.environment}-guardduty"
  }
}

resource "aws_securityhub_account" "this" {
  count                    = var.enable_security_hub ? 1 : 0
  enable_default_standards = var.enable_security_hub_standards
}

# ============================================================================
# AWS Config
# ============================================================================

resource "aws_iam_role" "config" {
  count       = var.enable_aws_config ? 1 : 0
  name_prefix = "fin-${var.environment}-aws-config-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "config.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "fin-${var.environment}-aws-config-role"
  }
}

resource "aws_iam_role_policy_attachment" "config" {
  count      = var.enable_aws_config ? 1 : 0
  role       = aws_iam_role.config[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWS_ConfigRole"
}

resource "aws_config_configuration_recorder" "this" {
  count    = var.enable_aws_config ? 1 : 0
  name     = "fin-${var.environment}-config-recorder"
  role_arn = aws_iam_role.config[0].arn

  recording_group {
    all_supported                 = true
    include_global_resource_types = true
  }
}

resource "aws_config_delivery_channel" "this" {
  count          = var.enable_aws_config ? 1 : 0
  name           = "fin-${var.environment}-config-channel"
  s3_bucket_name = var.central_log_bucket_name
  s3_key_prefix  = "${local.normalized_bucket_prefix}/${local.account_id}/Config"

  snapshot_delivery_properties {
    delivery_frequency = var.config_delivery_frequency
  }

  depends_on = [
    aws_config_configuration_recorder.this
  ]
}

resource "aws_config_configuration_recorder_status" "this" {
  count      = var.enable_aws_config ? 1 : 0
  name       = aws_config_configuration_recorder.this[0].name
  is_enabled = true

  depends_on = [
    aws_config_delivery_channel.this
  ]
}

# ============================================================================
# CloudTrail
# ============================================================================

resource "aws_cloudwatch_log_group" "cloudtrail" {
  count             = var.enable_cloudtrail ? 1 : 0
  name              = local.cloudtrail_log_group_name
  retention_in_days = var.cloudwatch_log_retention_days

  tags = {
    Name = "fin-${var.environment}-cloudtrail"
  }
}

resource "aws_iam_role" "cloudtrail_cloudwatch" {
  count       = var.enable_cloudtrail ? 1 : 0
  name_prefix = "fin-${var.environment}-cloudtrail-cw-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "cloudtrail.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "cloudtrail_cloudwatch" {
  count       = var.enable_cloudtrail ? 1 : 0
  name_prefix = "fin-${var.environment}-cloudtrail-cw-"
  role        = aws_iam_role.cloudtrail_cloudwatch[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "${aws_cloudwatch_log_group.cloudtrail[0].arn}:log-stream:*"
      }
    ]
  })
}

resource "aws_cloudtrail" "this" {
  count                         = var.enable_cloudtrail ? 1 : 0
  name                          = "fin-${var.environment}-cloudtrail"
  s3_bucket_name                = var.central_log_bucket_name
  s3_key_prefix                 = "${local.normalized_bucket_prefix}/${local.account_id}/CloudTrail"
  include_global_service_events = true
  is_multi_region_trail         = true
  enable_log_file_validation    = true
  cloud_watch_logs_group_arn    = "${aws_cloudwatch_log_group.cloudtrail[0].arn}:*"
  cloud_watch_logs_role_arn     = aws_iam_role.cloudtrail_cloudwatch[0].arn

  depends_on = [
    aws_iam_role_policy.cloudtrail_cloudwatch
  ]

  tags = {
    Name = "fin-${var.environment}-cloudtrail"
  }
}

# ============================================================================
# VPC Flow Logs
# ============================================================================

resource "aws_cloudwatch_log_group" "vpc_flow_logs" {
  count             = var.enable_vpc_flow_logs && length(var.vpc_ids) > 0 ? 1 : 0
  name              = local.vpc_flow_log_group_name
  retention_in_days = var.cloudwatch_log_retention_days

  tags = {
    Name = "fin-${var.environment}-vpc-flow-logs"
  }
}

resource "aws_iam_role" "vpc_flow_logs" {
  count       = var.enable_vpc_flow_logs && length(var.vpc_ids) > 0 ? 1 : 0
  name_prefix = "fin-${var.environment}-vpc-flow-logs-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "vpc-flow-logs.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "vpc_flow_logs" {
  count       = var.enable_vpc_flow_logs && length(var.vpc_ids) > 0 ? 1 : 0
  name_prefix = "fin-${var.environment}-vpc-flow-logs-"
  role        = aws_iam_role.vpc_flow_logs[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogGroups",
          "logs:DescribeLogStreams"
        ]
        Resource = "${aws_cloudwatch_log_group.vpc_flow_logs[0].arn}:*"
      }
    ]
  })
}

resource "aws_flow_log" "vpc_cloudwatch" {
  for_each             = var.enable_vpc_flow_logs ? toset(var.vpc_ids) : []
  log_destination_type = "cloud-watch-logs"
  log_destination      = aws_cloudwatch_log_group.vpc_flow_logs[0].arn
  iam_role_arn         = aws_iam_role.vpc_flow_logs[0].arn
  traffic_type         = var.vpc_flow_logs_traffic_type
  vpc_id               = each.value

  depends_on = [
    aws_iam_role_policy.vpc_flow_logs
  ]

  tags = {
    Name = "fin-${var.environment}-${each.value}-flowlogs-cw"
  }
}

resource "aws_flow_log" "vpc_s3" {
  for_each             = var.enable_vpc_flow_logs ? toset(var.vpc_ids) : []
  log_destination_type = "s3"
  log_destination      = "arn:aws:s3:::${var.central_log_bucket_name}/${local.normalized_bucket_prefix}/${local.account_id}/vpc-flow-logs/"
  traffic_type         = var.vpc_flow_logs_traffic_type
  vpc_id               = each.value

  tags = {
    Name = "fin-${var.environment}-${each.value}-flowlogs-s3"
  }
}
