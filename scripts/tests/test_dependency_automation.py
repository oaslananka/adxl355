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

    def test_renovate_covers_supported_ecosystems_and_preserves_custom_locks(self) -> None:
        config = renovate_config()
        self.assertEqual(
            set(config["enabledManagers"]),
            {"github-actions", "pep621", "cargo", "npm", "gomod"},
        )
        self.assertEqual(config["timezone"], "Europe/Istanbul")
        self.assertEqual(config["minimumReleaseAge"], "7 days")
        # Branch CI runs on pull_request, not bare Renovate branches. With
        # minimumReleaseAge set, not-pending can hold PRs indefinitely.
        self.assertEqual(config["prCreation"], "immediate")
        self.assertEqual(config["internalChecksFilter"], "strict")
        self.assertIn("requirements/python/**", config["ignorePaths"])
        self.assertTrue(config["vulnerabilityAlerts"]["enabled"])
        self.assertEqual(config["vulnerabilityAlerts"]["prCreation"], "immediate")

    def test_green_updates_merge_through_github_auto_merge(self) -> None:
        config = renovate_config()
        self.assertIn("group:allNonMajor", config["extends"])
        self.assertTrue(config["automerge"])
        self.assertTrue(config["platformAutomerge"])
        self.assertEqual(config["automergeType"], "pr")
        self.assertLessEqual(config["prConcurrentLimit"], 3)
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

    def test_crates_io_auth_action_uses_a_resolvable_semver_comment(self) -> None:
        workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(
            workflow,
            r"rust-lang/crates-io-auth-action@[0-9a-f]{40} # v\d+\.\d+\.\d+",
        )


if __name__ == "__main__":
    unittest.main()
