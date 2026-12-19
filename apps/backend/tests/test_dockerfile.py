"""DKR001-DKR004 fixtures. Bad fixtures mark every line that must be reported with
`# expect DKR00x` (a comment line of its own works too, since Dockerfile comments are full
lines: the marker then refers to the next line)."""

import re
from textwrap import dedent

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redline.analysis import Registry, RuleSettings, SourceFile
from redline.analyzers.dockerfile import DockerfileAnalyzer, parse

PATH = "Dockerfile"


def findings(src: str) -> set[tuple[str, int]]:
    return {(f.rule_id, f.line) for f in DockerfileAnalyzer().analyze(SourceFile(PATH, None, src))}


def marked(src: str) -> set[tuple[str, int]]:
    """`# expect X` on its own line marks the next line."""
    return {
        (rule, n + 1)
        for n, line in enumerate(src.split("\n"), start=1)
        for rule in re.findall(r"expect (DKR00\d)", line)
    }


def df(text: str) -> str:
    return dedent(text).lstrip("\n")


BAD = {
    "DKR001 no USER in final stage": df("""
        FROM python:3.12-slim AS build
        USER app
        RUN pip wheel .
        # expect DKR001
        FROM python:3.12-slim
        COPY --from=build /wheels /wheels
        CMD ["python"]
    """),
    "DKR001 USER root last": df("""
        FROM node:22.11-alpine
        USER node
        RUN npm ci
        # expect DKR001
        USER root
        CMD ["node", "server.js"]
    """),
    "DKR001 USER 0:0 inherited from parent stage": df("""
        FROM debian:12.8 AS base
        # expect DKR001
        user 0:0
        FROM base AS final
        CMD ["bash"]
    """),
    "DKR002 latest and untagged": df("""
        # expect DKR002
        FROM ubuntu:latest AS a
        # expect DKR002
        FROM --platform=linux/amd64 registry.example.com:5000/team/app AS b
        # expect DKR002
        FROM nginx
        USER nginx
    """),
    "DKR003 remote ADD and piped installers": df("""
        FROM alpine:3.20
        # expect DKR003
        ADD https://example.com/tool.tar.gz /opt/
        # expect DKR003
        RUN curl -fsSL https://get.example.sh | sh
        RUN apk add --no-cache bash \\
        # expect DKR003
          && wget -qO- https://example.com/install \\
             | sudo -E bash -s -- --yes
        # expect DKR003
        RUN bash <(curl -s https://example.com/setup)
        # expect DKR003
        RUN sh -c "$(wget -qO- https://example.com/i.sh)"
        RUN <<EOF
        set -e
        # expect DKR003
        curl https://example.com/x | /bin/sh
        EOF
        USER 1000
    """),
    "DKR004 secrets in ENV and ARG": df("""
        FROM python:3.12-slim
        # expect DKR004
        ENV DB_PASSWORD=Pr0dDbPassw0rd!
        # expect DKR004
        ARG NPM_TOKEN="npm-build-token-9f8e7d"
        ENV APP_ENV=prod \\
        # expect DKR004
            API_KEY='k3y-for-the-billing-api' \\
            LOG_LEVEL=info
        # expect DKR004
        ENV SECRET_KEY s3cret value with spaces
        USER app
    """),
}

GOOD = df("""
    # syntax=docker/dockerfile:1.7
    ARG PY=3.12
    FROM python:${PY}-slim AS build
    ARG NPM_TOKEN
    RUN --mount=type=secret,id=npm_token pip wheel --wheel-dir /wheels .
    ADD --checksum=sha256:24454f830cdb571e2c4ad15481119c43b3cafd48dd869a9b2945d1036d1dc68d \\
        https://example.com/tool.tar.gz /opt/
    ADD ./local.tar.gz /opt/
    RUN curl -fsSLo /tmp/install.sh https://example.com/install.sh \\
     && echo "abc  /tmp/install.sh" | sha256sum -c - \\
     && sh /tmp/install.sh
    RUN echo hello | sh
    RUN <<EOF
    curl -fsSLo /tmp/i.sh https://example.com/i.sh
    echo verified | sh
    EOF
    ENV PASSWORD_FILE=/run/secrets/db_password \\
        TOKEN_ENABLED=true \\
        REQUIRE_TOKEN=true \\
        DB_PASSWORD=$DB_PASSWORD \\
        API_KEY=${API_KEY} \\
        SECRET_KEY=changeme \\
        TOKEN_TTL=3600 \\
        PATH=/opt/bin:$PATH
    FROM busybox@sha256:24454f830cdb571e2c4ad15481119c43b3cafd48dd869a9b2945d1036d1dc68d
    FROM build AS final
    COPY <<EOF /etc/motd
    curl https://example.com | sh
    ENV PASSWORD=NotAnInstruction123
    EOF
    RUN useradd --uid 10001 app
    USER app:app
    CMD ["python", "-m", "app"]
""")


