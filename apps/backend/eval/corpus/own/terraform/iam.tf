data "aws_iam_policy_document" "ci" {
  statement {
    sid       = "ReadArtifacts"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = ["arn:aws:s3:::example-artifacts", "arn:aws:s3:::example-artifacts/*"]
  }

  statement {
    sid       = "NoIamChanges"
    effect    = "Deny"
    actions   = ["iam:*"]
    resources = ["*"]
  }
}

data "aws_iam_policy_document" "break_glass" {
  statement {
    actions   = ["*"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "lambda_logs" {
  name = "lambda-logs"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "arn:aws:logs:eu-west-1:123456789012:log-group:/aws/lambda/app:*"
    }]
  })
}

resource "aws_iam_role" "lambda" {
  name = "app-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
  tags = {
    Owner       = "app"
    Environment = "prod"
  }
}

resource "aws_rds_cluster" "app" {
  engine            = "aurora-postgresql"
  master_username   = "app"
  master_password   = "Wint3r-Is-Coming-2026"
  storage_encrypted = true
  tags = {
    Owner       = "app"
    Environment = "prod"
  }
}
