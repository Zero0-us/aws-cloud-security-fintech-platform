# PKI / mTLS 배포 순서 (PROD)

## 전제 조건
- STG에서 동일한 절차로 검증 완료 후 진행
- `kubectl`이 `fin-prod-eks` 클러스터를 가리키고 있어야 함
- `aws-privateca-issuer` CRD가 설치되어 있어야 함 (Step 1 완료 후 자동 설치)

---

## Step 1 — Terraform apply (인프라 + cert-manager 설치)

```bash
cd terraform/prod
terraform init
terraform apply
```

완료되면 생성되는 리소스:
- AWS Private CA: Root CA, Intermediate CA
- cert-manager Helm 설치 (`cert-manager` 네임스페이스)
- aws-privateca-issuer Helm 설치
- IRSA Role: `fin-prod-privateca-issuer-role`

---

## Step 2 — Intermediate CA ARN 확인 후 cluster-issuer.yaml 수정

```bash
# ARN 출력
terraform output -raw intermediate_ca_arn
```

출력된 ARN을 `services/pki/cluster-issuer.yaml`의 `REPLACE_WITH_INTERMEDIATE_CA_ARN` 자리에 붙여넣는다.

---

## Step 3 — AWSPCAClusterIssuer 생성

```bash
cd terraform/prod
kubectl apply -f services/pki/cluster-issuer.yaml

# 상태가 Ready가 될 때까지 확인
kubectl get awspcaclusterissuer fin-prod-pca-issuer
```

---

## Step 4 — Certificate 발급

```bash
kubectl apply -f services/pki/certificate.yaml

# cert-manager가 PCA에서 인증서를 발급하고 Secret에 저장하는 것 확인
kubectl describe certificate vuln-bank-tls -n default
kubectl get secret vuln-bank-tls-secret -n default
```

---

## Step 5 — NetworkPolicy 적용

```bash
kubectl apply -f services/pki/network-policy.yaml
```

> **주의**: 이 시점부터 `mtls-enabled: "true"` 레이블이 없는 Pod는 vuln-bank에 접근 불가

---

## Step 6 — Deployment 재배포 (TLS 마운트 적용)

```bash
kubectl apply -f services/vuln-bank/deployment.yaml

# Pod가 /etc/tls 에 인증서를 마운트했는지 확인
kubectl exec -n default deploy/vuln-bank -- ls /etc/tls
```

---

## 검증

```bash
# 인증서 내용 확인
kubectl exec -n default deploy/vuln-bank -- \
  openssl x509 -in /etc/tls/tls.crt -noout -subject -issuer -dates

# cert-manager 자동 갱신 이벤트 확인 (24h 주기)
kubectl get events -n default --field-selector reason=Issued
```
