## 1. 네트워크 및 환경 식별
variable "env_name" { type = string }
variable "vpc_id" { type = string }
variable "private_subnets" { type = list(string) }
# variable "my_role_arn" { type = string }

variable "cluster_name" {
  type    = string
  default = "fin-prod-eks"
}

variable "cluster_version" {
  type    = string
  default = "1.30"
}

variable "node_instance_types" {
  type    = list(string)
  default = ["t3.small"] # Free Tier 계정 제한 대응
}

variable "node_capacity_type" {
  type    = string
  default = "ON_DEMAND"
}

variable "node_desired_size" { default = 2 } # 2노드로 Pod 분산
variable "node_min_size" { default = 2 }
variable "node_max_size" { default = 4 }
variable "node_disk_size" { default = 20 }

variable "ebs_csi_addon_version" {
  description = "EBS CSI 드라이버 애드온 버전"
  type        = string
  default     = "v1.27.0-eksbuild.1"
}

# KMS 시크릿 암호화 기능 활성화 변수 추가

variable "enable_kms_encryption" {
  description = "EKS Secret 암호화를 위한 KMS CMK 활성화 여부"
  type        = bool
  default     = true # 기본적으로 활성화 (핀테크 보안 규정)
}

variable "region" {
  description = "AWS 리전 정보"
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI 프로필명 (kubeconfig 업데이트 시 사용)"
  type        = string
  default     = "default"
}

variable "node_group_name" {
  description = "EKS 노드 그룹의 이름"
  type        = string
}
variable "access_entries" {
  description = "EKS Access Entries 명단"
  type        = any
  default     = {}
}

variable "public_access_cidrs" {
  description = "EKS API 서버 퍼블릭 엔드포인트 접근 허용 CIDR 목록. 배포/운영 담당자 IP로 제한 (PG-05)"
  type        = list(string)
}