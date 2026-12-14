"""Verify contributor acknowledgements for generated release notes."""

import unittest

from scripts.release_contributors import render_thanks


def _pull_request(
    number: int,
    title: str,
    login: str,
    merge_commit: str,
    *,
    is_bot: bool = False,
    closing_issues: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "number": number,
        "title": title,
        "url": f"https://github.com/matthijssn/ha_curbcharge/pull/{number}",
        "author": {
            "login": login,
            "is_bot": is_bot,
        },
        "mergeCommit": {"oid": merge_commit},
        "closingIssuesReferences": closing_issues or [],
    }


class ReleaseContributorNotesTests(unittest.TestCase):
    def test_lists_non_owner_human_contributors_and_closing_issues(self) -> None:
        pull_requests = [
            _pull_request(
                12,
                "Add a provider",
                "alice",
                "included",
                closing_issues=[
                    {
                        "number": 7,
                        "url": "https://github.com/matthijssn/ha_curbcharge/issues/7",
                    }
                ],
            ),
            _pull_request(10, "Improve provider tests", "alice", "included"),
            _pull_request(11, "Fix dashboard", "bob", "included", is_bot=True),
            _pull_request(13, "Prepare release", "matthijssn", "included"),
            _pull_request(14, "Outside release", "carol", "not-included"),
        ]

        notes = render_thanks(pull_requests, {"included"}, "matthijssn")

        self.assertIn("## Thanks to contributors", notes)
        self.assertIn("@alice", notes)
        self.assertIn("Improve provider tests", notes)
        self.assertIn("Add a provider", notes)
        self.assertIn(
            "[#7](https://github.com/matthijssn/ha_curbcharge/issues/7)",
            notes,
        )
        self.assertNotIn("@bob", notes)
        self.assertNotIn("@matthijssn", notes)
        self.assertNotIn("@carol", notes)
        self.assertEqual(notes.count("@alice"), 1)

    def test_omits_section_when_there_are_no_eligible_contributors(self) -> None:
        pull_requests = [
            _pull_request(1, "Owned change", "matthijssn", "included"),
            _pull_request(2, "Bot change", "dependabot[bot]", "included", is_bot=True),
            _pull_request(3, "Earlier change", "alice", "not-included"),
        ]

        self.assertEqual(
            render_thanks(pull_requests, {"included"}, "matthijssn"),
            "",
        )


if __name__ == "__main__":
    unittest.main()
