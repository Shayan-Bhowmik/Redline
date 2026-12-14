from typing import Any

import pytest

from redline.events import bot_login, skip_reason

OWN_BOT = bot_login("redline-gate-dev")


def pr_event(action: str = "opened", sender: str = "octocat", draft: bool = False) -> Any:
    return {
        "action": action,
        "sender": {"login": sender, "type": "Bot" if sender.endswith("[bot]") else "User"},
        "pull_request": {"number": 1, "draft": draft},
    }


def test_bot_login_format() -> None:
    assert OWN_BOT == "redline-gate-dev[bot]"


@pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
def test_review_actions_are_reviewed(action: str) -> None:
    assert skip_reason("pull_request", pr_event(action), OWN_BOT) is None


@pytest.mark.parametrize(
    "action", ["closed", "edited", "labeled", "assigned", "ready_for_review", None]
)
def test_other_actions_skipped(action: Any) -> None:
    assert skip_reason("pull_request", pr_event(action), OWN_BOT) == f"action {action}"


@pytest.mark.parametrize("event", ["push", "issues", "pull_request_review", "ping", ""])
def test_other_events_skipped(event: str) -> None:
    assert skip_reason(event, pr_event(), OWN_BOT) is not None


def test_draft_skipped() -> None:
    assert skip_reason("pull_request", pr_event(draft=True), OWN_BOT) == "draft pull request"


@pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
@pytest.mark.parametrize("login", ["redline-gate-dev[bot]", "Redline-Gate-Dev[bot]"])
def test_never_reacts_to_own_bot(action: str, login: str) -> None:
    assert skip_reason("pull_request", pr_event(action, login), OWN_BOT) == "sent by own bot"


def test_other_bots_still_reviewed() -> None:
    assert skip_reason("pull_request", pr_event(sender="dependabot[bot]"), OWN_BOT) is None


@pytest.mark.parametrize(
    "payload",
    [[], "text", 42, None, {"action": "opened"}, {"action": "opened", "pull_request": "x"}],
)
def test_malformed_payloads_skipped_not_crashing(payload: Any) -> None:
    assert skip_reason("pull_request", payload, OWN_BOT) is not None
