from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any, cast

REPO_ROOT = Path(__file__).resolve().parents[2]
RENOVATE = REPO_ROOT / "renovate.json"
MERGIFY = REPO_ROOT / ".mergify.yml"
DEPENDABOT = REPO_ROOT / ".github/dependabot.yml"
RELEASE_WORKFLOW = REPO_ROOT / ".github/workflows/release.yml"


def renovate_config() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(RENOVATE.read_text(encoding="utf-8")))


class DependencyAutomationTests(unittest.TestCase):
    def test_renovate_is_the_only_dependency_bot(self) -> None:
        self.assertTrue(RENOVATE.is_file())
        self.assertFalse(DEPENDABOT.exists())
        # GitHub auto-merge with required checks replaces the Mergify queue.
        self.assertFalse(MERGIFY.exists())

    def test_renovate_covers_supported_ecosystems_including_hash_locks(self) -> None:
        config = renovate_config()
        self.assertEqual(
            set(config["enabledManagers"]),
            {
                "github-actions",
                "pep621",
                "cargo",
                "npm",
                "gomod",
                "pip-compile",
                "custom.regex",
            },
        )
        self.assertEqual(config["timezone"], "Europe/Istanbul")
        self.assertEqual(config["minimumReleaseAge"], "7 days")
        # Branch CI runs on pull_request, not bare Renovate branches. With
        # minimumReleaseAge set, not-pending can hold PRs indefinitely.
        self.assertEqual(config["prCreation"], "immediate")
        self.assertEqual(config["internalChecksFilter"], "strict")
        # The pip-compile manager owns requirements/python: it updates the
        # reviewed .in pins and re-runs the recorded uv command so the hashed
        # .txt changes in the same pull request.
        self.assertNotIn("requirements/python/**", config["ignorePaths"])
        self.assertTrue(config["vulnerabilityAlerts"]["enabled"])
        self.assertEqual(config["vulnerabilityAlerts"]["prCreation"], "immediate")

    def test_green_updates_merge_through_github_auto_merge(self) -> None:
        config = renovate_config()
        self.assertIn("group:allNonMajor", config["extends"])
        self.assertTrue(config["automerge"])
        self.assertTrue(config["platformAutomerge"])
        self.assertEqual(config["automergeType"], "pr")
        # The ruleset of main requires heads that are up to date with main.
        # The Renovate docs no longer guarantee that rebaseWhen=auto keeps
        # branches current once platformAutomerge is on, because the platform
        # might automerge a branch that is behind the base branch.
        self.assertEqual(config["rebaseWhen"], "behind-base-branch")
        rules = config["packageRules"]
        major = next(rule for rule in rules if rule.get("matchUpdateTypes") == ["major"] and "matchDepNames" not in rule)
        self.assertEqual(major["minimumReleaseAge"], "14 days")
        runtime = next(rule for rule in rules if set(rule.get("matchDepNames", [])) == {"node", "pnpm"})
        self.assertFalse(runtime["enabled"])
        go = next(rule for rule in rules if rule.get("matchDepNames") == ["go"])
        self.assertEqual(go["groupSlug"], "go-toolchain")
        workflow_python = next(
            rule
            for rule in rules
            if rule.get("matchManagers") == ["github-actions"]
            and rule.get("matchDepNames") == ["python"]
        )
        self.assertEqual(workflow_python["matchDepTypes"], ["uses-with"])
        self.assertFalse(workflow_python["enabled"])

    def test_red_updates_cannot_exhaust_the_pr_limits(self) -> None:
        config = renovate_config()
        # Three failing PRs filled the old pool of three and pushed every
        # other update into "rate-limited" on the Dependency Dashboard (issue
        # 122), even the weekly non-major group and lock file maintenance.
        # The limits must stay finite (0 means no limit) yet leave room when
        # a few PRs go red.
        concurrent = config["prConcurrentLimit"]
        hourly = config["prHourlyLimit"]
        self.assertGreater(concurrent, 0)
        self.assertGreater(hourly, 0)
        red_prs_that_blocked = 3
        self.assertGreater(concurrent - red_prs_that_blocked, red_prs_that_blocked)
        # The schedule opens hourly periods between 03:00 and 06:00 on
        # Monday; inside one window the creation rate must be able to fill
        # the whole pool, so prHourlyLimit never becomes the bottleneck
        # instead.
        window = config["schedule"][0].split()[1]
        first_hour, _, last_hour = window.partition("-")
        scheduled_periods = int(last_hour) - int(first_hour) + 1
        self.assertGreaterEqual(hourly * scheduled_periods, concurrent)

    def test_types_node_major_stays_a_planned_upgrade(self) -> None:
        rules = renovate_config()["packageRules"]
        types_node = next(
            rule for rule in rules if rule.get("matchDepNames") == ["@types/node"]
        )
        self.assertEqual(types_node["matchUpdateTypes"], ["major"])
        self.assertFalse(types_node["enabled"])
        # The description must carry the reason: the types describe the API
        # of one Node.js release while node/package.json engines allow
        # Node.js 22 and later, so a major could type-check code against
        # functions that runtime does not have.
        description = types_node["description"]
        self.assertIn("API", description)
        self.assertIn("Node.js 22", description)

    def test_crates_io_auth_action_uses_a_resolvable_semver_comment(self) -> None:
        workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(
            workflow,
            r"rust-lang/crates-io-auth-action@[0-9a-f]{40} # v\d+\.\d+\.\d+",
        )


if __name__ == "__main__":
    unittest.main()
