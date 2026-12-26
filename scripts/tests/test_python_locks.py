from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any, cast

from scripts.generate_python_locks import (
    LOCK_ROOT,
    LockError,
    compile_argv,
    latest_report,
    parse_input,
    parse_lock,
    recorded_command,
    verify,
    verify_hashes,
    verify_pair,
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
        for name, version in {
            "exceptiongroup": "1.3.1",
            "tomli": "2.4.1",
            "typing-extensions": "4.16.0",
        }.items():
            self.assertEqual(packages[name][0], version)

    def test_renovate_updates_locks_through_the_pip_compile_manager(self) -> None:
        data = cast(dict[str, Any], json.loads(RENOVATE.read_text()))
        self.assertIn("pep621", data["enabledManagers"])
        self.assertIn("pip-compile", data["enabledManagers"])
        self.assertEqual(data["minimumReleaseAge"], "7 days")
        # The pip-compile manager matches the generated .txt files only; it
        # re-runs the uv command recorded in the header so the reviewed .in
        # and the hashed .txt change in the same pull request.
        self.assertNotIn("requirements/python/**", data["ignorePaths"])
        patterns = data["pip-compile"]["managerFilePatterns"]
        self.assertTrue(
            any(
                re.fullmatch(pattern.strip("/"), "requirements/python/ci-test.txt")
                for pattern in patterns
            )
        )
        self.assertFalse(
            any(
                re.fullmatch(pattern.strip("/"), "requirements/python/ci-test.in")
                for pattern in patterns
            )
        )
        self.assertFalse((REPO_ROOT / ".github" / "dependabot.yml").exists())

    def test_every_lock_header_records_the_command_renovate_reruns(self) -> None:
        for source, lock in (
            (path, path.with_suffix(".txt")) for path in sorted(LOCK_ROOT.glob("*.in"))
        ):
            with self.subTest(group=source.stem):
                self.assertEqual(recorded_command(lock), compile_argv(source))

    def test_verify_reports_a_version_mismatch_between_input_and_lock(self) -> None:
        source = LOCK_ROOT / "ci-test.in"
        temporary = LOCK_ROOT / "mismatch-test.txt"
        try:
            content = (LOCK_ROOT / "ci-test.txt").read_text(encoding="utf-8")
            temporary.write_text(
                content.replace("pytest==9.1.1", "pytest==9.0.0", 1),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(LockError, "does not match"):
                verify_pair(source, temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def test_verify_reports_a_header_command_renovate_could_not_rerun(self) -> None:
        source = LOCK_ROOT / "ci-test.in"
        temporary = LOCK_ROOT / "header-test.txt"
        try:
            lines = (LOCK_ROOT / "ci-test.txt").read_text(encoding="utf-8").splitlines()
            # Same locked packages, but without --python-version: Renovate
            # would run this command with a different Python resolution.
            lines[1] = (
                "#    uv pip compile --generate-hashes"
                " --output-file=requirements/python/ci-test.txt"
                " requirements/python/ci-test.in"
            )
            temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(LockError, "recorded command"):
                verify_pair(source, temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def test_verify_reports_a_changed_hash_set(self) -> None:
        # Offline proof that the repository hash check compares each locked
        # hash set with an independent source (in CI: the public PyPI release
        # files), not just the lock's own structure.
        locked: dict[tuple[str, str], tuple[str, ...]] = {}
        for path in sorted(LOCK_ROOT.glob("*.txt")):
            for name, (version, hashes) in parse_lock(path).items():
                locked[(name, version)] = hashes
        tampered = {"done": False}

        def lookup(requirement: object) -> list[str]:
            name = getattr(requirement, "normalized_name")
            version = getattr(requirement, "version")
            hashes = list(locked[(name, version)])
            if name == "pytest" and not tampered["done"]:
                tampered["done"] = True
                hashes[0] = "0" * 64
            return hashes

        verify_hashes(
            lambda requirement: list(
                locked[(requirement.normalized_name, requirement.version)]
            )
        )
        with self.assertRaisesRegex(LockError, "hashes do not match"):
            verify_hashes(lookup)
        self.assertTrue(tampered["done"])

    def test_workflow_hash_verification_compares_against_pypi(self) -> None:
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("generate_python_locks.py --verify-hashes", text)
        self.assertIn("generate_python_locks.py --verify", text)

    def test_workflow_lock_installs_run_pip_check(self) -> None:
        # Pins are reviewed per package, so CI must also notice a set of
        # individually pinned versions that no longer fits together.
        for workflow in ("ci.yml", "hil.yml", "release.yml", "sonar.yml"):
            text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
            self.assertIn("pip check", text, workflow)
        embedded = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        # The PlatformIO environment deliberately lacks its web/server stack;
        # pip check must still fail for anything besides those known gaps.
        self.assertIn(
            "requires (starlette|uvicorn|wsproto), which is not installed",
            embedded,
        )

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
