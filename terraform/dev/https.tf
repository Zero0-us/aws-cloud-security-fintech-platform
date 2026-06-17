# [SN] HTTPS 인프라 — dev_domain_name, dev_zone_name 두 변수가 모두 설정된 경우에만 활성화
# terraform.tfvars 에서 두 변수를 설정하면 아래 리소스가 일괄 생성됨
# 적용 후 EKS ConfigMap 에 FORCE_HTTPS=true 를 추가해야 HSTS 및 HTTP→HTTPS 리다이렉트 활성화

resource "aws_acm_certificate" "dev" {
  count             = local.create_dev_dns ? 1 : 0
  domain_name       = var.dev_domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = { Name = "fin-dev-acm" }
}

resource "aws_route53_record" "cert_validation" {
  for_each = local.create_dev_dns ? {
    for dvo in aws_acm_certificate.dev[0].domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  } : {}

  zone_id = data.aws_route53_zone.dev[0].zone_id
  name    = each.value.name
  type    = each.value.type
  records = [each.value.record]
  ttl     = 60
}

resource "aws_acm_certificate_validation" "dev" {
  count                   = local.create_dev_dns ? 1 : 0
  certificate_arn         = aws_acm_certificate.dev[0].arn
  validation_record_fqdns = [for record in aws_route53_record.cert_validation : record.fqdn]
}

# [SN] HTTPS 443 리스너: TLS 1.2/1.3 혼합 정책 (ELBSecurityPolicy-TLS13-1-2-2021-06)
resource "aws_lb_listener" "https" {
  count             = local.enable_https ? 1 : 0
  load_balancer_arn = aws_lb.dev.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = local.https_cert_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.dev.arn
  }
}
