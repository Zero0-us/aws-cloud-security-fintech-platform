# Workload Security Baseline

This Terraform enables workload-account security services and log delivery for the SOC SIEM integration.

## 역할

- GuardDuty 활성화
- Security Hub 활성화
- AWS Config recorder / delivery channel 활성화
- CloudTrail multi-region trail 활성화
- VPC Flow Logs 활성화
- CloudTrail / VPC Flow Logs를 로컬 CloudWatch Logs로 전송
- CloudTrail / Config / VPC Flow Logs를 SOC 중앙 S3 버킷으로 전송
- 선택 사항: prod WAF CloudWatch Logs를 prod Lambda로 받아 SOC Splunk HEC에 실시간 전달

## Organizations 방식

SOC 스택에서 SOC 계정을 GuardDuty / Security Hub delegated admin으로 지정하면, workload 계정은 Organizations member로 자동 활성화 대상이 된다. 이 baseline은 각 계정에서 명시적으로 GuardDuty와 Security Hub를 켜서 사전 구성을 안정화한다.

```text
prod/dev/stg account
-> GuardDuty / Security Hub / Config / CloudTrail / VPC Flow Logs
-> local CloudWatch Logs
-> SOC central S3 bucket
-> SOC S3 ObjectCreated Lambda
-> Splunk HEC
```

## Prod WAF real-time forwarding

`enable_prod_waf_splunk_forwarder = true`로 설정하면 prod 계정에 아래 구성이 생성된다.

```text
aws-waf-logs-fin-prod-waf
-> CloudWatch Logs subscription filter fin-prod-waf-to-splunk
-> Lambda fin-prod-waf-splunk-forwarder
-> SOC Splunk HEC
```

기본 HEC URL은 `https://10.10.11.165:8088/services/collector/event`이다. 이 엔드포인트가 private IP이면 Lambda를 prod VPC private subnet에 붙이고, prod VPC route table에 SOC CIDR로 가는 VPC peering route가 있어야 한다.

필수 설정:

```hcl
enable_prod_waf_splunk_forwarder = true
prod_waf_log_group_name          = "aws-waf-logs-fin-prod-waf"

prod_waf_splunk_forwarder_vpc_id = "vpc-xxxxxxxxxxxxxxxxx"
prod_waf_splunk_forwarder_subnet_ids = [
  "subnet-xxxxxxxxxxxxxxxxx"
]

prod_waf_splunk_hec_url         = "https://10.10.11.165:8088/services/collector/event"
prod_waf_splunk_hec_token       = "replace-with-splunk-hec-token"
prod_waf_splunk_hec_cidr_blocks = ["10.10.11.165/32"]
prod_waf_splunk_verify_ssl      = false
```

## 사용 예시

prod 계정:

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

dev/stg 계정은 `aws_profile`, `environment`, `central_log_bucket_name`, `vpc_ids`만 계정에 맞게 바꿔서 동일하게 적용한다.

## SOC 버킷 매핑

```text
prod -> fin-prod-log-s3
stg  -> fin-stg-log-s3
dev  -> fin-dev-log-s3
```

SOC 버킷 정책은 workload 계정의 CloudTrail, AWS Config, VPC Flow Logs delivery를 허용해야 한다.
