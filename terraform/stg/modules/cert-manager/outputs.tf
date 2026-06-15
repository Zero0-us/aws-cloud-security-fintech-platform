output "privateca_issuer_role_arn" {
  description = "aws-privateca-issuer IRSA Role ARN. 디버깅 및 감사 로그 추적에 사용."
  value       = aws_iam_role.privateca_issuer.arn
}

output "cluster_issuer_name" {
  description = "AWSPCAClusterIssuer 이름. Certificate 리소스의 issuerRef.name에 지정."
  value       = "fin-${var.env_name}-pca-issuer"
}

output "cert_manager_namespace" {
  description = "cert-manager 및 aws-privateca-issuer가 설치된 네임스페이스"
  value       = local.namespace
}
