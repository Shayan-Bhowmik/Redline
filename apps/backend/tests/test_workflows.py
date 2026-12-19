"""GHA001-GHA007 fixtures.

Each bad fixture marks every line that must be reported with `# expect GHA00x`; the test
requires exactly those (rule, line) pairs, so it checks detection and line numbers at once.
"""

import re
from textwrap import dedent

import pytest

from redline.analysis import Registry, RuleSettings, SourceFile
from redline.analyzers.workflows import WorkflowAnalyzer

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
PATH = ".github/workflows/ci.yml"


def findings(src: str) -> set[tuple[str, int]]:
    return {(f.rule_id, f.line) for f in WorkflowAnalyzer().analyze(SourceFile(PATH, None, src))}


def marked(src: str) -> set[tuple[str, int]]:
    return {
        (rule, n)
        for n, line in enumerate(src.split("\n"), start=1)
        for rule in re.findall(r"expect (GHA00\d)", line)
    }


def wf(text: str) -> str:
    return dedent(text).lstrip("\n")


HARDENED_HEAD = """
    on: push
    permissions:
      contents: read
    jobs:
      build:
        runs-on: ubuntu-latest
        timeout-minutes: 10
        steps:
"""

BAD = {
    "GHA001 unpinned third-party actions": wf(
        HARDENED_HEAD
        + f"""
          - uses: tj-actions/changed-files@v44  # expect GHA001
          - uses: some-org/action@main  # expect GHA001
          - uses: some-org/action  # expect GHA001
          - uses: some-org/monorepo/sub/path@v1  # expect GHA001
          - uses: some-org/action@3d3c42e  # expect GHA001
          - uses: Some-Org/Action@{SHA.upper()[:39]}  # expect GHA001
    """
    ),
    "GHA001 reusable workflow": wf(f"""
        on: push
        permissions:
          contents: read
        jobs:
          deploy:
            uses: octo-org/shared/.github/workflows/deploy.yml@main  # expect GHA001
          release:
            uses: octo-org/shared/.github/workflows/release.yml@{SHA}
    """),
    "GHA002 write-all at workflow level": wf("""
        on: push
        permissions: write-all  # expect GHA002
        jobs:
          build:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - run: make
    """),
    "GHA002 broad scopes at workflow level and write-all in a job": wf("""
        on: push
        permissions:
          contents: write  # expect GHA002
          id-token: write  # expect GHA002
          pull-requests: write
          issues: write
        jobs:
          build:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            permissions: write-all  # expect GHA002
            steps:
              - run: make
    """),
    "GHA003 checkout of the head sha": wf("""
        on: pull_request_target
        permissions:
          contents: read
        jobs:
          test:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: actions/checkout@v4
                with:
                  ref: ${{ github.event.pull_request.head.sha }}  # expect GHA003
              - run: npm test
    """),
    "GHA003 other forms": wf("""
        on:
          pull_request_target:
            types: [opened]
          push:
        permissions:
          contents: read
        jobs:
          test:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: actions/checkout@v4
                with:
                  repository: ${{ github.event.pull_request.head.repo.full_name }}
                  ref: ${{ github.head_ref }}  # expect GHA003
              - run: |
                  git fetch origin
                  gh pr checkout ${{ github.event.number }}  # expect GHA003
              - run: git fetch origin refs/pull/${{ github.event.number }}/head  # expect GHA003
    """),
    "GHA004 untrusted text in scripts": wf(
        HARDENED_HEAD
        + """
          - run: echo "${{ github.event.issue.title }}"  # expect GHA004
          - name: Build
            run: |
              echo "building"
              echo "${{ github.event.pull_request.body }}"  # expect GHA004
              git checkout "${{ github.head_ref }}"  # expect GHA004
          - run: >
              echo ${{ github.event.comment.body }}  # expect GHA004
          - run: echo "${{ github.event.commits[0].message }}"  # expect GHA004
          - run: echo "${{ github.event.pull_request.head.ref }}"  # expect GHA004
          - uses: actions/github-script@v7
            with:
              script: |
                console.log("${{ github.event.review.body }}")  # expect GHA004
    """
    ),
    "GHA005 long-lived cloud keys": wf("""
        on: push
        permissions:
          contents: read
        env:
          AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}  # expect GHA005
          AWS_SECRET_ACCESS_KEY: ${{ secrets.AWS_SECRET_ACCESS_KEY }}
        jobs:
          deploy:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: aws-actions/configure-aws-credentials@v4  # expect GHA001
                with:
                  aws-access-key-id: ${{ secrets.KEY_ID }}  # expect GHA005
                  aws-secret-access-key: ${{ secrets.KEY }}
                  aws-region: eu-west-1
              - uses: google-github-actions/auth@v2  # expect GHA001
                with:
                  credentials_json: ${{ secrets.GCP_SA_KEY }}  # expect GHA005
              - run: terraform apply
                env:
                  ARM_CLIENT_SECRET: ${{ secrets.ARM_CLIENT_SECRET }}  # expect GHA005
    """),
    "GHA006 jobs without timeout": wf("""
        on: push
        permissions:
          contents: read
        jobs:
          lint:  # expect GHA006
            runs-on: ubuntu-latest
            steps:
              - run: make lint
          test:  # expect GHA006
            runs-on: ubuntu-latest
            steps:
              - run: make test
          ok:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - run: make
    """),
    "GHA007 no permissions block": wf("""
        name: CI  # expect GHA007
        on: push
        jobs:
          build:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - run: make
          other:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            permissions:
              contents: read
            steps:
              - run: make
    """),
}

