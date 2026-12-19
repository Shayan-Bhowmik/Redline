"""TF001-TF006: Terraform files (ADR-003).

python-hcl2 parses the file into a Lark tree; a small Block/Attr model keeps each block's and
attribute's line and the source text of each value. Values are read as literals only: anything
computed (variables, functions, interpolation) is unknown and never reported.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

import hcl2
from lark import Token, Tree
from lark.exceptions import LarkError

from redline.analysis import Finding, SourceFile
from redline.analyzers.secrets import is_placeholder, redact

ANYWHERE = {"0.0.0.0/0", "::/0"}
SENSITIVE_PORTS = {
    22: "SSH",
    3389: "RDP",
    3306: "MySQL",
    5432: "PostgreSQL",
    1433: "SQL Server",
    1521: "Oracle",
    27017: "MongoDB",
    6379: "Redis",
    9200: "Elasticsearch",
    2379: "etcd",
}
PUBLIC_ACLS = {"public-read", "public-read-write"}
BLOCK_PUBLIC_FLAGS = (
    "block_public_acls",
    "block_public_policy",
    "ignore_public_acls",
    "restrict_public_buckets",
)
POLICY_RESOURCES = {
    "aws_iam_policy",
    "aws_iam_role_policy",
    "aws_iam_user_policy",
    "aws_iam_group_policy",
    "aws_iam_role",
}
POLICY_KEY = re.compile(r'"?\b(Action|Resource)"?\s*[:=]\s*(\[[^\]]*\]|"[^"]*")')
QUOTED = re.compile(r'"([^"]*)"')
SENSITIVE_NAME = re.compile(
    r"(?:^|_)(?:password|passwd|secret|token|secret_key|access_key|private_key|api_key)(?:$|_)"
)
NOT_A_VALUE = (
    "_arn",
    "_id",
    "_name",
    "_length",
    "_policy",
    "_version",
    "_type",
    "_path",
    "_enabled",
    "_count",
)
TAGGABLE = {
    "aws_instance",
    "aws_s3_bucket",
    "aws_db_instance",
    "aws_rds_cluster",
    "aws_vpc",
    "aws_subnet",
    "aws_security_group",
    "aws_lb",
    "aws_ebs_volume",
    "aws_lambda_function",
    "aws_dynamodb_table",
    "aws_ecs_cluster",
    "aws_eks_cluster",
    "aws_iam_role",
    "aws_kms_key",
    "aws_sqs_queue",
    "aws_sns_topic",
    "aws_cloudwatch_log_group",
}
TAG_KEY = re.compile(r'(?:^|[{,\s])"?([A-Za-z_][\w.:/-]*)"?\s*=(?!=)')


@dataclass
class Attr:
    name: str
    line: int
    text: str  # the value's source text


@dataclass
class Block:
    kind: str
    labels: list[str]
    line: int
    attrs: dict[str, Attr] = field(default_factory=dict)
    blocks: list["Block"] = field(default_factory=list)

    def nested(self, kind: str) -> list["Block"]:
        return [b for b in self.blocks if b.kind == kind]

    def walk(self) -> Iterator["Block"]:
        yield self
        for block in self.blocks:
            yield from block.walk()


def literal(text: str) -> object:
    """A string, number, bool or list of those written literally; None for anything computed."""
    text = text.strip()
    if text in ("true", "false"):
        return text == "true"
    if "${" in text or "%{" in text:
        return None
    try:
        return json.loads(re.sub(r",\s*\]", "]", text))
    except ValueError:
        return None


def strings(text: str) -> list[str]:
    value = literal(text)
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def literal_maps(text: str) -> str | None:
    """The text of the tag maps: `{...}` itself, or `merge({...}, {...})` when every argument is
    a literal map (P8-01). None when any part is computed (`var.tags`, `local.x`, functions)."""
    text = text.strip()
    if text.startswith("{"):
        return text
    if not (text.startswith("merge(") and text.endswith(")")):
        return None
    args, depth, start = [], 0, len("merge(")
    for i, char in enumerate(text[start:-1], start):
        if char in "{([":
            depth += 1
        elif char in "})]":
            depth -= 1
        elif char == "," and depth == 0:
            args.append(text[start:i])
            start = i + 1
    args.append(text[start:-1])
    maps = [a.strip() for a in args if a.strip()]
    if not maps or not all(m.startswith("{") and m.endswith("}") for m in maps):
        return None
    return "\n".join(maps)


def parse(source: str) -> list[Block]:
    tree = hcl2.parses_to_tree(source)
    # The top-level body (find_data would return the innermost body first).
    body = next((c for c in tree.children if isinstance(c, Tree) and c.data == "body"), None)
    return _body(body, source)[1] if body is not None else []


def _tree(node: Tree[Token] | Token) -> Tree[Token]:
    if not isinstance(node, Tree):
        raise ValueError("unexpected HCL tree shape")
    return node


def _body(body: Tree[Token], source: str) -> tuple[dict[str, Attr], list[Block]]:
    attrs: dict[str, Attr] = {}
    blocks: list[Block] = []
    for child in body.children:
        if not isinstance(child, Tree):
            continue
        if child.data == "attribute":
            name = str(_tree(child.children[0]).children[0])
            expr = _tree(child.children[-1])
            text = source[expr.meta.start_pos : expr.meta.end_pos]
            attrs[name] = Attr(name, child.meta.line, text)
        elif child.data == "block":
            kind = str(_tree(child.children[0]).children[0])
            labels = [
                source[c.meta.start_pos : c.meta.end_pos].strip('"')
                for c in child.children[1:]
                if isinstance(c, Tree) and c.data in ("string", "identifier")
            ]
            inner = next(
                (c for c in child.children if isinstance(c, Tree) and c.data == "body"), None
            )
            block = Block(kind, labels, child.meta.line)
            if inner is not None:
                block.attrs, block.blocks = _body(inner, source)
            blocks.append(block)
    return attrs, blocks


class TerraformAnalyzer:
    name = "terraform"
    rules = frozenset({"TF001", "TF002", "TF003", "TF004", "TF005", "TF006"})

    def __init__(self, required_tags: frozenset[str] = frozenset()) -> None:
        self.required_tags = required_tags  # from repository settings; empty: TF006 never fires

    def analyze(self, file: SourceFile) -> list[Finding]:
        if file.content is None:
            return []
        try:
            blocks = parse(file.content)
        except (LarkError, RecursionError, ValueError, IndexError, AttributeError):
            return []  # invalid HCL: `terraform validate` will say so; never crash the review
        review = _Review(file.path, blocks, self.required_tags)
        return list(review.findings())


class _Review:
    def __init__(self, path: str, blocks: list[Block], required_tags: frozenset[str]) -> None:
        self.path, self.blocks, self.required_tags = path, blocks, required_tags
        self.resources = [b for b in blocks if b.kind == "resource" and len(b.labels) == 2]

    def finding(self, rule: str, line: int, message: str, suggestion: str) -> Finding:
        return Finding.of(rule, self.path, line, message, suggestion)

    def of_type(self, *types: str) -> Iterator[Block]:
        return (b for b in self.resources if b.labels[0] in types)

    def findings(self) -> Iterator[Finding]:
        yield from self.open_ingress()
        yield from self.wildcard_iam()
        yield from self.public_or_unencrypted_storage()
        yield from self.hardcoded_secrets()
        yield from self.unpinned_versions()
        yield from self.missing_tags()

    # TF001 -------------------------------------------------------------------------------
    def open_ingress(self) -> Iterator[Finding]:
        rules: list[tuple[Block, str, str]] = []  # (rule block, protocol attribute, cidr attrs)
        for sg in self.of_type("aws_security_group"):
            rules += [(r, "protocol", "cidr_blocks ipv6_cidr_blocks") for r in sg.nested("ingress")]
        for r in self.of_type("aws_security_group_rule"):
            if literal(r.attrs["type"].text if "type" in r.attrs else "") == "ingress":
                rules.append((r, "protocol", "cidr_blocks ipv6_cidr_blocks"))
        rules += [
            (r, "ip_protocol", "cidr_ipv4 cidr_ipv6")
            for r in self.of_type("aws_vpc_security_group_ingress_rule")
        ]
        for rule, protocol_attr, cidr_attrs in rules:
            ports = self.exposed_ports(rule, protocol_attr)
            for name in cidr_attrs.split():
                attr = rule.attrs.get(name)
                if attr and ports and ANYWHERE & set(strings(attr.text)):
                    yield self.finding(
                        "TF001",
                        attr.line,
                        f"Ingress from the whole internet on {ports}.",
                        "Allow only known address ranges, or reach the host through a VPN, "
                        "bastion or AWS Systems Manager.",
                    )
                    break

    def exposed_ports(self, rule: Block, protocol_attr: str) -> str:
        """Names of sensitive ports the rule opens, or "" if none or unknown."""
        protocol = literal(rule.attrs[protocol_attr].text) if protocol_attr in rule.attrs else None
        low = literal(rule.attrs["from_port"].text) if "from_port" in rule.attrs else None
        high = literal(rule.attrs["to_port"].text) if "to_port" in rule.attrs else None
        if str(protocol) in ("-1", "all"):
            return "all ports"
        if not isinstance(low, int) or not isinstance(high, int):
            return ""
        if low == 0 and high in (0, 65535):
            return "all ports"
        hit = [f"{name} ({port})" for port, name in SENSITIVE_PORTS.items() if low <= port <= high]
        return ", ".join(hit)

    # TF002 -------------------------------------------------------------------------------
    def wildcard_iam(self) -> Iterator[Finding]:
        for doc in self.blocks:
            if doc.kind == "data" and doc.labels[:1] == ["aws_iam_policy_document"]:
                for statement in doc.nested("statement"):
                    effect = statement.attrs.get("effect")
                    if effect and literal(effect.text) == "Deny":
                        continue
                    yield from self.wildcards(statement.attrs.get("actions"), "Action")
                    yield from self.wildcards(statement.attrs.get("resources"), "Resource")
        for resource in self.of_type(*POLICY_RESOURCES):
            for block in resource.walk():
                policy = block.attrs.get("policy")
                if policy is None:
                    continue
                for match in POLICY_KEY.finditer(policy.text):
                    values = QUOTED.findall(match[2])
                    if self.is_wildcard(match[1], values):
                        line = policy.line + policy.text[: match.start()].count("\n")
                        yield self.wildcard_finding(match[1], line)

    def wildcards(self, attr: Attr | None, key: str) -> Iterator[Finding]:
        if attr and self.is_wildcard(key, strings(attr.text)):
            yield self.wildcard_finding(key, attr.line)

    @staticmethod
    def is_wildcard(key: str, values: list[str]) -> bool:
        if key == "Action":
            return any(v == "*" or v.endswith(":*") for v in values)
        return "*" in values

    def wildcard_finding(self, key: str, line: int) -> Finding:
        what = "every action" if key == "Action" else "every resource"
        return self.finding(
            "TF002",
            line,
            f"IAM policy statement allows {what} (`*`).",
            "List the specific actions and resource ARNs the workload needs.",
        )

    # TF003 -------------------------------------------------------------------------------
    def public_or_unencrypted_storage(self) -> Iterator[Finding]:
        for b in self.of_type("aws_s3_bucket", "aws_s3_bucket_acl"):
            acl = b.attrs.get("acl")
            if acl and literal(acl.text) in PUBLIC_ACLS:
                yield self.finding(
                    "TF003",
                    acl.line,
                    f"S3 bucket ACL `{literal(acl.text)}` makes objects public.",
                    "Use `private` and grant access with IAM or bucket policies.",
                )
        for b in self.of_type(
            "aws_s3_bucket_public_access_block", "aws_s3_account_public_access_block"
        ):
            off = next(
                (
                    b.attrs[f]
                    for f in BLOCK_PUBLIC_FLAGS
                    if f in b.attrs and literal(b.attrs[f].text) is False
                ),
                None,
            )
            if off:
                yield self.finding(
                    "TF003",
                    off.line,
                    f"S3 public access block has `{off.name} = false`.",
                    "Keep all four public access block settings `true`.",
                )
        for b in self.of_type("aws_db_instance", "aws_rds_cluster"):
            public = b.attrs.get("publicly_accessible")
            if public and literal(public.text) is True:
                yield self.finding(
                    "TF003",
                    public.line,
                    "Database is reachable from the internet (`publicly_accessible = true`).",
                    "Keep databases in private subnets.",
                )
            encrypted = b.attrs.get("storage_encrypted")
            inherits = {"replicate_source_db", "snapshot_identifier"} & b.attrs.keys()
            serverless = "engine_mode" in b.attrs and literal(b.attrs["engine_mode"].text) == (
                "serverless"
            )
            if encrypted and literal(encrypted.text) is False:
                yield self.unencrypted(encrypted.line, "Database storage")
            elif encrypted is None and not inherits and not serverless:
                yield self.unencrypted(b.line, "Database storage (`storage_encrypted` unset)")
        for b in self.of_type("aws_ebs_volume", "aws_instance", "aws_launch_template"):
            for block in b.walk():
                flag = block.attrs.get("encrypted")
                if flag and literal(flag.text) is False:
                    yield self.unencrypted(flag.line, "EBS volume")

    def unencrypted(self, line: int, what: str) -> Finding:
        return self.finding(
            "TF003",
            line,
            f"{what} is not encrypted.",
            "Set encryption on (`storage_encrypted = true` or "
            "`encrypted = true`), optionally with a KMS key.",
        )

    # TF004 -------------------------------------------------------------------------------
    def hardcoded_secrets(self) -> Iterator[Finding]:
        for top in self.blocks:
            if top.kind == "variable":
                default = top.attrs.get("default")
                sensitive = top.attrs.get("sensitive")
                named = bool(top.labels) and self.is_sensitive_name(top.labels[0])
                marked = sensitive is not None and literal(sensitive.text) is True
                if default and (named or marked):
                    yield from self.secret_value(default, f"variable `{top.labels[0]}` default")
                continue
            for block in top.walk():
                for attr in block.attrs.values():
                    if self.is_sensitive_name(attr.name):
                        yield from self.secret_value(attr, f"`{attr.name}`")

    @staticmethod
    def is_sensitive_name(name: str) -> bool:
        name = name.lower()
        return bool(SENSITIVE_NAME.search(name)) and not name.endswith(NOT_A_VALUE)

    def secret_value(self, attr: Attr, where: str) -> Iterator[Finding]:
        value = literal(attr.text)
        # An ARN names a secret stored elsewhere; it is not the secret itself.
        if (
            isinstance(value, str)
            and len(value) >= 4
            and not value.startswith("arn:")
            and not is_placeholder(value)
        ):
            yield self.finding(
                "TF004",
                attr.line,
                f"Hardcoded secret in {where}: {redact(value)}.",
                "Read it from a variable marked `sensitive` without a default, or from a "
                "secrets manager, and rotate the exposed value.",
            )

    # TF005 -------------------------------------------------------------------------------
    def unpinned_versions(self) -> Iterator[Finding]:
        for top in self.blocks:
            if top.kind == "terraform":
                for required in top.nested("required_providers"):
                    for attr in required.attrs.values():
                        pinned = isinstance(literal(attr.text), str) or re.search(
                            r"\bversion\s*=", attr.text
                        )
                        if not pinned:
                            yield self.finding(
                                "TF005",
                                attr.line,
                                f"Provider `{attr.name}` has no version constraint.",
                                'Add `version = "~> X.Y"` so upgrades are deliberate.',
                            )
            elif top.kind == "module" and "source" in top.attrs:
                yield from self.unpinned_module(top)

    def unpinned_module(self, module: Block) -> Iterator[Finding]:
        source_attr = module.attrs["source"]
        source = literal(source_attr.text)
        if not isinstance(source, str) or source.startswith(("./", "../")):
            return
        name = module.labels[0] if module.labels else "module"
        if source.startswith(("git::", "git@", "github.com/", "bitbucket.org/")):
            if "ref=" not in source:
                yield self.finding(
                    "TF005",
                    source_attr.line,
                    f"Module `{name}` follows a branch, not a fixed `ref`.",
                    "Add `?ref=<tag or commit>` to the source.",
                )
        elif re.fullmatch(r"([\w.-]+/)?[\w-]+/[\w-]+/[\w-]+", source) and "version" not in (
            module.attrs
        ):
            yield self.finding(
                "TF005",
                module.line,
                f"Registry module `{name}` has no `version`.",
                'Add `version = "~> X.Y"`.',
            )

    # TF006 -------------------------------------------------------------------------------
    def missing_tags(self) -> Iterator[Finding]:
        if not self.required_tags:
            return
        default_tags: set[str] = set()
        for provider in (b for b in self.blocks if b.kind == "provider"):
            for block in provider.nested("default_tags"):
                if "tags" in block.attrs:
                    default_tags |= set(TAG_KEY.findall(block.attrs["tags"].text))
        for resource in self.resources:
            tags = resource.attrs.get("tags")
            if resource.labels[0] not in TAGGABLE and tags is None:
                continue
            maps = literal_maps(tags.text) if tags is not None else ""
            if maps is None:
                continue  # computed tags (var.tags, merge(var.tags, {...})): unknown
            present = default_tags | set(TAG_KEY.findall(maps))
            missing = sorted(self.required_tags - present)
            if missing:
                yield self.finding(
                    "TF006",
                    tags.line if tags else resource.line,
                    f"`{'.'.join(resource.labels)}` is missing required tags: "
                    f"{', '.join(missing)}.",
                    "Add the tags, or set them once in the provider's `default_tags`.",
                )
