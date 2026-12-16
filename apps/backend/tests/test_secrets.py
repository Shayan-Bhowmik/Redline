"""SEC001-SEC004 fixtures.

Realistic secrets are assembled at runtime from a seeded generator, so no complete fake key or
token is ever stored in the repository (GitHub push protection could block such a push, and
secret scanners would flag the test file).
"""

import random
import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redline.analysis import Finding, Registry, RuleSettings, SourceFile, changed_line_findings
from redline.analyzers.secrets import SecretsAnalyzer, entropy, mask_secrets
from redline.diff import parse_patch

RNG = random.Random(20261214)  # noqa: S311 - repeatable test data, not crypto
UPPER_DIGITS = string.ascii_uppercase + string.digits
ALNUM = string.ascii_letters + string.digits


def rand(n: int, alphabet: str = ALNUM) -> str:
    return "".join(RNG.choice(alphabet) for _ in range(n))


AWS_ID = "AK" + "IA" + rand(16, UPPER_DIGITS)
AWS_TEMP_ID = "AS" + "IA" + rand(16, UPPER_DIGITS)
BEGIN, END = "-----BEGIN ", "-----"
GH_CLASSIC = "gh" + "p_" + rand(36)
GH_OAUTH = "gh" + "o_" + rand(36)
GH_STATELESS = "gh" + "s_" + "123456_" + rand(36) + "." + rand(20) + "." + rand(20)
GH_FINE = "github" + "_pat_" + rand(22) + "_" + rand(59)
HIGH = rand(24)  # random letters and digits: entropy well above 3.5
assert entropy(HIGH) > 4

SECRETS_IN_FIXTURES = [AWS_ID, AWS_TEMP_ID, GH_CLASSIC, GH_OAUTH, GH_STATELESS, GH_FINE, HIGH]

BAD: list[tuple[str, str, str]] = [
    # (rule, path, added line)
    ("SEC001", ".env", f"AWS_ACCESS_KEY_ID={AWS_ID}"),
    ("SEC001", "deploy.sh", f'export AWS_ACCESS_KEY_ID="{AWS_TEMP_ID}"'),
    ("SEC001", "config.json", f'  "aws": {{"id": "{AWS_ID}", "region": "eu-west-1"}},'),
    ("SEC002", "id_rsa", f"{BEGIN}RSA PRIVATE KEY{END}"),
    ("SEC002", "id_ed25519", f"{BEGIN}OPENSSH PRIVATE KEY{END}"),
    ("SEC002", "key.pem", f"{BEGIN}PRIVATE KEY{END}"),
    ("SEC002", "ec.pem", f"{BEGIN}EC PRIVATE KEY{END}"),
    ("SEC002", "enc.pem", f"{BEGIN}ENCRYPTED PRIVATE KEY{END}"),
    ("SEC002", "key.asc", f"{BEGIN}PGP PRIVATE KEY BLOCK{END}"),
    ("SEC002", "sa.json", f'  "private_key": "{BEGIN}PRIVATE KEY{END}\\nMIIEvQIBADANBg",'),
    ("SEC003", "ci.sh", f"git clone https://{GH_CLASSIC}@github.com/o/r.git"),
    ("SEC003", "app.py", f'headers = {{"Authorization": "token {GH_OAUTH}"}}'),
    ("SEC003", "notes.md", f"installation token: {GH_STATELESS}"),
    ("SEC003", ".npmrc", f"//npm.pkg.github.com/:_authToken={GH_FINE}"),
    ("SEC004", "settings.py", f'DB_PASSWORD = "{HIGH}"'),
    ("SEC004", "values.yaml", f"  client_secret: {HIGH}"),
    ("SEC004", "app.json", f'  "apiKey": "{HIGH}",'),
    ("SEC004", "main.go", f'\ttoken := "{HIGH}"'),
    ("SEC004", ".env", f"PAYMENT_API_KEY={HIGH}"),
    ("SEC004", "main.tf", f'  password = "{HIGH}"'),
    ("SEC004", "Dockerfile", f"ENV ACCESS_KEY='{HIGH}'"),
]

GOOD: list[tuple[str, str]] = [
    ("docs.md", "AKIA" + "IOSFODNN7EXAMPLE is the access key ID used in AWS documentation."),
    ("notes.md", "Long-term key IDs start with AKIA, temporary ones with ASIA."),
    ("a.txt", "AKIA1234"),  # too short
    ("a.txt", "AKIA" + "A" * 20),  # too long to be a key ID
    ("key.pub", f"{BEGIN}PUBLIC KEY{END}"),
    ("cert.pem", f"{BEGIN}CERTIFICATE{END}"),
    ("ci.yml", "      GH_TOKEN: ghp_" + "x" * 36),  # placeholder
    ("README.md", "Create a token (it starts with ghp_) and store it as a secret."),
    ("app.py", 'password = "hunter2"'),  # short: below SEC004's threshold
    ("app.py", 'DB_PASSWORD = os.environ["DB_PASSWORD"]'),
    ("app.py", "token = get_installation_token(installation_id)"),
    ("app.py", "api_key = settings.PAYMENT_API_KEY_VALUE"),
    ("main.tf", "  password = var.database_master_password"),
    ("ci.yml", "          token: ${{ secrets.GITHUB_TOKEN }}"),
    ("app.py", 'API_KEY = "your_api_key_goes_here_123"'),
    ("app.py", 'SECRET_KEY = "changeme-changeme-123456"'),
    ("app.py", "if password == previous_password_value_xyz:"),
    ("auth.py", 'TOKEN_URL = "https://login.example-idp.net/oauth2/v1/token"'),
    ("k8s.yaml", "    secretPath: /var/run/secrets/kubernetes.io/serviceaccount"),
    ("app.py", 'secret_message = "please do not share this value with anyone"'),
    ("app.py", 'password = "aaaaaaaabbbbbbbbaaaaaaaa"'),  # long but low entropy
    ("app.py", 'password = "password1password1password1"'),  # 8 symbols, entropy < 3.5
    ("README.md", "Set the PASSWORD environment variable before starting the server."),
    ("tests.py", f'FAKE_TOKEN = "{HIGH}"  # redline:allow-secret'),
    ("tests.py", f"ghp = '{GH_CLASSIC}'  # redline:allow-secret"),
]


