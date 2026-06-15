data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# ============================================================
# KMS CMK — PKI 관련 S3 버킷 암호화
# ============================================================
resource "aws_kms_key" "pki" {
  description             = "KMS CMK for PKI CRL S3 bucket (fin-${var.env_name}-pki)"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "EnableIAMPermissions"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "AllowS3SSEKms"
        Effect    = "Allow"
        Principal = { Service = "s3.amazonaws.com" }
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = "*"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      },
      {
        Sid       = "AllowACMPCAKmsAccess"
        Effect    = "Allow"
        Principal = { Service = "acm-pca.amazonaws.com" }
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = "*"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      }
    ]
  })

  tags = {
    Name        = "fin-${var.env_name}-pki-cmk"
    Environment = var.env_name
    ManagedBy   = "terraform"
  }
}

resource "aws_kms_alias" "pki" {
  name          = "alias/fin-${var.env_name}-pki-cmk"
  target_key_id = aws_kms_key.pki.key_id
}

# ============================================================
# S3 버킷 — CRL (Certificate Revocation List) 저장소
# ============================================================
# AWS Private CA가 인증서 해지 목록을 게시하는 버킷.
# 내부 PKI이므로 public 접근 차단, PCA 서비스에만 쓰기 허용.
# ============================================================
resource "aws_s3_bucket" "crl" {
  # account_id를 suffix로 추가해 전역 유일성 보장
  bucket        = "fin-${var.env_name}-pki-crl-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name        = "fin-${var.env_name}-pki-crl"
    Environment = var.env_name
    ManagedBy   = "terraform"
  }
}

