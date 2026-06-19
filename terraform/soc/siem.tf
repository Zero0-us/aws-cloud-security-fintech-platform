# ============================================================================
# Splunk SIEM
# ============================================================================

locals {
  siem_cloudwatch_log_groups = distinct(compact(concat(
    [aws_cloudwatch_log_group.vpc_flow_logs.name],
    var.siem_cloudwatch_log_groups
  )))

  guardduty_member_accounts = {
    for account in [
      {
        name       = "prod"
        account_id = var.prod_account_id
        email      = var.prod_security_email
      },
      {
        name       = "dev"
        account_id = var.dev_account_id
        email      = var.dev_security_email
      },
      {
        name       = "stg"
        account_id = var.stage_account_id
        email      = var.stage_security_email
      }
    ] : account.name => account if account.account_id != "" && account.email != ""
  }

  soc_security_admin_account_id = var.soc_account_id != "" ? var.soc_account_id : data.aws_caller_identity.current.account_id
  use_invitation_security_admin = !var.enable_aws_organizations_security_admin

  splunk_s3_log_buckets = {
    prod = {
      bucket = aws_s3_bucket.soc_audit_log_bucket.id
      arn    = aws_s3_bucket.soc_audit_log_bucket.arn
      prefix = null
    }
    stage = {
      bucket = aws_s3_bucket.stage_log_bucket.id
      arn    = aws_s3_bucket.stage_log_bucket.arn
      prefix = null
    }
    dev = {
      bucket = aws_s3_bucket.dev_log_bucket.id
      arn    = aws_s3_bucket.dev_log_bucket.arn
      prefix = null
    }
    soc = {
      bucket = aws_s3_bucket.soc_athena_results_bucket.id
      arn    = aws_s3_bucket.soc_athena_results_bucket.arn
      prefix = "soc-logs/"
    }
    waf = {
      bucket = aws_s3_bucket.waf_log_bucket.id
      arn    = aws_s3_bucket.waf_log_bucket.arn
      prefix = null
    }
  }
}

data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_kms_key" "splunk_ebs" {
  count                   = var.enable_splunk_siem ? 1 : 0
  description             = "KMS key for Splunk SIEM EBS volumes and snapshots"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  tags = {
    Name = "fin-soc-splunk-ebs-kms"
  }
}

resource "aws_kms_alias" "splunk_ebs" {
  count         = var.enable_splunk_siem ? 1 : 0
  name          = "alias/fin-soc-splunk-ebs"
  target_key_id = aws_kms_key.splunk_ebs[0].key_id
}

resource "aws_internet_gateway" "siem" {
  count  = var.enable_splunk_siem ? 1 : 0
  vpc_id = aws_vpc.audit_vpc.id

  tags = {
    Name = "fin-soc-siem-igw"
  }
}

resource "aws_subnet" "siem_public_egress" {
  count                   = var.enable_splunk_siem ? 1 : 0
  vpc_id                  = aws_vpc.audit_vpc.id
  cidr_block              = var.siem_public_egress_subnet_cidr
  availability_zone       = "${var.aws_region}a"
  map_public_ip_on_launch = true

  tags = {
    Name = "fin-soc-siem-public-egress-subnet"
  }
}

resource "aws_subnet" "siem_private" {
  count                   = var.enable_splunk_siem ? 1 : 0
  vpc_id                  = aws_vpc.audit_vpc.id
  cidr_block              = var.siem_private_subnet_cidr
  availability_zone       = "${var.aws_region}a"
  map_public_ip_on_launch = false

  tags = {
    Name = "fin-soc-siem-private-subnet"
  }
}

resource "aws_route_table" "siem_public_egress" {
  count  = var.enable_splunk_siem ? 1 : 0
  vpc_id = aws_vpc.audit_vpc.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.siem[0].id
  }

  tags = {
    Name = "fin-soc-siem-public-egress-rt"
  }
}

resource "aws_route_table_association" "siem_public_egress" {
  count          = var.enable_splunk_siem ? 1 : 0
  subnet_id      = aws_subnet.siem_public_egress[0].id
  route_table_id = aws_route_table.siem_public_egress[0].id
}

