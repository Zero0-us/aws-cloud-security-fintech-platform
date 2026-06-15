#!/usr/bin/env bash
# deploy.sh — PKI/mTLS 포함 환경 배포 스크립트
#
# 사용법:
#   ./deploy.sh <env> <command>
#
# env:     stg | prod
# command: apply   — terraform apply + PKI kubectl apply
#          destroy — terraform destroy
#          pki     — PKI kubectl apply만 (terraform 생략)
#
# 예시:
#   ./deploy.sh stg apply
#   ./deploy.sh prod apply
#   ./deploy.sh stg pki        # terraform 없이 kubectl만 다시 적용
#   ./deploy.sh prod destroy

set -euo pipefail

# ── 색상 출력 헬퍼 ────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()     { echo -e "${RED}[ERR]${NC}   $*" >&2; exit 1; }

# ── 인수 검증 ─────────────────────────────────────────────────
[[ $# -lt 2 ]] && {
  echo "사용법: $0 <stg|prod> <apply|destroy|pki>"
  exit 1
}

ENV="$1"
CMD="$2"

[[ "$ENV" =~ ^(stg|prod)$ ]]   || die "env는 stg 또는 prod 만 허용합니다."
[[ "$CMD" =~ ^(apply|destroy|pki)$ ]] || die "command는 apply, destroy, pki 중 하나여야 합니다."

# ── 경로 설정 ─────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TF_DIR="${SCRIPT_DIR}/terraform/${ENV}"
PKI_DIR="${TF_DIR}/services/pki"
VULN_BANK_DIR="${TF_DIR}/services/vuln-bank"
SVC_DIR="${TF_DIR}/services"

CLUSTER_ISSUER_TMPL="${PKI_DIR}/cluster-issuer.yaml"
CLUSTER_ISSUER_TMP="/tmp/cluster-issuer-${ENV}-$$.yaml"
INGRESS_TMPL="${SVC_DIR}/ingress.yaml"
INGRESS_TMP="/tmp/ingress-${ENV}-$$.yaml"

[[ -d "$TF_DIR" ]]            || die "Terraform 디렉토리를 찾을 수 없습니다: $TF_DIR"
[[ -f "$CLUSTER_ISSUER_TMPL" ]] || die "cluster-issuer.yaml이 없습니다: $CLUSTER_ISSUER_TMPL"
[[ -f "$INGRESS_TMPL" ]]        || die "ingress.yaml이 없습니다: $INGRESS_TMPL"

# ── 의존성 체크 ───────────────────────────────────────────────
check_deps() {
  local missing=()
  for cmd in terraform kubectl aws sed; do
    command -v "$cmd" &>/dev/null || missing+=("$cmd")
  done
  [[ ${#missing[@]} -eq 0 ]] || die "필요한 도구가 없습니다: ${missing[*]}"
}

# ── terraform apply ───────────────────────────────────────────
tf_apply() {
  info "[$ENV] terraform init..."
  terraform -chdir="$TF_DIR" init -upgrade

  info "[$ENV] terraform apply..."
  terraform -chdir="$TF_DIR" apply -auto-approve
  success "[$ENV] terraform apply 완료"
}

# ── terraform destroy ─────────────────────────────────────────
tf_destroy() {
  warn "[$ENV] terraform destroy를 실행합니다. 모든 리소스가 삭제됩니다."
  read -rp "계속하려면 '${ENV}' 를 입력하세요: " confirm
  [[ "$confirm" == "$ENV" ]] || { info "취소됨."; exit 0; }

  info "[$ENV] terraform destroy..."
  terraform -chdir="$TF_DIR" destroy -auto-approve
  success "[$ENV] terraform destroy 완료"
}

# ── ACM 인증서 ARN 가져오기 ───────────────────────────────────
get_acm_cert_arn() {
  info "[$ENV] acm_certificate_arn 조회 중..."
  local arn
  arn=$(terraform -chdir="$TF_DIR" output -raw acm_certificate_arn 2>/dev/null) \
    || die "acm_certificate_arn output 조회 실패. terraform apply가 완료됐는지 확인하세요."
  [[ "$arn" == arn:aws:acm:* ]] \
    || die "올바른 ACM ARN 형식이 아닙니다: $arn"
  echo "$arn"
}

# ── ingress.yaml ACM ARN 치환 후 적용 ─────────────────────────
apply_ingress_https() {
  local cert_arn="$1"
  sed "s|REPLACE_WITH_ACM_CERT_ARN|${cert_arn}|g" \
    "$INGRESS_TMPL" > "$INGRESS_TMP"
  success "ingress.yaml ACM ARN 치환 완료"
  info "  ARN: $cert_arn"

  info "[$ENV] HTTPS Ingress 적용..."
  kubectl apply -f "$INGRESS_TMP"
  success "[$ENV] Ingress HTTPS 적용 완료"

  rm -f "$INGRESS_TMP"
}

# ── Intermediate CA ARN 가져오기 ──────────────────────────────
get_intermediate_ca_arn() {
  info "[$ENV] intermediate_ca_arn 조회 중..."
  local arn
  arn=$(terraform -chdir="$TF_DIR" output -raw intermediate_ca_arn 2>/dev/null) \
    || die "intermediate_ca_arn output 조회 실패. terraform apply가 완료됐는지 확인하세요."
  [[ "$arn" == arn:aws:acm-pca:* ]] \
    || die "올바른 ARN 형식이 아닙니다: $arn"
  echo "$arn"
}

# ── cluster-issuer.yaml ARN 치환 후 임시 파일 생성 ────────────
patch_cluster_issuer() {
  local arn="$1"
  sed "s|REPLACE_WITH_INTERMEDIATE_CA_ARN|${arn}|g" \
    "$CLUSTER_ISSUER_TMPL" > "$CLUSTER_ISSUER_TMP"
  success "cluster-issuer.yaml ARN 치환 완료"
  info "  ARN: $arn"
  info "  임시 파일: $CLUSTER_ISSUER_TMP"
}

# ── kubeconfig 업데이트 ───────────────────────────────────────
update_kubeconfig() {
  local cluster_name="fin-${ENV}-eks"
  local region="ap-northeast-2"
  info "[$ENV] kubeconfig 업데이트 (클러스터: ${cluster_name})..."
  aws eks update-kubeconfig \
    --name "$cluster_name" \
    --region "$region" \
    --alias "$cluster_name" 2>/dev/null \
    || warn "kubeconfig 업데이트 실패. 이미 설정되어 있으면 무시해도 됩니다."
}

# ── PKI kubectl apply ─────────────────────────────────────────
kubectl_apply_pki() {
  local arn="$1"

  patch_cluster_issuer "$arn"
  update_kubeconfig

  info "[$ENV] AWSPCAClusterIssuer 적용..."
  kubectl apply -f "$CLUSTER_ISSUER_TMP"

  info "[$ENV] ClusterIssuer Ready 대기 (최대 60초)..."
  local issuer_name="fin-${ENV}-pca-issuer"
  local deadline=$((SECONDS + 60))
  while [[ $SECONDS -lt $deadline ]]; do
    local ready
    ready=$(kubectl get awspcaclusterissuer "$issuer_name" \
      -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null || true)
    [[ "$ready" == "True" ]] && { success "ClusterIssuer Ready"; break; }
    sleep 5
    info "  대기 중... ($((deadline - SECONDS))초 남음)"
  done

  info "[$ENV] Certificate 적용..."
  kubectl apply -f "${PKI_DIR}/certificate.yaml"

  info "[$ENV] cert-manager 인증서 발급 대기 (최대 90초)..."
  local deadline2=$((SECONDS + 90))
  while [[ $SECONDS -lt $deadline2 ]]; do
    local ready
    ready=$(kubectl get certificate vuln-bank-tls -n default \
      -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null || true)
    [[ "$ready" == "True" ]] && { success "Certificate 발급 완료"; break; }
    sleep 5
    info "  발급 대기 중... ($((deadline2 - SECONDS))초 남음)"
  done

  info "[$ENV] NetworkPolicy 적용..."
  kubectl apply -f "${PKI_DIR}/network-policy.yaml"
  success "[$ENV] NetworkPolicy 적용 완료"

  if [[ -f "${VULN_BANK_DIR}/deployment.yaml" ]]; then
    info "[$ENV] vuln-bank Deployment 적용..."
    kubectl apply -f "${VULN_BANK_DIR}/deployment.yaml"
    success "[$ENV] vuln-bank Deployment 적용 완료"
  else
    warn "vuln-bank deployment.yaml이 없습니다: ${VULN_BANK_DIR}/deployment.yaml"
  fi

  # 임시 파일 정리
  rm -f "$CLUSTER_ISSUER_TMP"
}

# ── 배포 결과 요약 ────────────────────────────────────────────
print_summary() {
  local arn="$1"
  echo ""
  echo -e "${GREEN}══════════════════════════════════════════${NC}"
  echo -e "${GREEN}  [$ENV] PKI/mTLS + HTTPS 배포 완료${NC}"
  echo -e "${GREEN}══════════════════════════════════════════${NC}"
  echo "  ACM Certificate ARN : ${CERT_ARN}"
  echo "  Intermediate CA ARN : $arn"
  echo "  Ingress             : kubectl get ingress fintech-ingress -n default"
  echo "  ClusterIssuer       : kubectl get awspcaclusterissuer fin-${ENV}-pca-issuer"
  echo "  Certificate         : kubectl describe certificate vuln-bank-tls -n default"
  echo "  Secret              : kubectl get secret vuln-bank-tls-secret -n default"
  echo "  NetworkPolicy       : kubectl get networkpolicy -n default"
  echo ""
}

# ── 메인 ─────────────────────────────────────────────────────
check_deps

case "$CMD" in
  apply)
    tf_apply
    CERT_ARN=$(get_acm_cert_arn)
    apply_ingress_https "$CERT_ARN"
    ARN=$(get_intermediate_ca_arn)
    kubectl_apply_pki "$ARN"
    print_summary "$ARN"
    ;;
  destroy)
    tf_destroy
    ;;
  pki)
    CERT_ARN=$(get_acm_cert_arn)
    apply_ingress_https "$CERT_ARN"
    ARN=$(get_intermediate_ca_arn)
    kubectl_apply_pki "$ARN"
    print_summary "$ARN"
    ;;
esac
