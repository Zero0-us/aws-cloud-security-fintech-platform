locals {
  prod_waf_splunk_forwarder_vpc_enabled = (
    var.enable_prod_waf_splunk_forwarder &&
    var.prod_waf_splunk_forwarder_vpc_id != "" &&
    length(var.prod_waf_splunk_forwarder_subnet_ids) > 0
  )
}

data "aws_cloudwatch_log_group" "prod_waf" {
  count = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  name  = var.prod_waf_log_group_name
}

data "archive_file" "prod_waf_splunk_forwarder" {
  count       = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  type        = "zip"
  source_file = "${path.module}/lambda/prod_waf_splunk_forwarder.py"
  output_path = "${path.module}/build/prod_waf_splunk_forwarder.zip"
}

resource "aws_cloudwatch_log_group" "prod_waf_splunk_forwarder" {
  count             = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  name              = "/aws/lambda/${var.prod_waf_splunk_forwarder_name}"
  retention_in_days = var.cloudwatch_log_retention_days

  tags = {
    Name = var.prod_waf_splunk_forwarder_name
  }
}

resource "aws_security_group" "prod_waf_splunk_forwarder" {
  count       = local.prod_waf_splunk_forwarder_vpc_enabled ? 1 : 0
  name        = "${var.prod_waf_splunk_forwarder_name}-sg"
  description = "Prod WAF forwarder egress to SOC Splunk HEC"
  vpc_id      = var.prod_waf_splunk_forwarder_vpc_id

  egress {
    description = "SOC Splunk HEC"
    from_port   = var.prod_waf_splunk_hec_port
    to_port     = var.prod_waf_splunk_hec_port
    protocol    = "tcp"
    cidr_blocks = var.prod_waf_splunk_hec_cidr_blocks
  }

  tags = {
    Name = "${var.prod_waf_splunk_forwarder_name}-sg"
  }
}

resource "aws_iam_role" "prod_waf_splunk_forwarder" {
  count = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  name  = "${var.prod_waf_splunk_forwarder_name}-role"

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
    Name = "${var.prod_waf_splunk_forwarder_name}-role"
  }
}

resource "aws_iam_role_policy_attachment" "prod_waf_splunk_forwarder_basic" {
  count      = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  role       = aws_iam_role.prod_waf_splunk_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "prod_waf_splunk_forwarder_vpc" {
  count      = local.prod_waf_splunk_forwarder_vpc_enabled ? 1 : 0
  role       = aws_iam_role.prod_waf_splunk_forwarder[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_lambda_function" "prod_waf_splunk_forwarder" {
  count            = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  function_name    = var.prod_waf_splunk_forwarder_name
  role             = aws_iam_role.prod_waf_splunk_forwarder[0].arn
  filename         = data.archive_file.prod_waf_splunk_forwarder[0].output_path
  source_code_hash = data.archive_file.prod_waf_splunk_forwarder[0].output_base64sha256
  handler          = "prod_waf_splunk_forwarder.lambda_handler"
  runtime          = "python3.11"
  timeout          = var.prod_waf_splunk_lambda_timeout
  memory_size      = var.prod_waf_splunk_lambda_memory_size

  dynamic "vpc_config" {
    for_each = local.prod_waf_splunk_forwarder_vpc_enabled ? [1] : []

    content {
      subnet_ids         = var.prod_waf_splunk_forwarder_subnet_ids
      security_group_ids = [aws_security_group.prod_waf_splunk_forwarder[0].id]
    }
  }

  environment {
    variables = {
      SPLUNK_HEC_URL    = var.prod_waf_splunk_hec_url
      SPLUNK_HEC_TOKEN  = var.prod_waf_splunk_hec_token
      SPLUNK_INDEX      = var.prod_waf_splunk_index
      SPLUNK_SOURCE     = "aws:waf:cloudwatch"
      SPLUNK_SOURCETYPE = "aws:waf"
      VERIFY_SSL        = tostring(var.prod_waf_splunk_verify_ssl)
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.prod_waf_splunk_forwarder,
    aws_iam_role_policy_attachment.prod_waf_splunk_forwarder_basic,
    aws_iam_role_policy_attachment.prod_waf_splunk_forwarder_vpc
  ]

  tags = {
    Name = var.prod_waf_splunk_forwarder_name
  }
}

resource "aws_lambda_permission" "prod_waf_logs_to_splunk_forwarder" {
  count         = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  statement_id  = "AllowProdWafCloudWatchLogs"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.prod_waf_splunk_forwarder[0].function_name
  principal     = "logs.${var.aws_region}.amazonaws.com"
  source_arn    = "${data.aws_cloudwatch_log_group.prod_waf[0].arn}:*"
}

resource "aws_cloudwatch_log_subscription_filter" "prod_waf_to_splunk" {
  count           = var.enable_prod_waf_splunk_forwarder ? 1 : 0
  name            = var.prod_waf_splunk_subscription_filter_name
  log_group_name  = data.aws_cloudwatch_log_group.prod_waf[0].name
  filter_pattern  = ""
  destination_arn = aws_lambda_function.prod_waf_splunk_forwarder[0].arn

  depends_on = [
    aws_lambda_permission.prod_waf_logs_to_splunk_forwarder
  ]
}