resource "aws_eip" "siem_nat" {
  count  = var.enable_splunk_siem ? 1 : 0
  domain = "vpc"

  depends_on = [
    aws_internet_gateway.siem
  ]

  tags = {
    Name = "fin-soc-siem-nat-eip"
  }
}

resource "aws_nat_gateway" "siem" {
  count         = var.enable_splunk_siem ? 1 : 0
  allocation_id = aws_eip.siem_nat[0].id
  subnet_id     = aws_subnet.siem_public_egress[0].id

  depends_on = [
    aws_route_table_association.siem_public_egress
  ]

  tags = {
    Name = "fin-soc-siem-nat"
  }
}

resource "aws_route_table" "siem_private" {
  count  = var.enable_splunk_siem ? 1 : 0
  vpc_id = aws_vpc.audit_vpc.id

  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.siem[0].id
  }

  dynamic "route" {
    for_each = local.peering_routes

    content {
      cidr_block                = route.value.cidr_block
      vpc_peering_connection_id = route.value.vpc_peering_connection_id
    }
  }

  tags = {
    Name = "fin-soc-siem-private-rt"
  }

  lifecycle {
    ignore_changes = [route]
  }
}

resource "aws_route_table_association" "siem_private" {
  count          = var.enable_splunk_siem ? 1 : 0
  subnet_id      = aws_subnet.siem_private[0].id
  route_table_id = aws_route_table.siem_private[0].id
}

resource "aws_security_group" "splunk_siem" {
  count       = var.enable_splunk_siem ? 1 : 0
  name        = "fin-soc-splunk-siem-sg"
  description = "Splunk Web and HEC access without SSH"
  vpc_id      = aws_vpc.audit_vpc.id

  dynamic "ingress" {
    for_each = length(var.siem_dashboard_allowed_cidr_blocks) > 0 ? [1] : []

    content {
      description = "Splunk Web from private/VPN/peered networks"
      from_port   = 8000
      to_port     = 8000
      protocol    = "tcp"
      cidr_blocks = var.siem_dashboard_allowed_cidr_blocks
    }
  }

  egress {
    description = "Outbound internet access for Splunk image pulls, AWS APIs, and updates"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "fin-soc-splunk-siem-sg"
  }

  lifecycle {
    ignore_changes = [ingress]
  }
}

resource "aws_security_group" "splunk_forwarder_lambda" {
  count       = var.enable_splunk_siem ? 1 : 0
  name        = "fin-soc-splunk-forwarder-lambda-sg"
  description = "CloudWatch/EventBridge to Splunk HEC forwarder"
  vpc_id      = aws_vpc.audit_vpc.id

  egress {
    description = "AWS APIs through NAT"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "fin-soc-splunk-forwarder-lambda-sg"
  }

  lifecycle {
    ignore_changes = [egress]
  }
}

resource "aws_security_group_rule" "splunk_hec_from_forwarder_lambda" {
  count                    = var.enable_splunk_siem ? 1 : 0
  type                     = "ingress"
  description              = "Splunk HEC from forwarder Lambda"
  from_port                = 8088
  to_port                  = 8088
  protocol                 = "tcp"
  security_group_id        = aws_security_group.splunk_siem[0].id
  source_security_group_id = aws_security_group.splunk_forwarder_lambda[0].id
}

resource "aws_security_group_rule" "splunk_forwarder_lambda_to_hec" {
  count                    = var.enable_splunk_siem ? 1 : 0
  type                     = "egress"
  description              = "Splunk HEC"
  from_port                = 8088
  to_port                  = 8088
  protocol                 = "tcp"
  security_group_id        = aws_security_group.splunk_forwarder_lambda[0].id
  source_security_group_id = aws_security_group.splunk_siem[0].id
}

resource "aws_iam_role" "splunk_siem" {
  count       = var.enable_splunk_siem ? 1 : 0
  name_prefix = "splunk-siem-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "ec2.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "splunk-siem-instance-role"
  }
}

