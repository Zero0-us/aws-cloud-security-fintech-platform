# ── CA ARN ───────────────────────────────────────────────────

output "root_ca_arn" {
  description = "Root CA ARN"
  value       = aws_acmpca_certificate_authority.root.arn
}

output "intermediate_ca_arn" {
  description = "Intermediate CA ARN. cert-manager AWSPCAClusterIssuer에 전달."
  value       = aws_acmpca_certificate_authority.intermediate.arn
}

# ── 인증서 체인 ───────────────────────────────────────────────

output "root_ca_certificate" {
  description = "Root CA PEM 인증서. 클라이언트 신뢰 앵커(trust bundle) 구성에 사용."
  value       = aws_acmpca_certificate.root_ca.certificate
}

output "intermediate_ca_certificate" {
  description = "Intermediate CA PEM 인증서."
  value       = aws_acmpca_certificate.intermediate_ca.certificate
}

output "certificate_chain" {
  description = "Intermediate CA → Root CA 전체 체인 PEM. cert-manager ClusterIssuer 구성에 사용."
  value       = aws_acmpca_certificate.intermediate_ca.certificate_chain
}

# ── CRL 인프라 ────────────────────────────────────────────────

output "crl_bucket_name" {
  description = "CRL이 저장되는 S3 버킷 이름"
  value       = aws_s3_bucket.crl.id
}

output "crl_bucket_arn" {
  description = "CRL S3 버킷 ARN"
  value       = aws_s3_bucket.crl.arn
}

output "pki_kms_key_arn" {
  description = "PKI KMS CMK ARN"
  value       = aws_kms_key.pki.arn
}
