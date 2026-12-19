"""TF001-TF006 fixtures. Bad fixtures mark every line that must be reported with
`# expect TF00x`; the test requires exactly those (rule, line) pairs."""

import re
from textwrap import dedent

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redline.analysis import Registry, RuleSettings, SourceFile
from redline.analyzers.terraform import TerraformAnalyzer

PATH = "infra/main.tf"
TAGS = frozenset({"Owner", "Environment"})


def findings(src: str, required_tags: frozenset[str] = frozenset()) -> set[tuple[str, int]]:
    analyzer = TerraformAnalyzer(required_tags)
    return {(f.rule_id, f.line) for f in analyzer.analyze(SourceFile(PATH, None, src))}


def marked(src: str) -> set[tuple[str, int]]:
    return {
        (rule, n)
        for n, line in enumerate(src.split("\n"), start=1)
        for rule in re.findall(r"expect (TF00\d)", line)
    }


def tf(text: str) -> str:
    return dedent(text).lstrip("\n")


BAD = {
    "TF001 open ingress": tf("""
        resource "aws_security_group" "web" {
          name = "web"
          ingress {
            from_port   = 22
            to_port     = 22
            protocol    = "tcp"
            cidr_blocks = ["10.0.0.0/8", "0.0.0.0/0"]  # expect TF001
          }
          ingress {
            from_port        = 0
            to_port          = 0
            protocol         = "-1"
            ipv6_cidr_blocks = ["::/0"]  # expect TF001
          }
          ingress {
            from_port   = 443
            to_port     = 443
            protocol    = "tcp"
            cidr_blocks = ["0.0.0.0/0"]
          }
        }

        resource "aws_security_group_rule" "db" {
          type              = "ingress"
          from_port         = 5000
          to_port           = 6000
          protocol          = "tcp"
          cidr_blocks       = ["0.0.0.0/0"]  # expect TF001
          security_group_id = aws_security_group.web.id
        }

        resource "aws_vpc_security_group_ingress_rule" "rdp" {
          security_group_id = aws_security_group.web.id
          cidr_ipv4         = "0.0.0.0/0"  # expect TF001
          from_port         = 3389
          to_port           = 3389
          ip_protocol       = "tcp"
        }

        resource "aws_vpc_security_group_ingress_rule" "everything" {
          security_group_id = aws_security_group.web.id
          cidr_ipv6         = "::/0"  # expect TF001
          ip_protocol       = "-1"
        }
    """),
    "TF002 wildcard IAM": tf("""
        data "aws_iam_policy_document" "admin" {
          statement {
            actions   = ["*"]  # expect TF002
            resources = ["*"]  # expect TF002
          }
          statement {
            effect    = "Deny"
            actions   = ["*"]
            resources = ["*"]
          }
          statement {
            actions   = ["s3:*"]  # expect TF002
            resources = ["arn:aws:s3:::bucket/*"]
          }
        }

        resource "aws_iam_policy" "p" {
          name = "p"
          policy = jsonencode({
            Version = "2012-10-17"
            Statement = [{
              Effect   = "Allow"
              Action   = ["s3:GetObject", "*"]  # expect TF002
              Resource = "arn:aws:s3:::bucket/*"
            }]
          })
        }

        resource "aws_iam_role_policy" "q" {
          role   = "r"
          policy = <<EOF
        {"Statement": [{"Action": "ec2:Describe*", "Resource": "*"}]}  # expect TF002
        EOF
        }

        resource "aws_iam_role" "r" {
          name = "r"
          inline_policy {
            name   = "all"
            policy = jsonencode({ Statement = [{ Action = "*" }] })  # expect TF002
          }
        }
    """),
    "TF003 public or unencrypted storage": tf("""
        resource "aws_s3_bucket_acl" "a" {
          bucket = "b"
          acl    = "public-read"  # expect TF003
        }

        resource "aws_s3_bucket_public_access_block" "b" {
          bucket                  = "b"
          block_public_acls       = true
          block_public_policy     = false  # expect TF003
          ignore_public_acls      = false
          restrict_public_buckets = true
        }

        resource "aws_db_instance" "db" {
          engine              = "postgres"
          publicly_accessible = true  # expect TF003
          storage_encrypted   = false  # expect TF003
        }

        resource "aws_rds_cluster" "c" {  # expect TF003
          engine = "aurora-postgresql"
        }

        resource "aws_ebs_volume" "v" {
          size      = 10
          encrypted = false  # expect TF003
        }

        resource "aws_instance" "i" {
          ami = "ami-123"
          root_block_device {
            encrypted = false  # expect TF003
          }
        }
    """),
    "TF004 hardcoded secrets": tf("""
        provider "github" {
          token = "Gh0stT0kenValue1234"  # expect TF004
        }

        resource "aws_db_instance" "db" {
          storage_encrypted = true
          password          = "Pr0d-Db-Passw0rd!2024"  # expect TF004
        }

        variable "db_password" {
          type    = string
          default = "Sup3rS3cretDefault"  # expect TF004
        }

        variable "api" {
          sensitive = true
          default   = "abcd-ef12-3456"  # expect TF004
        }

        locals {
          secret_key = "LocalSecretValue99"  # expect TF004
        }
    """),
    "TF005 unpinned providers and modules": tf("""
        terraform {
          required_providers {
            aws = {  # expect TF005
              source = "hashicorp/aws"
            }
            random = {
              source  = "hashicorp/random"
              version = "~> 3.6"
            }
            null = "~> 3.0"
          }
        }

        module "vpc" {  # expect TF005
          source = "terraform-aws-modules/vpc/aws"
        }

        module "pinned" {
          source  = "terraform-aws-modules/vpc/aws"
          version = "5.8.1"
        }

        module "git" {
          source = "git::https://github.com/org/mod.git"  # expect TF005
        }

        module "git_pinned" {
          source = "git::https://github.com/org/mod.git?ref=v1.2.0"
        }

        module "local" {
          source = "./modules/x"
        }
    """),
}