def added(path: str, *lines: str) -> SourceFile:
    body = "\n".join("+" + line for line in lines)
    return SourceFile(path, f"@@ -0,0 +1,{len(lines)} @@\n{body}")


def scan(file: SourceFile) -> list[Finding]:
    return SecretsAnalyzer().analyze(file)


@pytest.mark.parametrize(("rule", "path", "line"), BAD, ids=[f"{r}-{p}" for r, p, _ in BAD])
def test_bad_fixture_detected(rule: str, path: str, line: str) -> None:
    findings = scan(added(path, line))
    assert rule in {f.rule_id for f in findings}
    assert all(f.line == 1 and f.path == path for f in findings)


@pytest.mark.parametrize(("path", "line"), GOOD, ids=[f"{p}-{i}" for i, (p, _) in enumerate(GOOD)])
def test_good_fixture_clean(path: str, line: str) -> None:
    assert scan(added(path, line)) == []


@pytest.mark.parametrize(("rule", "path", "line"), BAD, ids=[f"{r}-{p}" for r, p, _ in BAD])
def test_messages_never_print_the_full_secret(rule: str, path: str, line: str) -> None:
    for finding in scan(added(path, line)):
        text = f"{finding.message} {finding.suggestion}"
        assert not any(secret in text for secret in SECRETS_IN_FIXTURES)
        if finding.rule_id != "SEC002":  # the BEGIN header is shown; it holds no key material
            assert "characters)" in finding.message


def test_only_added_lines_are_scanned() -> None:
    patch = (
        f"@@ -1,3 +1,3 @@\n token_a = '{HIGH}'\n-token_b = '{HIGH}'\n+x = 1\n token_c = '{HIGH}'"
    )
    assert scan(SourceFile("app.py", patch)) == []


def test_line_numbers_follow_the_new_file() -> None:
    patch = f"@@ -10,2 +10,3 @@\n a = 1\n+key = '{AWS_ID}'\n b = 2"
    [finding] = scan(SourceFile("app.py", patch))
    assert (finding.rule_id, finding.line) == ("SEC001", 11)


def test_file_without_patch() -> None:
    assert scan(SourceFile("logo.png", None)) == []


def test_key_with_secret_name_reported_once_as_most_severe() -> None:
    # The registry and P2-04 together: SEC001 and SEC004 on one line become SEC001 only.
    registry = Registry()
    registry.register(SecretsAnalyzer())
    file = added(".env", f"AWS_ACCESS_KEY_ID={AWS_ID}", f"GITHUB_TOKEN={GH_CLASSIC}")
    raw = registry.run(file, RuleSettings())
    final = changed_line_findings(raw, {".env": parse_patch(file.patch)})
    assert [(f.rule_id, f.line) for f in final] == [("SEC001", 1), ("SEC003", 2)]


def test_rules_can_be_switched_off() -> None:
    registry = Registry()
    registry.register(SecretsAnalyzer())
    off = RuleSettings(overrides={"SEC004": False})
    assert registry.run(added("app.py", f'password = "{HIGH}"'), off) == []


@settings(max_examples=300, deadline=None)
@given(value=st.text(alphabet=ALNUM, min_size=16, max_size=80))
def test_redaction_property(value: str) -> None:
    lines = (f'client_secret = "{value}"', f"ghp_{value}{value}")
    for finding in scan(added("app.py", *lines)):
        assert value not in finding.message
        assert value not in (finding.suggestion or "")


@settings(max_examples=300, deadline=None)
@given(text=st.text(max_size=300))
def test_any_text_never_crashes(text: str) -> None:
    scan(added("x.txt", text.replace("\n", " ").replace("\r", " ")))


@pytest.mark.parametrize(
    ("line", "kept", "masked"),
    [
        ('  key = "AKIA' + 'Q7RZ3MX8KW2PL5NB"', "key = ", "Q7RZ3MX8"),
        ("token: ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z5A", "token: ", "kL1mN3pQ"),
        ('password = "kX9#mP2$' + 'qL7!wR4zT8"', "password = ", "qL7!wR4z"),
        # A private key body: "/" splits it into pieces too short to look secret on their own.
        ("MIIEvQIBADAN/gkqhkiG9w0BAQ/EFAASCBKcwgg/SjAgEAAoIBAQ/C7", "", "gkqhkiG9"),
    ],
)
def test_mask_secrets_hides_values(line: str, kept: str, masked: str) -> None:
    shown = mask_secrets(line)
    assert kept in shown and masked not in shown and "characters)" in shown


@pytest.mark.parametrize(
    "line",
    [
        'resource "aws_iam_role_policy_attachment" "x" {',
        '  instance_type = "t3.micro"',
        "FROM python:3.12-slim",
        "password = var.db_password",
    ],
)
def test_mask_secrets_keeps_ordinary_code(line: str) -> None:
    assert mask_secrets(line) == line
