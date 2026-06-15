variable "env_name" {
  description = "환경 이름 (stg, prod)"
  type        = string
}

# ── CA 계층 구조 ──────────────────────────────────────────────

variable "root_ca_common_name" {
  description = "Root CA의 Common Name (인증서 Subject CN)"
  type        = string
  default     = "Fintech Root CA"
}

variable "intermediate_ca_common_name" {
  description = "Intermediate CA의 Common Name"
  type        = string
  default     = "Fintech Intermediate CA"
}

variable "organization" {
  description = "인증서 Subject Organization"
  type        = string
  default     = "Fintech Platform"
}

variable "organizational_unit" {
  description = "인증서 Subject Organizational Unit"
  type        = string
  default     = "Security"
}

variable "country" {
  description = "인증서 Subject Country (ISO 3166-1 alpha-2)"
  type        = string
  default     = "KR"
}

variable "state" {
  description = "인증서 Subject State or Province"
  type        = string
  default     = "Seoul"
}

variable "locality" {
  description = "인증서 Subject Locality (City)"
  type        = string
  default     = "Seoul"
}

# ── 유효기간 ──────────────────────────────────────────────────

variable "root_ca_validity_years" {
  description = "Root CA 인증서 유효기간 (년). 오프라인 신뢰 앵커이므로 장기 설정."
  type        = number
  default     = 10
}

variable "intermediate_ca_validity_years" {
  description = "Intermediate CA 인증서 유효기간 (년). cert-manager가 실제 발급에 사용."
  type        = number
  default     = 3
}

# ── CRL 설정 ──────────────────────────────────────────────────

variable "crl_expiration_days" {
  description = "CRL(인증서 해지 목록) 갱신 주기 (일)"
  type        = number
  default     = 7
}
