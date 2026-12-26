from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any, cast

from scripts.generate_python_locks import (
    LOCK_ROOT,
    LockError,
    latest_report,
    parse_input,
    parse_lock,
    verify,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
RENOVATE = REPO_ROOT / "renovate.json"
LOCK_NAMES = {
    "ci-quality",
    "ci-test",
    "consistency",
    "hil-build",
    "hil-i2c",
    "hil-spi",
    "platformio",
    "release",
}


class PythonLockTests(unittest.TestCase):
    def test_all_committed_locks_match_exact_review_inputs(self) -> None:
        verify()
        self.assertEqual({path.stem for path in LOCK_ROOT.glob("*.in")}, LOCK_NAMES)
        self.assertEqual({path.stem for path in LOCK_ROOT.glob("*.txt")}, LOCK_NAMES)
        for source in LOCK_ROOT.glob("*.in"):
            self.assertGreater(len(parse_input(source)), 0)
            self.assertGreater(len(parse_lock(source.with_suffix(".txt"))), 0)

    def test_lock_inputs_reject_ranges_urls_indexes_and_duplicates(self) -> None:
        temporary = LOCK_ROOT / "invalid-policy-test.in"
        try:
            for content in (
                "pytest>=8\n",
                "pkg @ https://example.invalid/pkg.whl\n",
                "--extra-index-url https://example.invalid/simple\n",
                "pytest==8.4.2\npytest==8.4.2\n",
            ):
                temporary.write_text(content)
                with self.assertRaises(LockError):
                    parse_input(temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def test_workflow_downloads_use_hash_locks(self) -> None:
        rendered = "\n".join(
            path.read_text() for path in sorted(WORKFLOWS.glob("*.yml"))
        )
        for package in (
            "pytest==",
            "ruff==",
            "mypy==",
            "build==",
            "spidev==",
            "smbus2==",
        ):
            self.assertNotIn(package, rendered)
        lock_installs = re.findall(
            r"python -m pip install(?P<body>.*?)-r requirements/python/[A-Za-z0-9-]+\.txt",
            rendered,
            flags=re.DOTALL,
        )
        self.assertGreaterEqual(len(lock_installs), 5)
        for command in lock_installs:
            self.assertIn("--require-hashes", command)
            self.assertIn("--no-deps", command)
        self.assertIn("-r ../requirements/python/ci-test.txt", rendered)
        self.assertIn("-r ../requirements/python/ci-quality.txt", rendered)
        self.assertIn("--no-build-isolation --no-deps -e ./python", rendered)
        self.assertGreaterEqual(rendered.count("PIP_CONFIG_FILE: /dev/null"), 3)
        self.assertGreaterEqual(
            rendered.count("PIP_INDEX_URL: https://pypi.org/simple"), 3
        )
        self.assertNotIn("piwheels", rendered.lower())
        self.assertIn("--no-deps dist/*.whl", rendered)

    def test_python_310_test_lock_includes_marker_backports(self) -> None:
        packages = parse_lock(LOCK_ROOT / "ci-test.txt")
        # The marker backports must stay in the lock for the lowest
        # supported interpreter; their reviewed pins may move forward.
        for name in ("exceptiongroup", "tomli", "typing-extensions"):
            with self.subTest(package=name):
                self.assertIn(name, packages)
                self.assertRegex(packages[name][0], r"^\d+(?:\.\d+)+$")

    def test_custom_locks_use_generator_not_renovate(self) -> None:
        data = cast(dict[str, Any], json.loads(RENOVATE.read_text()))
        self.assertIn("pep621", data["enabledManagers"])
        self.assertEqual(data["minimumReleaseAge"], "7 days")
        self.assertIn("requirements/python/**", data["ignorePaths"])
        self.assertFalse((REPO_ROOT / ".github" / "dependabot.yml").exists())

    def test_latest_report_is_read_only_grouped_and_deduplicated(self) -> None:
        seen: list[str] = []

        def lookup(requirement: object) -> str:
            normalized_name = getattr(requirement, "normalized_name")
            version = getattr(requirement, "version")
            seen.append(normalized_name)
            if normalized_name == "pytest":
                return "99.0.0"
            return version

        before = {
            path: path.read_bytes()
            for path in sorted(LOCK_ROOT.glob("*"))
            if path.is_file()
        }
        report = latest_report(lookup)
        after = {path: path.read_bytes() for path in before}
        self.assertEqual(before, after)
        self.assertEqual(report["status"], "outdated")
        outdated = report["outdated"]
        self.assertTrue(isinstance(outdated, list))
        pytest_entries = [entry for entry in outdated if entry["package"] == "pytest"]
        self.assertEqual(
            {entry["group"] for entry in pytest_entries}, {"ci-test", "consistency"}
        )
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(report["packages_checked"], len(set(seen)))
        self.assertEqual(report["groups_checked"], len(LOCK_NAMES))

    def test_lock_files_contain_only_pypi_sha256_material(self) -> None:
        for path in sorted(LOCK_ROOT.glob("*.txt")):
            text = path.read_text()
            self.assertNotIn("https://", text)
            self.assertNotIn("--index-url", text)
            self.assertNotIn("--trusted-host", text)
            self.assertRegex(text, r"--hash=sha256:[0-9a-f]{64}")


if __name__ == "__main__":
    unittest.main()