resource "aws_s3_bucket_versioning" "crl" {
  bucket = aws_s3_bucket.crl.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "crl" {
  bucket = aws_s3_bucket.crl.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.pki.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_ownership_controls" "crl" {
  bucket = aws_s3_bucket.crl.id
  rule {
    # PCA 서비스가 BUCKET_OWNER_FULL_CONTROL ACL로 쓰기 위해 필요
    object_ownership = "BucketOwnerPreferred"
  }
}

resource "aws_s3_bucket_public_access_block" "crl" {
  bucket = aws_s3_bucket.crl.id

  block_public_acls       = false
  block_public_policy     = true
  ignore_public_acls      = false
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "crl" {
  bucket     = aws_s3_bucket.crl.id
  depends_on = [aws_s3_bucket_public_access_block.crl]

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowACMPCAPutCRL"
        Effect    = "Allow"
        Principal = { Service = "acm-pca.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.crl.arn}/*"
        Condition = {
          StringEquals = {
            "s3:x-amz-acl"      = "bucket-owner-full-control"
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      },
      {
        Sid       = "AllowACMPCAGetBucketAcl"
        Effect    = "Allow"
        Principal = { Service = "acm-pca.amazonaws.com" }
        Action    = ["s3:GetBucketAcl", "s3:GetBucketLocation"]
        Resource  = aws_s3_bucket.crl.arn
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      }
    ]
  })
}

# ============================================================
# Root CA
# ============================================================
# 오프라인 신뢰 앵커(Trust Anchor). Intermediate CA 서명 외에
# 직접 엔드포인트 인증서를 발급하지 않는다.
# RSA 4096 / SHA-512 로 최상위 신뢰 보장.
# ============================================================
resource "aws_acmpca_certificate_authority" "root" {
  type = "ROOT"

  certificate_authority_configuration {
    key_algorithm     = "RSA_4096"
    signing_algorithm = "SHA512WITHRSA"

    subject {
      common_name         = var.root_ca_common_name
      organization        = var.organization
      organizational_unit = var.organizational_unit
      country             = var.country
      state               = var.state
      locality            = var.locality
    }
  }

  revocation_configuration {
    crl_configuration {
      enabled            = true
      expiration_in_days = var.crl_expiration_days
      s3_bucket_name     = aws_s3_bucket.crl.id
      s3_object_acl      = "BUCKET_OWNER_FULL_CONTROL"
    }
  }

  permanent_deletion_time_in_days = 7

  tags = {
    Name        = "fin-${var.env_name}-root-ca"
    Environment = var.env_name
    ManagedBy   = "terraform"
    Tier        = "root"
  }

  depends_on = [aws_s3_bucket_policy.crl]
}

# Root CA CSR 자체 서명 → Root CA 인증서 생성
resource "aws_acmpca_certificate" "root_ca" {
  certificate_authority_arn   = aws_acmpca_certificate_authority.root.arn
  certificate_signing_request = aws_acmpca_certificate_authority.root.certificate_signing_request
  signing_algorithm           = "SHA512WITHRSA"
  template_arn                = "arn:aws:acm-pca:::template/RootCACertificate/V1"

  validity {
    type  = "YEARS"
    value = var.root_ca_validity_years
  }
}

# Root CA PENDING_CERTIFICATE → ACTIVE 전환
resource "aws_acmpca_certificate_authority_certificate" "root" {
  certificate_authority_arn = aws_acmpca_certificate_authority.root.arn
  certificate               = aws_acmpca_certificate.root_ca.certificate
  certificate_chain         = aws_acmpca_certificate.root_ca.certificate_chain
}

# ============================================================
# Intermediate CA (Subordinate CA)
# ============================================================
# cert-manager aws-privateca-issuer가 실제 Pod 인증서를 발급받는 CA.
# PathLen=0 템플릿으로 추가 하위 CA 발급을 차단.
# RSA 2048 / SHA-256 — 엔드포인트 인증서 발급에 적합한 키 크기.
# ============================================================
resource "aws_acmpca_certificate_authority" "intermediate" {
  type = "SUBORDINATE"

  certificate_authority_configuration {
    key_algorithm     = "RSA_2048"
    signing_algorithm = "SHA256WITHRSA"

    subject {
      common_name         = var.intermediate_ca_common_name
      organization        = var.organization
      organizational_unit = var.organizational_unit
      country             = var.country
      state               = var.state
      locality            = var.locality
    }
  }

  revocation_configuration {
    crl_configuration {
      enabled            = true
      expiration_in_days = var.crl_expiration_days
      s3_bucket_name     = aws_s3_bucket.crl.id
      s3_object_acl      = "BUCKET_OWNER_FULL_CONTROL"
    }
  }

  permanent_deletion_time_in_days = 7

  tags = {
    Name        = "fin-${var.env_name}-intermediate-ca"
    Environment = var.env_name
    ManagedBy   = "terraform"
    Tier        = "intermediate"
  }

  depends_on = [aws_s3_bucket_policy.crl]
}

# Root CA가 Intermediate CA의 CSR에 서명
resource "aws_acmpca_certificate" "intermediate_ca" {
  certificate_authority_arn   = aws_acmpca_certificate_authority.root.arn
  certificate_signing_request = aws_acmpca_certificate_authority.intermediate.certificate_signing_request
  signing_algorithm           = "SHA256WITHRSA"

  # PathLen=0: Intermediate CA는 엔드포인트 인증서만 발급 가능 (추가 CA 발급 불가)
  template_arn = "arn:aws:acm-pca:::template/SubordinateCACertificate_PathLen0/V1"

  validity {
    type  = "YEARS"
    value = var.intermediate_ca_validity_years
  }

  # Root CA가 ACTIVE 상태여야 서명 가능
  depends_on = [aws_acmpca_certificate_authority_certificate.root]
}

# Intermediate CA PENDING_CERTIFICATE → ACTIVE 전환
resource "aws_acmpca_certificate_authority_certificate" "intermediate" {
  certificate_authority_arn = aws_acmpca_certificate_authority.intermediate.arn
  certificate               = aws_acmpca_certificate.intermediate_ca.certificate
  certificate_chain         = aws_acmpca_certificate.intermediate_ca.certificate_chain
}
