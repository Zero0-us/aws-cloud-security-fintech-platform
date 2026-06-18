resource "aws_db_subnet_group" "this" {
  name       = "fin-${var.env_name}-db-group"
  subnet_ids = var.db_subnet_ids

  tags = {
    Name = "fin-${var.env_name}-db-group"
  }
}

# [보안] SSL 강제 적용 파라미터 그룹
resource "aws_db_parameter_group" "this" {
  name        = "fin-${var.env_name}-pg16-ssl"
  family      = "postgres16"
  description = "fin-${var.env_name} PostgreSQL 16 — SSL enforced"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "immediate"
  }

  tags = {
    Name = "fin-${var.env_name}-pg16-ssl"
  }
}

# [CA-15] RDS CloudWatch 로그 그룹 사전 생성 — KMS 암호화 적용
# RDS가 자동 생성하면 KMS를 지정할 수 없으므로 Terraform이 먼저 생성
resource "aws_cloudwatch_log_group" "rds_postgresql" {
  name              = "/aws/rds/instance/fin-${var.env_name}-db/postgresql"
  retention_in_days = 90
  kms_key_id        = aws_kms_key.rds.arn

  tags = { Name = "fin-${var.env_name}-rds-postgresql-logs" }
}

resource "aws_cloudwatch_log_group" "rds_upgrade" {
  name              = "/aws/rds/instance/fin-${var.env_name}-db/upgrade"
  retention_in_days = 90
  kms_key_id        = aws_kms_key.rds.arn

  tags = { Name = "fin-${var.env_name}-rds-upgrade-logs" }
}

resource "aws_db_instance" "this" {
  identifier        = "fin-${var.env_name}-db"
  allocated_storage = 20
  storage_type      = "gp3"
  engine            = "postgres"
  engine_version    = "16"
  instance_class    = "db.t3.micro"

  db_name  = "vulnerable_bank"
  username = "postgres"
  password = aws_secretsmanager_secret_version.db_password.secret_string
  port     = 5432

  multi_az               = var.is_prod_deployment
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [var.db_sg_id]
  parameter_group_name   = aws_db_parameter_group.this.name

  publicly_accessible = false
  skip_final_snapshot = false
  deletion_protection = true

  storage_encrypted = true
  kms_key_id        = aws_kms_key.rds.arn

  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  tags = {
    Name    = "fin-${var.env_name}-db"
    Service = "vuln-bank"
    Engine  = "postgresql"
  }

  depends_on = [
    aws_cloudwatch_log_group.rds_postgresql,
    aws_cloudwatch_log_group.rds_upgrade,
  ]
}
