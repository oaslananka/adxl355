from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github/workflows"
RENOVATE = REPO_ROOT / "renovate.json"
CODEQL = WORKFLOWS / "codeql.yml"
RELEASE = WORKFLOWS / "release.yml"
SCORECARD = WORKFLOWS / "scorecard.yml"
SECURITY_POLICY = REPO_ROOT / "SECURITY.md"
SUPPLY_CHAIN_DOC = REPO_ROOT / "docs/security/supply-chain.md"
SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")


def load_yaml(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load(path.read_text(encoding="utf-8")))


def workflow_commands(job: dict[str, Any]) -> str:
    return "\n".join(
        str(step.get("run", ""))
        for step in job.get("steps", [])
        if isinstance(step, dict)
    )


class SupplyChainTests(unittest.TestCase):
    def test_renovate_is_the_single_version_update_bot(self) -> None:
        config = cast(dict[str, Any], __import__("json").loads(RENOVATE.read_text()))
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
        self.assertNotIn("requirements/python/**", config["ignorePaths"])
        self.assertFalse((REPO_ROOT / ".github/dependabot.yml").exists())

    def test_python_build_backend_uses_patched_setuptools_floor(self) -> None:
        pyproject = (REPO_ROOT / "python/pyproject.toml").read_text(encoding="utf-8")
        # The build backend must stay an exact, hash-reproducible pin and
        # never fall below the version that fixes GHSA-h35f-9h28-mq5c /
        # CVE-2026-59890 (docs/security/supply-chain.md).
        self.assertRegex(pyproject, r'requires = \["setuptools==\d+(?:\.\d+)+"\]')
        ci_policy.assert_python_pin_at_least(
            self,
            pyproject,
            "setuptools",
            (83, 0, 0),
            location="python/pyproject.toml",
        )
        self.assertIn('requires-python = ">=3.11"', pyproject)
        self.assertIn('python_version = "3.11"', pyproject)

    def test_python_tool_hash_lock_policy_is_documented(self) -> None:
        policy = " ".join(SUPPLY_CHAIN_DOC.read_text(encoding="utf-8").split())
        for phrase in (
            "Hash-locked Python workflow tooling",
            "requirements/python/",
            "pip --require-hashes",
            "scripts/generate_python_locks.py --verify",
            "scripts/generate_python_locks.py --verify-hashes",
            "uv pip compile",
            "pip check",
            "No broken requirements found.",
            "--no-build-isolation --no-deps",
            "No private index or registry credential",
            "exclude-newer",
            "lockFileMaintenance",
        ):
            self.assertIn(phrase, policy)

    def test_codeql_write_permission_is_scoped_to_analysis_job(self) -> None:
        workflow = load_yaml(CODEQL)
        self.assertEqual(
            workflow["permissions"], {"contents": "read", "packages": "read"}
        )
        self.assertEqual(
            workflow["jobs"]["analyze"]["permissions"],
            {"contents": "read", "packages": "read", "security-events": "write"},
        )

    def test_codeql_is_primary_sast_for_supported_languages(self) -> None:
        workflow = load_yaml(CODEQL)
        permissions = workflow["permissions"]
        self.assertEqual(permissions["contents"], "read")
        self.assertEqual(permissions["packages"], "read")
        triggers = workflow["on"]
        self.assertIn("pull_request", triggers)
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)

        job = workflow["jobs"]["analyze"]
        self.assertEqual(job["permissions"]["security-events"], "write")
        matrix = job["strategy"]["matrix"]["include"]
        self.assertEqual(
            {entry["language"] for entry in matrix},
            {"c-cpp", "python", "javascript-typescript", "go"},
        )
        self.assertEqual({entry["build_mode"] for entry in matrix}, {"manual", "none"})
        actions = [
            str(step["uses"])
            for step in job["steps"]
            if isinstance(step, dict) and "uses" in step
        ]
        self.assertTrue(
            any(action.startswith("github/codeql-action/init@") for action in actions)
        )
        self.assertTrue(
            any(
                action.startswith("github/codeql-action/analyze@") for action in actions
            )
        )
        commands = workflow_commands(job)
        self.assertIn("cmake -S c", commands)
        self.assertIn("go build ./...", commands)

    def test_all_external_workflow_actions_are_immutable(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            workflow = load_yaml(path)
            for job_name, job in workflow.get("jobs", {}).items():
                if "uses" in job:
                    reusable = str(job["uses"])
                    if reusable.startswith("./"):
                        continue
                    self.assertRegex(reusable, SHA_PIN, f"{path.name}:{job_name}")
                for step in job.get("steps", []):
                    if not isinstance(step, dict) or "uses" not in step:
                        continue
                    action = str(step["uses"])
                    if action.startswith("./"):
                        continue
                    self.assertRegex(action, SHA_PIN, f"{path.name}:{action}")

    def test_reviewed_action_comments_match_immutable_release_pins(self) -> None:
        # Infrequently changed CI/toolchain actions remain on explicitly
        # reviewed SHAs. A reviewed update may move the pin forward, but
        # every occurrence must still carry one shared SHA + semver
        # annotation that never drops below the reviewed minimum version,
        # so an ordinary minor or major release keeps this test green
        # without an edit here.
        reviewed_minimums = {
            "actions/checkout": (7, 0, 1),
            "actions/setup-node": (7, 2, 0),
            "actions/setup-go": (7, 1, 0),
            "actions/upload-artifact": (7, 0, 1),
            "actions/download-artifact": (8, 0, 1),
        }
        for action, minimum in reviewed_minimums.items():
            ci_policy.assert_action_pin_floor(
                self, action, minimum=minimum, require_present=True
            )

    def test_workflows_declare_least_privilege_permissions(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            workflow = load_yaml(path)
            self.assertIn("permissions", workflow, path.name)
            self.assertNotEqual(workflow["permissions"], "write-all", path.name)
            self.assertNotIn("actions", workflow.get("permissions", {}), path.name)

        release = load_yaml(RELEASE)
        bundle = release["jobs"]["release-bundle"]
        self.assertEqual(
            bundle["permissions"],
            {
                "contents": "read",
                "id-token": "write",
                "attestations": "write",
                "artifact-metadata": "write",
            },
        )

    def test_release_bundle_has_sbom_high_severity_gate_and_oidc_attestations(
        self,
    ) -> None:
        release = load_yaml(RELEASE)
        job = release["jobs"]["release-bundle"]
        steps = job["steps"]
        actions = [str(step.get("uses", "")) for step in steps]
        commands = workflow_commands(job)
        rendered = RELEASE.read_text(encoding="utf-8")

        self.assertTrue(
            any(action.startswith("anchore/sbom-action@") for action in actions)
        )
        scan = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("anchore/scan-action@")
        )
        self.assertEqual(scan["with"]["severity-cutoff"], "high")
        self.assertTrue(scan["with"]["fail-build"])
        self.assertFalse(scan["with"]["only-fixed"])
        self.assertIn("prepare_sbom_input.py", commands)
        self.assertIn("finalize_release_sbom.py", commands)
        self.assertIn("release.syft.spdx.json", rendered)
        self.assertIn("SBOM_FINALIZE.json", rendered)
        self.assertIn("sbom-input", rendered)
        self.assertIn("SBOM_INPUT.json", rendered)
        self.assertIn("release.spdx.json", rendered)
        self.assertIn("release-vulnerabilities.json", rendered)
        sbom = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("anchore/sbom-action@")
        )
        # Reviewed scanner versions: a reviewed update may raise them,
        # but the release gate may never scan with an older scanner.
        ci_policy.assert_version_at_least(
            self,
            str(sbom["with"]["syft-version"]),
            (1, 49, 0),
            location="release.yml anchore/sbom-action syft-version",
        )
        ci_policy.assert_version_at_least(
            self,
            str(scan["with"]["grype-version"]),
            (0, 116, 0),
            location="release.yml anchore/scan-action grype-version",
        )
        self.assertIn("RELEASE_SHA256SUMS", rendered)
        self.assertIn("RELEASE_BUNDLE_SHA256SUMS", rendered)
        self.assertIn("tar -czf", commands)

        attestations = [
            step
            for step in steps
            if str(step.get("uses", "")).startswith("actions/attest@")
        ]
        self.assertEqual(len(attestations), 2)
        self.assertTrue(
            any("sbom-path" in step.get("with", {}) for step in attestations)
        )
        self.assertTrue(
            any("sbom-path" not in step.get("with", {}) for step in attestations)
        )
        self.assertNotRegex(
            rendered, r"secrets\.(PYPI|NPM|CARGO|TWINE|REGISTRY).*TOKEN"
        )

    def test_security_policy_has_private_reporting_and_response_targets(self) -> None:
        text = SECURITY_POLICY.read_text(encoding="utf-8")
        self.assertIn(
            "https://github.com/oaslananka/adxl355/security/advisories/new", text
        )
        self.assertIn("48 hours", text)
        self.assertIn("7 calendar days", text)
        self.assertIn("90 days", text)
        self.assertIn("Do not open a public issue", text)

    def test_supply_chain_policy_assigns_one_primary_control_per_category(self) -> None:
        text = SUPPLY_CHAIN_DOC.read_text(encoding="utf-8")
        for phrase in (
            "Dependabot",
            "Dependency Review",
            "CodeQL",
            "Grype",
            "full commit SHA",
            "GitHub OIDC",
            "trusted publishing",
            "no long-lived registry token",
            "gh attestation verify",
        ):
            self.assertIn(phrase, text)
        self.assertIn("PyPI", text)
        self.assertIn("npm", text)
        self.assertIn("crates.io", text)
        self.assertIn("Go", text)

    def test_dependency_review_severity_matches_workflow_policy(self) -> None:
        workflow = load_yaml(WORKFLOWS / "dependency-review.yml")
        steps = workflow["jobs"]["dependency-review"]["steps"]
        review = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("actions/dependency-review-action@")
        )
        severity = str(review["with"]["fail-on-severity"])
        self.assertIn(severity, {"low", "moderate", "high", "critical"})

        text = SUPPLY_CHAIN_DOC.read_text(encoding="utf-8")
        row_match = re.search(
            r"(?m)^\|[^\n]*Dependency Review[^\n]*\|[^\n]*$",
            text,
        )
        self.assertIsNotNone(row_match, "Dependency Review table row missing")
        row = row_match.group(0)
        self.assertRegex(
            row.lower(),
            rf"\b{re.escape(severity.lower())}\b",
            f"Dependency Review row must mention configured fail-on-severity {severity!r}: {row}",
        )

        gate_match = re.search(
            r"(?m)^Pull requests are blocked when Dependency Review.*$",
            text,
        )
        self.assertIsNotNone(gate_match, "Dependency Review gate prose missing")
        self.assertRegex(
            gate_match.group(0).lower(),
            rf"\b{re.escape(severity.lower())}\b",
            f"Dependency Review gate prose must mention configured fail-on-severity {severity!r}: {gate_match.group(0)}",
        )

    def test_scorecard_is_bounded_pinned_and_least_privilege(self) -> None:
        workflow = load_yaml(SCORECARD)
        triggers = workflow.get("on", workflow.get(True, {}))
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        self.assertIn("branch_protection_rule", triggers)
        self.assertEqual(workflow["permissions"], {"contents": "read"})

        job = workflow["jobs"]["analysis"]
        self.assertEqual(
            job["permissions"],
            {"contents": "read", "security-events": "write", "id-token": "write"},
        )
        steps = job["steps"]
        scorecard = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("ossf/scorecard-action@")
        )
        # Reviewed scorecard pin: SHA-pinned with a semver annotation and
        # never below the reviewed minimum release.
        ci_policy.assert_action_pin_floor(
            self,
            "ossf/scorecard-action",
            minimum=(2, 6, 0),
            require_present=True,
        )
        self.assertEqual(scorecard["with"]["results_format"], "sarif")
        self.assertTrue(scorecard["with"]["publish_results"])
        artifact = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith("actions/upload-artifact@")
        )
        self.assertEqual(artifact["with"]["retention-days"], 5)
        upload = next(
            step
            for step in steps
            if str(step.get("uses", "")).startswith(
                "github/codeql-action/upload-sarif@"
            )
        )
        self.assertEqual(upload["with"]["category"], "openssf-scorecard")

    def test_publishing_guide_does_not_require_long_lived_tokens(self) -> None:
        text = (REPO_ROOT / "docs/publishing.md").read_text(encoding="utf-8")
        self.assertIn("Trusted Publisher", text)
        self.assertIn("trusted-publishing-only", text)
        self.assertIn("No long-lived registry token", text)
        self.assertNotIn("~/.pypirc", text)
        self.assertNotIn("npm login", text)
        self.assertNotIn("cargo login", text)


if __name__ == "__main__":
    unittest.main()
