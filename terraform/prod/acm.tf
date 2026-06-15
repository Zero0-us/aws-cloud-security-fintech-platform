# ============================================================
# ACM Certificate — api.fin-api.com (HTTPS)
# ============================================================
# ALB HTTPS 리스너에 부착할 공인 인증서.
# Route53 DNS 레코드로 자동 검증 (DNS validation).
#
# 인증서 ARN은 terraform output -raw acm_certificate_arn 으로 조회 후
# deploy.sh가 ingress.yaml의 REPLACE_WITH_ACM_CERT_ARN을 교체한다.
# ============================================================

resource "aws_acm_certificate" "api" {
  domain_name               = "api.${module.prod_route53.zone_name}"
  subject_alternative_names = ["*.${module.prod_route53.zone_name}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name        = "fin-prod-api-cert"
    Environment = var.env_name
    ManagedBy   = "terraform"
  }

  depends_on = [module.prod_route53]
}

resource "aws_route53_record" "cert_validation" {
  for_each = {
    for dvo in aws_acm_certificate.api.domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  }

  zone_id         = module.prod_route53.zone_id
  name            = each.value.name
  type            = each.value.type
  records         = [each.value.record]
  ttl             = 60
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "api" {
  certificate_arn         = aws_acm_certificate.api.arn
  validation_record_fqdns = [for r in aws_route53_record.cert_validation : r.fqdn]
}
