# Workload Security Baseline

이 Terraform은 prod/dev/stg 같은 workload 계정에서 SOC SIEM 연동을 위해 선행 구성해야 하는 보안 서비스를 활성화한다.

## 역할

- GuardDuty 활성화
- Security Hub 활성화
- AWS Config recorder / delivery channel 활성화
- CloudTrail multi-region trail 활성화
- VPC Flow Logs 활성화
- CloudTrail / VPC Flow Logs를 로컬 CloudWatch Logs로 전송
- CloudTrail / Config / VPC Flow Logs를 SOC 중앙 S3 버킷으로 전송

## Organizations 방식

SOC 스택에서 SOC 계정을 GuardDuty / Security Hub delegated admin으로 지정하면, workload 계정은 Organizations member로 자동 활성화 대상이 된다. 이 baseline은 각 계정에서 명시적으로 GuardDuty와 Security Hub를 켜서 사전 구성을 안정화한다.

```text
prod/dev/stg account
→ GuardDuty / Security Hub / Config / CloudTrail / VPC Flow Logs
→ local CloudWatch Logs
→ SOC central S3 bucket
→ SOC S3 ObjectCreated Lambda
→ Splunk HEC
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
prod → fin-prod-log-s3
stg  → fin-stg-log-s3
dev  → fin-dev-log-s3
```

SOC 버킷 정책은 workload 계정의 CloudTrail, AWS Config, VPC Flow Logs delivery를 허용해야 한다.
