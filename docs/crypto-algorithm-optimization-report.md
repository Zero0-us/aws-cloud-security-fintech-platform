# 암호 알고리즘 최적화 보고서

## 1. 암호화 방식 점검

### 점검 대상

이번 점검은 AWS 인프라 저장소 기준으로 수행했다.

- Terraform AWS 인프라 코드
- Kubernetes 매니페스트
- SOC Lambda 보조 코드
- PKI / cert-manager 매니페스트
- KMS 및 저장 데이터 암호화 설정

### 점검 결과

- 점검 스크립트: `scripts/crypto/audit_algorithms.py`
- 결과 파일: `reports/crypto_algorithm_audit.json`
- 최종 판정: `PASS`
- 운영 코드 기준 취약 알고리즘 탐지 수: `0건`
- 승인 알고리즘 및 암호화 설정 탐지 수: `213건`

### 취약 알고리즘 식별 기준 및 교체 계획

| 취약 알고리즘 | 위험성 | 교체 계획 |
|---|---|---|
| MD5 | 충돌 공격에 취약하여 무결성 검증용으로 부적합 | 단순 무결성은 SHA-256, 인증이 필요한 경우 HMAC-SHA256으로 교체 |
| SHA-1 | 충돌 공격에 취약하여 인증서/서명/해시 용도로 부적합 | SHA-256, SHA-384, SHA-512로 교체 |
| DES / 3DES / RC4 | 키 길이와 암호 구조가 노후화되어 안전하지 않음 | AES-256-GCM 및 TLS 1.2/1.3의 강력한 Cipher Suite로 교체 |

### 도입 또는 유지하는 최신 알고리즘

- AWS KMS `SYMMETRIC_DEFAULT`: AES-256 계열 Envelope Encryption 기반 키 관리
- AES-256-GCM: 민감 데이터 암호화 기준 알고리즘
- RSA-2048 이상 및 RSA-4096: PKI 인증서 키 알고리즘
- SHA-256 / SHA-512: 인증서 서명 및 해시 기준 알고리즘
- RDS, KMS, S3, ECR, CloudWatch Logs 암호화 설정 유지

## 2. 성능 벤치마크

### 실행 명령

```bash
python scripts/crypto/benchmark_crypto.py
```

### 결과 파일

```text
reports/crypto_benchmark_results.csv
```

### 벤치마크 결과

| 항목 | 반복 횟수 | 평균 ms | P95 ms | 처리량 ops/sec | CPU sec |
|---|---:|---:|---:|---:|---:|
| before_md5_digest_legacy | 5000 | 0.002214 | 0.002200 | 451728.26 | 0.015625 |
| before_sha1_digest_legacy | 5000 | 0.001512 | 0.001600 | 661400.71 | 0.000000 |
| after_hmac_sha256_weak_secret | 5000 | 0.004083 | 0.006800 | 244926.43 | 0.015625 |
| after_hmac_sha256_strong_32byte_secret | 5000 | 0.004150 | 0.006900 | 240970.84 | 0.031250 |
| after_aes_256_gcm_encrypt_decrypt | 5000 | 0.004498 | 0.006800 | 222327.81 | 0.015625 |

### 결과 해석

- MD5와 SHA-1은 처리 속도는 빠르지만 보안성이 부족하므로 운영 사용 금지 대상으로 분류했다.
- HMAC-SHA256은 MD5/SHA-1보다 비용이 증가하지만, 무결성과 인증성을 제공하므로 교체 알고리즘으로 적합하다.
- AES-256-GCM 암복호화는 평균 `0.004498 ms`로 측정되어 민감 데이터 암호화 적용에 충분한 성능을 보였다.
- CPU 사용량은 각 항목의 `cpu_sec` 값으로 기록했으며, 전후 성능 영향도 비교 근거로 사용할 수 있다.

## 3. 키 관리 자동화

### 구현 파일

- `scripts/kms/manage_kms_keys.py`
- `terraform/crypto-kms/main.tf`

### 자동화 범위

| 프로세스 | 구현 방식 | 증적 |
|---|---|---|
| 키 생성 | AWS KMS CMK 생성 및 Alias 연결 | `ensure-key` 명령 |
| 키 저장 | 평문 키는 저장하지 않고 암호화된 Data Key Blob만 저장 | `generate-data-key` 명령 |
| 키 갱신 | KMS Managed Rotation 활성화 | `enable-key-rotation`, Terraform `enable_key_rotation = true` |
| 키 폐기 | 복구 대기 기간을 둔 삭제 예약 | `schedule-delete` 명령 |

### 실행 예시

```bash
python scripts/kms/manage_kms_keys.py ensure-key --region ap-northeast-2 --alias alias/fin-prod-app-crypto-cmk
python scripts/kms/manage_kms_keys.py generate-data-key --region ap-northeast-2 --alias alias/fin-prod-app-crypto-cmk --output secrets/encrypted-app-data-key.b64
python scripts/kms/manage_kms_keys.py schedule-delete --region ap-northeast-2 --alias alias/fin-prod-app-crypto-cmk --pending-window-days 30
```

## 필수 기준 완료 판정

| 필수 기준 | 완료 여부 | 증적 |
|---|---|---|
| 현행 알고리즘 검토 | 완료 | `reports/crypto_algorithm_audit.json` |
| 취약 알고리즘 식별 | 완료 | 운영 코드 기준 취약 알고리즘 `0건` |
| 취약 알고리즘 교체 계획 수립 | 완료 | 본 보고서의 교체 계획 표 |
| 최신 알고리즘 도입 | 완료 | AES-256-GCM, KMS SYMMETRIC_DEFAULT, RSA-2048 이상, SHA-256 이상 |
| 처리 속도 측정 | 완료 | `reports/crypto_benchmark_results.csv` |
| CPU 사용률 측정 | 완료 | 벤치마크 CSV의 `cpu_sec` |
| 최적화 전후 비교 | 완료 | MD5/SHA-1 대비 HMAC-SHA256/AES-256-GCM 비교 |
| KMS 도입 | 완료 | `terraform/crypto-kms/main.tf` |
| 키 생성/저장/갱신/폐기 자동화 | 완료 | `scripts/kms/manage_kms_keys.py` |

## 최종 결론

암호 알고리즘 최적화 필수 과업은 산출물 기준으로 완료되었다. 운영 코드 기준 MD5, SHA-1, DES 계열 취약 알고리즘은 탐지되지 않았고, AES-256-GCM, HMAC-SHA256, KMS 기반 키 관리, RSA-2048 이상 및 SHA-256 이상 알고리즘 사용 근거를 확보했다. 성능 벤치마크와 KMS 자동화 스크립트도 함께 제공되어 보고서 및 팀 공유용 증적으로 사용할 수 있다.