TF006_SRC = tf("""
    provider "aws" {
      default_tags {
        tags = { Environment = "prod" }
      }
    }

    resource "aws_s3_bucket" "logs" {
      bucket = "logs"
      tags = {  # expect TF006
        Name = "logs"
      }
    }

    resource "aws_instance" "web" {  # expect TF006
      ami = "ami-1"
    }

    resource "aws_vpc" "main" {
      cidr_block = "10.0.0.0/16"
      tags       = { Owner = "team" }
    }

    resource "aws_s3_bucket_policy" "p" {
      bucket = "logs"
      policy = "{}"
    }

    resource "aws_subnet" "s" {
      vpc_id = "x"
      tags   = var.tags
    }
""")

HARDENED = tf("""
    terraform {
      required_version = ">= 1.6"
      required_providers {
        aws = {
          source  = "hashicorp/aws"
          version = "~> 5.0"
        }
      }
    }

    provider "aws" {
      region = "eu-west-1"
      default_tags {
        tags = { Owner = "platform", Environment = "prod" }
      }
    }

    variable "db_password" {
      type      = string
      sensitive = true
    }

    variable "password_length" {
      default = 32
    }

    resource "aws_security_group" "web" {
      name = "web"
      ingress {
        from_port   = 443
        to_port     = 443
        protocol    = "tcp"
        cidr_blocks = ["0.0.0.0/0"]
      }
      ingress {
        from_port   = 22
        to_port     = 22
        protocol    = "tcp"
        cidr_blocks = ["10.0.0.0/8"]
      }
      ingress {
        from_port   = var.port
        to_port     = var.port
        protocol    = "tcp"
        cidr_blocks = ["0.0.0.0/0"]
      }
    }

    data "aws_iam_policy_document" "read" {
      statement {
        actions   = ["s3:GetObject", "s3:ListBucket"]
        resources = ["arn:aws:s3:::logs", "arn:aws:s3:::logs/*"]
      }
    }

    resource "aws_s3_bucket_public_access_block" "logs" {
      bucket                  = "logs"
      block_public_acls       = true
      block_public_policy     = true
      ignore_public_acls      = true
      restrict_public_buckets = true
    }

    resource "aws_db_instance" "db" {
      engine                 = "postgres"
      storage_encrypted      = true
      publicly_accessible    = false
      password               = var.db_password
      secret_arn_placeholder = "arn:aws:secretsmanager:eu-west-1:1:secret:x"
      master_password_wo_version = 1
    }

    resource "aws_rds_cluster" "serverless" {
      engine      = "aurora-postgresql"
      engine_mode = "serverless"
    }

    resource "aws_db_instance" "replica" {
      replicate_source_db = aws_db_instance.db.identifier
    }

    resource "aws_ebs_volume" "v" {
      size      = 10
      encrypted = true
    }

    resource "aws_ssm_parameter" "p" {
      name  = "/app/token_path"
      type  = "SecureString"
      value = var.token
    }

    resource "aws_iam_user" "u" {
      name = "deploy"
    }

    resource "random_password" "p" {
      length = 32
    }

    module "vpc" {
      source  = "terraform-aws-modules/vpc/aws"
      version = "~> 5.8"
    }

    module "local" {
      source = "../modules/network"
    }

    module "local_nested" {
      source = "./modules/net/aws"
    }

    locals {
      api_key = "changeme-placeholder"
      db_password_secret_name = "prod/db-credentials"
      token   = "${var.prefix}-token"
    }
""")


