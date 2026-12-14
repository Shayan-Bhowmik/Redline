"""List every installation of the GitHub App with its permissions, events and repositories.

Run from apps/backend:  uv run --env-file ../../.env python scripts/list_repos.py
Prints names only; never prints the JWT or installation tokens.
"""

from redline.github_app import GitHubApp, make_http


def main() -> None:
    with make_http() as http:
        app = GitHubApp.from_env(http)
        installations = app.get_all("/app/installations", app.app_jwt())
        if not installations:
            print("No installations. Install the app on a repository first.")
        for inst in installations:
            print(f"Installation {inst['id']} on {inst['account']['login']}")
            print(f"  repository selection: {inst['repository_selection']}")
            print(f"  permissions: {inst['permissions']}")
            print(f"  events: {inst['events']}")
            token = app.installation_token(inst["id"])
            repos = app.get_all("/installation/repositories", token, key="repositories")
            for repo in repos:
                print(f"  repo: {repo['full_name']}")


if __name__ == "__main__":
    main()
