terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "ap-northeast-2"
}

variable "environment" {
  description = "Environment name such as dev, stg, or prod."
  type        = string
  default     = "prod"
}

resource "aws_kms_key" "app_crypto" {
  description             = "Fintech platform application crypto key (${var.environment})"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  tags = {
    Name        = "fin-${var.environment}-app-crypto-cmk"
    Environment = var.environment
    Purpose     = "application-crypto"
    Algorithm   = "SYMMETRIC_DEFAULT-AES-256"
  }
}

resource "aws_kms_alias" "app_crypto" {
  name          = "alias/fin-${var.environment}-app-crypto-cmk"
  target_key_id = aws_kms_key.app_crypto.key_id
}

output "app_crypto_kms_key_arn" {
  value = aws_kms_key.app_crypto.arn
}

output "app_crypto_kms_alias" {
  value = aws_kms_alias.app_crypto.name
}