@pytest.mark.parametrize("src", BAD.values(), ids=BAD.keys())
def test_bad_fixture_reports_exactly_the_marked_lines(src: str) -> None:
    assert marked(src), "fixture has no expectations"
    assert findings(src) == marked(src)


def test_tf006_reports_missing_required_tags() -> None:
    assert findings(TF006_SRC, TAGS) == marked(TF006_SRC)


def test_tf006_off_without_required_tags() -> None:
    assert findings(TF006_SRC) == set()


def test_hardened_file_is_clean_even_with_required_tags() -> None:
    assert findings(HARDENED, TAGS) == set()


def test_secret_messages_are_redacted() -> None:
    for finding in TerraformAnalyzer().analyze(
        SourceFile(PATH, None, BAD["TF004 hardcoded secrets"])
    ):
        assert "Pr0d-Db-Passw0rd!2024" not in finding.message
        assert "Sup3rS3cretDefault" not in finding.message
        assert "characters)" in finding.message


@pytest.mark.parametrize(
    "content",
    [
        None,
        'resource "aws_s3_bucket" "b" {',  # unclosed block
        "a = = 1",
        "}}}",
        'resource "a" "b" { x = "${" }',
        "x = " + "[" * 3000 + "]" * 3000,  # deeply nested
        BAD["TF001 open ingress"][:200],  # a file cut off mid-way
        "",
        "\x00\x01 binary-ish",
    ],
)
def test_invalid_hcl_never_crashes(content: str | None) -> None:
    assert TerraformAnalyzer(TAGS).analyze(SourceFile(PATH, None, content)) == []


@settings(max_examples=300, deadline=None)
@given(text=st.text(alphabet='resource "aws_s3_bucket" {}=[]#\n\tx01 ', max_size=200))
def test_arbitrary_text_never_crashes(text: str) -> None:
    TerraformAnalyzer(TAGS).analyze(SourceFile(PATH, None, text))


def test_registry_runs_it_only_on_tf_files() -> None:
    registry = Registry()
    registry.register(TerraformAnalyzer())
    src = BAD["TF003 public or unencrypted storage"]
    assert len(registry.run(SourceFile(PATH, None, src), RuleSettings())) == 7
    assert registry.run(SourceFile("infra/main.tf.json", None, src), RuleSettings()) == []


def test_crlf_file() -> None:
    src = BAD["TF005 unpinned providers and modules"]
    assert findings(src.replace("\n", "\r\n")) == marked(src)


def test_tf006_reads_merge_of_literal_maps() -> None:
    """P8-01: `merge({...}, {...})` is fully known; a computed argument keeps it unknown."""
    src = """resource "aws_s3_bucket" "a" {
  tags = merge({ Name = "a" }, { git_repo = "x", nested = { k = "v" } })
}
resource "aws_s3_bucket" "b" {
  tags = merge({ Owner = "me", Environment = "prod" }, { Name = "b" })
}
resource "aws_s3_bucket" "c" {
  tags = merge(var.tags, { Name = "c" })
}
"""
    assert findings(src, TAGS) == {("TF006", 2)}