resource "aws_iam_role_policy_attachment" "splunk_siem_ssm" {
  count      = var.enable_splunk_siem ? 1 : 0
  role       = aws_iam_role.splunk_siem[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "splunk_siem" {
  count       = var.enable_splunk_siem ? 1 : 0
  name_prefix = "splunk-siem-"
  role        = aws_iam_role.splunk_siem[0].name
}

resource "aws_instance" "splunk_siem" {
  count                       = var.enable_splunk_siem ? 1 : 0
  ami                         = data.aws_ami.amazon_linux_2023.id
  instance_type               = var.siem_instance_type
  subnet_id                   = aws_subnet.siem_private[0].id
  vpc_security_group_ids      = [aws_security_group.splunk_siem[0].id]
  associate_public_ip_address = false
  iam_instance_profile        = aws_iam_instance_profile.splunk_siem[0].name
  user_data_replace_on_change = true

  root_block_device {
    volume_size           = var.siem_root_volume_size
    volume_type           = "gp3"
    encrypted             = true
    kms_key_id            = aws_kms_key.splunk_ebs[0].arn
    delete_on_termination = true
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  user_data = templatefile("${path.module}/templates/splunk_user_data.sh.tftpl", {
    splunk_image           = var.splunk_image
    splunk_password        = var.splunk_admin_password
    splunk_hec_token       = var.splunk_hec_token
    splunk_license_group   = var.splunk_license_group
    splunk_tls_certificate = var.splunk_tls_certificate_pem
    splunk_tls_private_key = var.splunk_tls_private_key_pem
    splunk_tls_ca          = var.splunk_tls_ca_pem
  })

  depends_on = [
    aws_iam_role_policy_attachment.splunk_siem_ssm,
    aws_route_table_association.siem_private
  ]

  tags = {
    Name        = "fin-soc-splunk-siem"
    Backup      = "daily"
    SIEMTool    = "Splunk"
    AccessModel = "SSM"
  }

  lifecycle {
    ignore_changes = [
      ami,
      user_data,
      root_block_device,
      metadata_options,
    ]
  }
}

resource "aws_cloudwatch_metric_alarm" "splunk_ec2_auto_recovery" {
  count               = var.enable_splunk_siem ? 1 : 0
  alarm_name          = "fin-soc-splunk-ec2-auto-recovery"
  alarm_description   = "Automatically recovers the Splunk EC2 instance on failed system status checks."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = ["arn:aws:automate:${var.aws_region}:ec2:recover"]

  dimensions = {
    InstanceId = aws_instance.splunk_siem[0].id
  }

  tags = {
    Name = "fin-soc-splunk-ec2-auto-recovery"
  }
}

resource "aws_iam_role" "splunk_ebs_snapshot_lifecycle" {
  count       = var.enable_splunk_siem ? 1 : 0
  name_prefix = "splunk-ebs-snapshot-lifecycle-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "dlm.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "splunk_ebs_snapshot_lifecycle" {
  count      = var.enable_splunk_siem ? 1 : 0
  role       = aws_iam_role.splunk_ebs_snapshot_lifecycle[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

resource "aws_dlm_lifecycle_policy" "splunk_ebs_snapshots" {
  count              = var.enable_splunk_siem ? 1 : 0
  description        = "Daily EBS snapshots for Splunk SIEM"
  execution_role_arn = aws_iam_role.splunk_ebs_snapshot_lifecycle[0].arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["INSTANCE"]
    target_tags = {
      Name = "fin-soc-splunk-siem"
    }

    schedule {
      name = "daily-splunk-ebs-snapshots"

      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = [var.splunk_snapshot_time_utc]
      }

      retain_rule {
        count = var.splunk_snapshot_retention_count
      }

      copy_tags = true
    }
  }

  tags = {
    Name = "fin-soc-splunk-ebs-snapshots"
  }
}

data "archive_file" "splunk_cloudwatch_forwarder" {
  count       = var.enable_splunk_siem ? 1 : 0
  type        = "zip"
  source_file = "${path.module}/lambda/splunk_cloudwatch_forwarder.py"
  output_path = "${path.module}/build/splunk_cloudwatch_forwarder.zip"
}

resource "aws_iam_role" "splunk_cloudwatch_forwarder" {
  count       = var.enable_splunk_siem ? 1 : 0
  name_prefix = "splunk-forwarder-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "splunk-forwarder-role"
  }
}

resource "aws_iam_role_policy_attachment" "splunk_cloudwatch_forwarder_basic" {
  count      = var.enable_splunk_siem ? 1 : 0
  role       = aws_iam_role.splunk_cloudwatch_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "splunk_cloudwatch_forwarder_vpc" {
  count      = var.enable_splunk_siem ? 1 : 0
  role       = aws_iam_role.splunk_cloudwatch_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_lambda_function" "splunk_cloudwatch_forwarder" {
  count            = var.enable_splunk_siem ? 1 : 0
  function_name    = "fin-soc-splunk-forwarder"
  role             = aws_iam_role.splunk_cloudwatch_forwarder[0].arn
  filename         = data.archive_file.splunk_cloudwatch_forwarder[0].output_path
  source_code_hash = data.archive_file.splunk_cloudwatch_forwarder[0].output_base64sha256
  handler          = "splunk_cloudwatch_forwarder.lambda_handler"
  runtime          = "python3.12"
  timeout          = 60
  memory_size      = 256

  vpc_config {
    subnet_ids         = [aws_subnet.siem_private[0].id]
    security_group_ids = [aws_security_group.splunk_forwarder_lambda[0].id]
  }

  environment {
    variables = {
      SPLUNK_HEC_URL    = "https://${aws_instance.splunk_siem[0].private_ip}:8088/services/collector/event"
      SPLUNK_HEC_TOKEN  = var.splunk_hec_token
      SPLUNK_INDEX      = var.splunk_index
      SPLUNK_SOURCE     = "aws:soc"
      SPLUNK_SOURCETYPE = "aws:json"
      VERIFY_SSL        = "false"
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.splunk_cloudwatch_forwarder_basic,
    aws_iam_role_policy_attachment.splunk_cloudwatch_forwarder_vpc,
    aws_instance.splunk_siem,
    aws_nat_gateway.siem
  ]

  tags = {
    Name = "fin-soc-splunk-forwarder"
  }
}

resource "aws_lambda_permission" "allow_cloudwatch_logs_to_splunk_forwarder" {
  for_each      = var.enable_splunk_siem ? toset(local.siem_cloudwatch_log_groups) : []
  statement_id  = "AllowCloudWatchLogs-${replace(replace(replace(each.key, "/", "-"), ".", "-"), "_", "-")}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.splunk_cloudwatch_forwarder[0].function_name
  principal     = "logs.${var.aws_region}.amazonaws.com"
  source_arn    = "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:${each.key}:*"
}

resource "aws_cloudwatch_log_subscription_filter" "splunk_cloudwatch_forwarder" {
  for_each        = var.enable_splunk_siem ? toset(local.siem_cloudwatch_log_groups) : []
  name            = "fin-soc-splunk-forwarder"
  log_group_name  = each.key
  filter_pattern  = ""
  destination_arn = aws_lambda_function.splunk_cloudwatch_forwarder[0].arn

  depends_on = [
    aws_lambda_permission.allow_cloudwatch_logs_to_splunk_forwarder
  ]
}

data "archive_file" "splunk_s3_forwarder" {
  count       = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  type        = "zip"
  source_file = "${path.module}/lambda/splunk_s3_forwarder.py"
  output_path = "${path.module}/build/splunk_s3_forwarder.zip"
}

resource "aws_iam_role" "splunk_s3_forwarder" {
  count       = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  name_prefix = "splunk-s3-forwarder-"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "splunk-s3-forwarder-role"
  }
}

resource "aws_iam_role_policy_attachment" "splunk_s3_forwarder_basic" {
  count      = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  role       = aws_iam_role.splunk_s3_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "splunk_s3_forwarder_vpc" {
  count      = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  role       = aws_iam_role.splunk_s3_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "splunk_s3_forwarder_read" {
  count       = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  name_prefix = "splunk-s3-forwarder-read-"
  role        = aws_iam_role.splunk_s3_forwarder[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadSocLogObjects"
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:GetObjectVersion"
        ]
        Resource = [
          for bucket in values(local.splunk_s3_log_buckets) : "${bucket.arn}/*"
        ]
      }
    ]
  })
}

resource "aws_lambda_function" "splunk_s3_forwarder" {
  count            = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? 1 : 0
  function_name    = "fin-soc-splunk-s3-forwarder"
  role             = aws_iam_role.splunk_s3_forwarder[0].arn
  filename         = data.archive_file.splunk_s3_forwarder[0].output_path
  source_code_hash = data.archive_file.splunk_s3_forwarder[0].output_base64sha256
  handler          = "splunk_s3_forwarder.lambda_handler"
  runtime          = "python3.12"
  timeout          = 120
  memory_size      = 512

  vpc_config {
    subnet_ids         = [aws_subnet.siem_private[0].id]
    security_group_ids = [aws_security_group.splunk_forwarder_lambda[0].id]
  }

  environment {
    variables = {
      SPLUNK_HEC_URL        = "https://${aws_instance.splunk_siem[0].private_ip}:8088/services/collector/event"
      SPLUNK_HEC_TOKEN      = var.splunk_hec_token
      SPLUNK_INDEX          = var.splunk_index
      VERIFY_SSL            = "false"
      MAX_EVENTS_PER_OBJECT = tostring(var.splunk_s3_forwarder_max_events_per_object)
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.splunk_s3_forwarder_basic,
    aws_iam_role_policy_attachment.splunk_s3_forwarder_vpc,
    aws_iam_role_policy.splunk_s3_forwarder_read,
    aws_instance.splunk_siem,
    aws_nat_gateway.siem
  ]

  tags = {
    Name = "fin-soc-splunk-s3-forwarder"
  }
}

resource "aws_lambda_permission" "allow_s3_to_splunk_s3_forwarder" {
  for_each       = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? local.splunk_s3_log_buckets : {}
  statement_id   = "AllowS3Invoke-${each.key}"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.splunk_s3_forwarder[0].function_name
  principal      = "s3.amazonaws.com"
  source_arn     = each.value.arn
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_s3_bucket_notification" "splunk_s3_forwarder" {
  for_each = var.enable_splunk_siem && var.enable_splunk_s3_log_forwarding ? local.splunk_s3_log_buckets : {}
  bucket   = each.value.bucket

  lambda_function {
    lambda_function_arn = aws_lambda_function.splunk_s3_forwarder[0].arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = each.value.prefix
  }

  depends_on = [
    aws_lambda_permission.allow_s3_to_splunk_s3_forwarder
  ]
}

resource "aws_guardduty_detector" "soc" {
  count  = var.enable_guardduty ? 1 : 0
  enable = true

  finding_publishing_frequency = var.guardduty_finding_publishing_frequency

  tags = {
    Name = "fin-soc-guardduty"
  }
}

resource "aws_guardduty_organization_admin_account" "soc" {
  count            = var.enable_guardduty && var.enable_aws_organizations_security_admin ? 1 : 0
  provider         = aws.management
  admin_account_id = local.soc_security_admin_account_id
}

resource "aws_guardduty_organization_configuration" "soc" {
  count                            = var.enable_guardduty && var.enable_aws_organizations_security_admin ? 1 : 0
  detector_id                      = aws_guardduty_detector.soc[0].id
  auto_enable_organization_members = var.guardduty_auto_enable_organization_members

  depends_on = [
    aws_guardduty_organization_admin_account.soc
  ]
}

resource "aws_guardduty_member" "workload" {
  for_each                   = var.enable_guardduty && local.use_invitation_security_admin ? local.guardduty_member_accounts : {}
  account_id                 = each.value.account_id
  detector_id                = aws_guardduty_detector.soc[0].id
  email                      = each.value.email
  invite                     = true
  invitation_message         = "Join the SOC GuardDuty detector for centralized security monitoring."
  disable_email_notification = var.guardduty_disable_email_notification
}

resource "aws_securityhub_account" "soc" {
  count                    = var.enable_security_hub ? 1 : 0
  enable_default_standards = false
}

resource "aws_securityhub_organization_admin_account" "soc" {
  count            = var.enable_security_hub && var.enable_aws_organizations_security_admin ? 1 : 0
  provider         = aws.management
  admin_account_id = local.soc_security_admin_account_id
}

resource "aws_securityhub_organization_configuration" "soc" {
  count                 = var.enable_security_hub && var.enable_aws_organizations_security_admin ? 1 : 0
  auto_enable           = true
  auto_enable_standards = var.securityhub_auto_enable_standards

  depends_on = [
    aws_securityhub_account.soc,
    aws_securityhub_organization_admin_account.soc
  ]
}

resource "aws_securityhub_finding_aggregator" "soc" {
  count        = var.enable_security_hub && var.enable_aws_organizations_security_admin ? 1 : 0
  linking_mode = var.securityhub_finding_aggregator_linking_mode

  depends_on = [
    aws_securityhub_account.soc,
    aws_securityhub_organization_admin_account.soc
  ]
}

resource "aws_securityhub_member" "workload" {
  for_each   = var.enable_security_hub && local.use_invitation_security_admin ? local.guardduty_member_accounts : {}
  account_id = each.value.account_id
  email      = each.value.email
  invite     = true

  depends_on = [
    aws_securityhub_account.soc
  ]
}

resource "aws_cloudwatch_event_rule" "splunk_security_hub_findings" {
  count       = var.enable_splunk_siem && var.enable_security_hub ? 1 : 0
  name        = "fin-soc-splunk-security-hub-findings"
  description = "Forwards imported Security Hub findings to Splunk."

  event_pattern = jsonencode({
    source      = ["aws.securityhub"]
    detail-type = ["Security Hub Findings - Imported"]
  })

  tags = {
    Name = "fin-soc-splunk-security-hub-findings"
  }
}

resource "aws_cloudwatch_event_rule" "splunk_guardduty_findings" {
  count       = var.enable_splunk_siem && var.enable_guardduty ? 1 : 0
  name        = "fin-soc-splunk-guardduty-findings"
  description = "Forwards GuardDuty findings to Splunk."

  event_pattern = jsonencode({
    source      = ["aws.guardduty"]
    detail-type = ["GuardDuty Finding"]
  })

  tags = {
    Name = "fin-soc-splunk-guardduty-findings"
  }
}

resource "aws_cloudwatch_event_target" "splunk_security_hub_findings" {
  count = var.enable_splunk_siem && var.enable_security_hub ? 1 : 0
  rule  = aws_cloudwatch_event_rule.splunk_security_hub_findings[0].name
  arn   = aws_lambda_function.splunk_cloudwatch_forwarder[0].arn
}

resource "aws_cloudwatch_event_target" "splunk_guardduty_findings" {
  count = var.enable_splunk_siem && var.enable_guardduty ? 1 : 0
  rule  = aws_cloudwatch_event_rule.splunk_guardduty_findings[0].name
  arn   = aws_lambda_function.splunk_cloudwatch_forwarder[0].arn
}

resource "aws_lambda_permission" "allow_security_hub_to_splunk_forwarder" {
  count         = var.enable_splunk_siem && var.enable_security_hub ? 1 : 0
  statement_id  = "AllowSecurityHubFindings"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.splunk_cloudwatch_forwarder[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.splunk_security_hub_findings[0].arn
}

resource "aws_lambda_permission" "allow_guardduty_to_splunk_forwarder" {
  count         = var.enable_splunk_siem && var.enable_guardduty ? 1 : 0
  statement_id  = "AllowGuardDutyFindings"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.splunk_cloudwatch_forwarder[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.splunk_guardduty_findings[0].arn
}
