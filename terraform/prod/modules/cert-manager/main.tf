data "aws_caller_identity" "current" {}

locals {
  # OIDC Issuer에서 "https://" 제거 — IRSA trust policy 조건 키 생성에 사용
  oidc_issuer = replace(var.cluster_oidc_issuer_url, "https://", "")

  cert_manager_sa     = "cert-manager"
  privateca_issuer_sa = "aws-privateca-issuer"
  namespace           = "cert-manager"
}

# ============================================================
# Kubernetes Namespace — cert-manager
# ============================================================
resource "kubernetes_namespace" "cert_manager" {
  metadata {
    name = local.namespace
    labels = {
      "app.kubernetes.io/managed-by" = "terraform"
      environment                    = var.env_name
    }
  }
}

# ============================================================
# IAM Policy — aws-privateca-issuer
# ============================================================
# aws-privateca-issuer 컨트롤러가 Intermediate CA를 통해
# 인증서를 발급·조회하기 위해 필요한 최소 권한.
# ============================================================
resource "aws_iam_policy" "privateca_issuer" {
  name        = "fin-${var.env_name}-privateca-issuer-policy"
  description = "aws-privateca-issuer 컨트롤러가 Private CA로 인증서를 발급하기 위한 IAM Policy"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowCertificateIssuance"
        Effect = "Allow"
        Action = [
          "acm-pca:IssueCertificate",
          "acm-pca:GetCertificate",
        ]
        Resource = var.intermediate_ca_arn
      },
      {
        Sid    = "AllowCADescribe"
        Effect = "Allow"
        Action = [
          "acm-pca:DescribeCertificateAuthority",
          "acm-pca:GetCertificateAuthorityCertificate",
          "acm-pca:ListCertificateAuthorities",
        ]
        # CA 목록 조회는 특정 리소스를 지정할 수 없어 * 사용
        Resource = "*"
      }
    ]
  })
}

# ============================================================
# IRSA Role — aws-privateca-issuer
# ============================================================
# alb_controller.tf의 IRSA 패턴과 동일.
# cert-manager 네임스페이스의 aws-privateca-issuer ServiceAccount에만 바인딩.
# ============================================================
resource "aws_iam_role" "privateca_issuer" {
  name = "fin-${var.env_name}-privateca-issuer-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Federated = var.oidc_provider_arn
        }
        Action = "sts:AssumeRoleWithWebIdentity"
        Condition = {
          StringEquals = {
            "${local.oidc_issuer}:sub" = "system:serviceaccount:${local.namespace}:${local.privateca_issuer_sa}"
            "${local.oidc_issuer}:aud" = "sts.amazonaws.com"
          }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "privateca_issuer" {
  role       = aws_iam_role.privateca_issuer.name
  policy_arn = aws_iam_policy.privateca_issuer.arn
}

# ============================================================
# Helm — cert-manager
# ============================================================
# CRD는 installCRDs=true로 함께 설치.
# cert-manager SA는 AWS 권한이 불필요하므로 IRSA 없이 설치.
# ============================================================
resource "helm_release" "cert_manager" {
  name       = "cert-manager"
  repository = "https://charts.jetstack.io"
  chart      = "cert-manager"
  namespace  = local.namespace
  version    = var.cert_manager_version

  # CRD (Certificate, Issuer, ClusterIssuer 등) 함께 설치
  set {
    name  = "installCRDs"
    value = "true"
  }

  set {
    name  = "serviceAccount.create"
    value = "true"
  }

  set {
    name  = "serviceAccount.name"
    value = local.cert_manager_sa
  }

  # cert-manager가 발급하는 인증서에 환경 정보 레이블 추가
  set {
    name  = "global.commonLabels.environment"
    value = var.env_name
  }

  depends_on = [kubernetes_namespace.cert_manager]
}

# ============================================================
# Helm — aws-privateca-issuer
# ============================================================
# cert-manager의 외부 Issuer 플러그인.
# AWSPCAClusterIssuer CRD를 추가로 설치하고,
# IRSA Role을 ServiceAccount에 어노테이션으로 주입.
# ============================================================
resource "helm_release" "privateca_issuer" {
  name       = "aws-privateca-issuer"
  repository = "https://cert-manager.github.io/aws-privateca-issuer"
  chart      = "aws-privateca-issuer"
  namespace  = local.namespace
  version    = var.privateca_issuer_version

  set {
    name  = "serviceAccount.create"
    value = "true"
  }

  set {
    name  = "serviceAccount.name"
    value = local.privateca_issuer_sa
  }

  # IRSA: ServiceAccount에 IAM Role ARN 주입
  set {
    name  = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    value = aws_iam_role.privateca_issuer.arn
  }

  # cert-manager가 먼저 설치돼 CRD가 존재해야 플러그인이 정상 기동
  depends_on = [
    helm_release.cert_manager,
    aws_iam_role_policy_attachment.privateca_issuer,
  ]
}
