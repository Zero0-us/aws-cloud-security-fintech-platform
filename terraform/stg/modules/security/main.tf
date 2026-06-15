resource "aws_security_group" "alb_sg" {
  name        = "fin-${var.env_name}-alb-sg"
  description = "Security group for public Application Load Balancer"
  vpc_id      = var.vpc_id

  ingress {
    description = "Public HTTP"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "Public HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # [CA-06] egress allowlist — ALB는 app 파드(5000)로만 트래픽 전달
  egress {
    description     = "Forward to app pods"
    from_port       = 5000
    to_port         = 5000
    protocol        = "tcp"
    security_groups = [aws_security_group.app_sg.id]
  }

  tags = {
    Name = "fin-${var.env_name}-alb-sg"
  }
}

resource "aws_security_group" "app_sg" {
  name        = "fin-${var.env_name}-app-sg"
  description = "Security group for vuln-bank application traffic"
  vpc_id      = var.vpc_id

  ingress {
    description     = "vuln-bank Flask web/API"
    from_port       = 5000
    to_port         = 5000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb_sg.id]
  }

  # [CA-06] egress allowlist — RDS·DNS·AWS API만 허용
  egress {
    description     = "PostgreSQL to RDS"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.db_sg.id]
  }

  egress {
    description = "HTTPS to AWS APIs (ECR, Secrets Manager, KMS, ACM PCA)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "DNS (UDP)"
    from_port   = 53
    to_port     = 53
    protocol    = "udp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "DNS (TCP)"
    from_port   = 53
    to_port     = 53
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "fin-${var.env_name}-app-sg"
  }
}

resource "aws_security_group" "db_sg" {
  name        = "fin-${var.env_name}-db-sg"
  description = "Security group for private PostgreSQL RDS"
  vpc_id      = var.vpc_id

  ingress {
    description = "PostgreSQL from EKS private subnets"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = var.app_cidr_blocks
  }

  # [CA-06] egress allowlist — AWS 관리형 API(CloudWatch, KMS)만 허용
  egress {
    description = "HTTPS to AWS APIs (CloudWatch Logs, KMS)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "fin-${var.env_name}-db-sg"
  }
}
