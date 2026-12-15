from typing import Any

REVIEW_ACTIONS = frozenset({"opened", "synchronize", "reopened"})


def bot_login(app_slug: str) -> str:
    """GitHub acts for an app as the user `<slug>[bot]`."""
    return f"{app_slug}[bot]"


def skip_reason(event: str, payload: Any, own_bot: str) -> str | None:
    """Why this verified delivery needs no review, or None if it should be reviewed."""
    if event != "pull_request":
        return f"event {event or '(none)'}"
    if not isinstance(payload, dict):
        return "payload is not an object"
    action = payload.get("action")
    if action not in REVIEW_ACTIONS:
        return f"action {action}"
    sender = payload.get("sender")
    # Logins are case-insensitive on GitHub; never react to our own activity.
    if isinstance(sender, dict) and str(sender.get("login", "")).lower() == own_bot.lower():
        return "sent by own bot"
    pull_request = payload.get("pull_request")
    if not isinstance(pull_request, dict):
        return "no pull_request object"
    if pull_request.get("draft") is True:
        return "draft pull request"
    return None


def review_job(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The fields the review worker needs, or None if the payload lacks them."""
    try:
        pull_request = payload["pull_request"]
        job = {
            "installation_id": payload["installation"]["id"],
            "repo": payload["repository"]["full_name"],
            "repo_id": payload["repository"]["id"],  # stable across renames
            # The installation's account: pull_request payloads name it only as the owner.
            "account": payload["repository"]["owner"]["login"],
            "pr_number": pull_request["number"],
            "head_sha": pull_request["head"]["sha"],
            "base_sha": pull_request["base"]["sha"],  # settings are read here, not from the PR
        }
    except (KeyError, TypeError):
        return None
    return job