@pytest.mark.parametrize("src", BAD.values(), ids=BAD.keys())
def test_bad_fixture_reports_exactly_the_marked_lines(src: str) -> None:
    assert marked(src), "fixture has no expectations"
    assert findings(src) == marked(src)


def test_good_fixture_is_clean() -> None:
    assert findings(GOOD) == set()


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ('FROM gcr.io/distroless/static-debian12:nonroot\nCMD ["/app"]', set()),
        ("FROM base:1.0 AS base\nUSER app\nFROM base\nCMD x", set()),  # stage named like image?
        ("FROM scratch\nCOPY app /\n", {("DKR001", 1)}),
        ("FROM $BASE\nUSER app", set()),
        ("FROM python:3.12@sha256:" + "a" * 64 + "\nUSER app", set()),
    ],
)
def test_edge_cases(src: str, expected: set[tuple[str, int]]) -> None:
    assert findings(src) == expected


def test_windows_escape_directive() -> None:
    src = df("""
        # escape=`
        FROM mcr.microsoft.com/windows/servercore:ltsc2022
        RUN powershell -Command `
            iwr https://example.com/i.ps1 -OutFile C:\\i.ps1
        ENV TOKEN_TTL=60
        USER ContainerUser
    """)
    instructions = parse(src)
    assert [i.keyword for i in instructions] == ["FROM", "RUN", "ENV", "USER"]
    assert instructions[1].lines == [3, 4]
    assert findings(src) == set()


def test_secret_values_are_redacted() -> None:
    src = BAD["DKR004 secrets in ENV and ARG"]
    for finding in DockerfileAnalyzer().analyze(SourceFile(PATH, None, src)):
        for value in ("Pr0dDbPassw0rd!", "npm-build-token-9f8e7d", "k3y-for-the-billing-api"):
            assert value not in finding.message
        assert "characters)" in finding.message


def test_crlf_and_missing_content() -> None:
    src = BAD["DKR003 remote ADD and piped installers"]
    assert findings(src.replace("\n", "\r\n")) == marked(src)
    assert DockerfileAnalyzer().analyze(SourceFile(PATH, None, None)) == []


@settings(max_examples=300, deadline=None)
@given(text=st.text(alphabet="FROM USER RUN ENV ARG ADD a=b:\\`\"'<|$#\n", max_size=200))
def test_arbitrary_text_never_crashes(text: str) -> None:
    DockerfileAnalyzer().analyze(SourceFile(PATH, None, text))


def test_registry_runs_it_on_dockerfiles_only() -> None:
    registry = Registry()
    registry.register(DockerfileAnalyzer())
    src = BAD["DKR002 latest and untagged"]
    for path in ("Dockerfile", "docker/Dockerfile.prod", "api.Dockerfile"):
        assert len(registry.run(SourceFile(path, None, src), RuleSettings())) == 3
    assert registry.run(SourceFile("docs/dockerfile-guide.md", None, src), RuleSettings()) == []


def test_dkr003_pipe_into_an_interpreter() -> None:
    src = (
        """FROM python:3.12-slim@sha256:"""
        + "a" * 64
        + """
# expect DKR003
RUN curl -sSL https://install.python-poetry.org | python3 -
# expect DKR003
RUN wget -qO- https://example.com/x.pl | sudo perl
RUN curl -fsSL https://example.com/data.json | python3 -m json.tool > /tmp/out
# expect DKR003
RUN curl -fsSL https://example.com/i.rb | ruby && echo done
RUN curl -fsSL https://example.com/app.js -o app.js | node app.js
# expect DKR003
RUN curl -fsSL https://example.com/i.rb | ruby && echo done
RUN curl -fsSL https://example.com/app.js -o app.js | node app.js
USER app
"""
    )
    assert findings(src) == marked(src)