GOOD = {
    "hardened workflow": wf(f"""
        name: CI
        on:
          pull_request:
        permissions:
          contents: read
        jobs:
          test:
            runs-on: ubuntu-latest
            timeout-minutes: 10
            steps:
              - uses: actions/checkout@v4
              - uses: github/codeql-action/init@v3
              - uses: astral-sh/setup-uv@{SHA}  # v10.4.2
              - uses: ./.github/actions/local
              - uses: docker://alpine:3.20
              - name: Title ${{{{ github.event.pull_request.title }}}}
                env:
                  TITLE: ${{{{ github.event.pull_request.title }}}}
                run: |
                  echo "$TITLE"
                  echo "${{{{ github.sha }}}} ${{{{ github.event.pull_request.number }}}}"
              - name: After a block ${{{{ github.event.issue.title }}}}
                run: echo done
              - uses: aws-actions/configure-aws-credentials@{SHA}
                with:
                  role-to-assume: arn:aws:iam::123456789012:role/ci
                  aws-region: eu-west-1
                env:
                  AWS_REGION: eu-west-1
          deploy:
            uses: octo-org/shared/.github/workflows/deploy.yml@{SHA}
            permissions:
              contents: write
    """),
    "pull_request_target without checking out the head": wf("""
        on: pull_request_target
        permissions:
          pull-requests: write
        jobs:
          label:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: actions/checkout@v4
              - uses: actions/labeler@v5
              - run: echo "${{ github.event.pull_request.number }}"
    """),
    "head ref checkout on pull_request is fine": wf("""
        on: pull_request
        permissions:
          contents: read
        jobs:
          test:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: actions/checkout@v4
                with:
                  ref: ${{ github.event.pull_request.head.sha }}
    """),
    "permissions on every job": wf("""
        on: push
        jobs:
          a:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            permissions:
              contents: write
            steps:
              - run: make
          b:
            permissions: read-all
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - run: make
    """),
    "quoted on key and sequence triggers": wf("""
        "on": [push, pull_request]
        permissions: {}
        jobs:
          a:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - run: echo "${{ github.event.repository.name }}"
    """),
}


@pytest.mark.parametrize("src", BAD.values(), ids=BAD.keys())
def test_bad_fixture_reports_exactly_the_marked_lines(src: str) -> None:
    assert marked(src), "fixture has no expectations"
    assert findings(src) == marked(src)


@pytest.mark.parametrize("src", GOOD.values(), ids=GOOD.keys())
def test_good_fixture_clean(src: str) -> None:
    assert findings(src) == set()


@pytest.mark.parametrize(
    "content",
    [
        None,  # full text not fetched
        "on: [push\njobs: {",  # invalid YAML
        "on: push\n---\non: pull_request\n",  # several documents
        "- just\n- a list\n",
        "",
        "a: " + "[" * 5000 + "]" * 5000,  # deeply nested
    ],
)
def test_unusable_input_gives_no_findings(content: str | None) -> None:
    assert WorkflowAnalyzer().analyze(SourceFile(PATH, None, content)) == []


def test_messages_name_the_problem_and_suggest_a_fix() -> None:
    src = BAD["GHA004 untrusted text in scripts"]
    [first, *_] = sorted(
        WorkflowAnalyzer().analyze(SourceFile(PATH, None, src)), key=lambda f: f.line
    )
    assert "github.event.issue.title" in first.message
    assert first.suggestion and "env:" in first.suggestion


def test_registry_runs_it_only_on_workflow_files() -> None:
    registry = Registry()
    registry.register(WorkflowAnalyzer())
    src = BAD["GHA006 jobs without timeout"]
    assert len(registry.run(SourceFile(PATH, None, src), RuleSettings())) == 2
    assert registry.run(SourceFile("docs/ci.yml", None, src), RuleSettings()) == []
    assert registry.run(SourceFile(".github/workflows/x/ci.yml", None, src), RuleSettings()) == []


def test_crlf_workflow() -> None:
    src = BAD["GHA001 unpinned third-party actions"]
    crlf = src.replace("\n", "\r\n")
    assert findings(crlf) == marked(src)


def test_gha001_allows_slsa_builders_by_release_tag_only() -> None:
    """P8-01: SLSA's reusable builders must be called by release tag."""
    builder = "slsa-framework/slsa-github-generator/.github/workflows/builder_go_slsa3.yml"
    src = f"""on: push
permissions: {{}}
jobs:
  ok:
    uses: {builder}@v1.4.0
  branch:
    uses: {builder}@main  # expect GHA001
  other:
    uses: slsa-framework/other/.github/workflows/x.yml@v1.4.0  # expect GHA001
"""
    assert findings(src) == marked(src)
