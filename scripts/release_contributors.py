"""Build contributor acknowledgements for GitHub release notes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def render_thanks(
    pull_requests: object, release_commits: set[str], excluded_author: str
) -> str:
    """Return acknowledgements for external human PR authors in the release."""
    if not isinstance(pull_requests, list):
        raise ValueError("Pull requests must be a JSON array")

    contributors: dict[str, tuple[str, list[tuple[int, str]]]] = {}
    for pull_request in pull_requests:
        if not isinstance(pull_request, dict):
            raise ValueError("Pull request entries must be JSON objects")

        merge_commit = pull_request.get("mergeCommit")
        if not isinstance(merge_commit, dict) or not isinstance(
            merge_commit.get("oid"), str
        ):
            raise ValueError("Merged pull request is missing its merge commit")
        if merge_commit["oid"] not in release_commits:
            continue

        author = pull_request.get("author")
        if not isinstance(author, dict):
            continue
        login = author.get("login")
        if (
            not isinstance(login, str)
            or not login
            or login.casefold() == excluded_author.casefold()
            or author.get("is_bot") is True
            or login.casefold().endswith("[bot]")
        ):
            continue

        number = pull_request.get("number")
        title = pull_request.get("title")
        url = pull_request.get("url")
        if (
            not isinstance(number, int)
            or not isinstance(title, str)
            or not isinstance(url, str)
        ):
            raise ValueError("Merged pull request is missing release-note details")
        title = " ".join(title.split())

        issue_references = pull_request.get("closingIssuesReferences", [])
        if not isinstance(issue_references, list):
            raise ValueError("Closing issue references must be a JSON array")
        issue_links: list[tuple[int, str]] = []
        for issue in issue_references:
            if not isinstance(issue, dict):
                raise ValueError("Closing issue reference must be a JSON object")
            issue_number = issue.get("number")
            issue_url = issue.get("url")
            if not isinstance(issue_number, int) or not isinstance(issue_url, str):
                raise ValueError("Closing issue reference is missing its number or URL")
            issue_links.append((issue_number, issue_url))

        work = f"[PR #{number}]({url}): {title}"
        if issue_links:
            work += (
                " (closes "
                + ", ".join(
                    f"[#{issue_number}]({issue_url})"
                    for issue_number, issue_url in sorted(set(issue_links))
                )
                + ")"
            )

        key = login.casefold()
        if key not in contributors:
            contributors[key] = (login, [])
        contributors[key][1].append((number, work))

    if not contributors:
        return ""

    lines = [
        "## Thanks to contributors",
        "",
        "Thank you for these contributions:",
    ]
    for login, work_items in sorted(
        contributors.values(), key=lambda item: item[0].casefold()
    ):
        work = "; ".join(note for _, note in sorted(work_items))
        lines.append(f"- @{login} - {work}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pull-requests", type=Path, required=True)
    parser.add_argument("--release-commits", type=Path, required=True)
    parser.add_argument("--exclude-author", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    pull_requests = json.loads(args.pull_requests.read_text(encoding="utf-8"))
    release_commits = set(args.release_commits.read_text(encoding="utf-8").splitlines())
    args.output.write_text(
        render_thanks(pull_requests, release_commits, args.exclude_author),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
