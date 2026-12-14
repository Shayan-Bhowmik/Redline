terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

module "website_cdn" {
  source = "terraform-aws-modules/cloudfront/aws"
}

module "network" {
  source = "git::https://github.com/example-org/terraform-network.git"
}

resource "aws_s3_bucket" "assets" {
  bucket = "example-public-assets"
  tags = {
    Owner = "web"
  }
}

resource "aws_s3_bucket_acl" "assets" {
  bucket = aws_s3_bucket.assets.id
  acl    = "public-read"
}

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = false
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_db_instance" "reporting" {
  engine              = "postgres"
  instance_class      = "db.t4g.micro"
  allocated_storage   = 20
  storage_encrypted   = true
  publicly_accessible = true
  username            = "reporting"
  password            = var.reporting_password
  tags = {
    Owner       = "data"
    Environment = "prod"
  }
}

resource "aws_ebs_volume" "scratch" {
  availability_zone = "eu-west-1a"
  size              = 50
  encrypted         = false
  tags = {
    Owner       = "data"
    Environment = "prod"
  }
}
