variable "env_name" {
  description = "환경 이름 (stg, prod)"
  type        = string
}

# ── EKS 연동 ──────────────────────────────────────────────────

variable "cluster_name" {
  description = "EKS 클러스터 이름. Helm provider가 대상 클러스터를 식별하는 데 사용."
  type        = string
}

variable "oidc_provider_arn" {
  description = "IRSA용 EKS OIDC Provider ARN. aws_iam_role의 federated principal로 사용."
  type        = string
}

variable "cluster_oidc_issuer_url" {
  description = "EKS OIDC Issuer URL (https:// 포함). IRSA trust policy 조건 생성에 사용."
  type        = string
}

# ── PKI 연동 ──────────────────────────────────────────────────

variable "intermediate_ca_arn" {
  description = "AWS Private CA Intermediate CA ARN. AWSPCAClusterIssuer가 인증서 발급 시 참조."
  type        = string
}

# ── 버전 고정 ─────────────────────────────────────────────────

variable "cert_manager_version" {
  description = "cert-manager Helm chart 버전"
  type        = string
  default     = "v1.14.5"
}

variable "privateca_issuer_version" {
  description = "aws-privateca-issuer Helm chart 버전"
  type        = string
  default     = "v1.2.7"
}
