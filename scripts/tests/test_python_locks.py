from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, cast
from unittest import mock

from scripts.generate_python_locks import (
    LOCK_ROOT,
    LockError,
    Requirement,
    compile_argv,
    latest_report,
    parse_input,
    parse_lock,
    recorded_command,
    release_hashes,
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
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory) / "invalid-policy-test.in"
            for content in (
                "pytest>=8\n",
                "pkg @ https://example.invalid/pkg.whl\n",
                "--extra-index-url https://example.invalid/simple\n",
                "pytest==8.4.2\npytest==8.4.2\n",
            ):
                temporary.write_text(content)
                with self.assertRaises(LockError):
                    parse_input(temporary)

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

    def test_lock_inputs_hold_only_direct_tools(self) -> None:
        expected = {
            "ci-quality": {"build", "mypy", "ruff", "setuptools", "wheel"},
            "ci-test": {"coverage", "pytest", "pyyaml"},
            "consistency": {"pytest", "pyyaml", "setuptools", "wheel"},
            "hil-build": {"setuptools", "wheel"},
            "hil-i2c": {"smbus2"},
            "hil-spi": {"spidev"},
            "platformio": {"platformio"},
            "release": {"build", "setuptools", "wheel"},
        }
        for group, tools in expected.items():
            with self.subTest(group=group):
                direct = {
                    requirement.normalized_name
                    for requirement in parse_input(LOCK_ROOT / f"{group}.in")
                }
                self.assertEqual(direct, tools)

    def test_marker_backports_are_resolver_chosen_not_direct_pins(self) -> None:
        direct = {
            requirement.normalized_name
            for requirement in parse_input(LOCK_ROOT / "ci-test.in")
        }
        for backport in ("exceptiongroup", "tomli", "typing-extensions"):
            self.assertNotIn(backport, direct)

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
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "ci-test.in"
            source.write_bytes((LOCK_ROOT / "ci-test.in").read_bytes())
            current = parse_lock(LOCK_ROOT / "ci-test.txt")["pytest"][0]
            lock = root / "mismatch-test.txt"
            lock.write_text(
                (LOCK_ROOT / "ci-test.txt")
                .read_text(encoding="utf-8")
                .replace(f"pytest=={current}", "pytest==0.0.0", 1),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(LockError, "does not match"):
                verify_pair(source, lock)

    def test_verify_reports_a_header_command_renovate_could_not_rerun(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "ci-test.in"
            source.write_bytes((LOCK_ROOT / "ci-test.in").read_bytes())
            lines = (LOCK_ROOT / "ci-test.txt").read_text(encoding="utf-8").splitlines()
            # Same locked packages, but without --python-version: Renovate
            # would run this command with a different Python resolution.
            lines[1] = (
                "#    uv pip compile --generate-hashes"
                " --output-file=requirements/python/ci-test.txt"
                " requirements/python/ci-test.in"
            )
            lock = root / "header-test.txt"
            lock.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(LockError, "recorded command"):
                verify_pair(source, lock)

    def test_verify_pair_requires_resolver_provenance_for_extra_packages(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "ci-test.in"
            source.write_bytes((LOCK_ROOT / "ci-test.in").read_bytes())
            content = (LOCK_ROOT / "ci-test.txt").read_text(encoding="utf-8")

            solver_chosen = root / "solver-chosen.txt"
            solver_chosen.write_text(
                content
                + "zzz-extra==1.0.0 \\\n"
                + f"    --hash=sha256:{'a' * 64}\n"
                + "    # via pytest\n",
                encoding="utf-8",
            )
            verify_pair(source, solver_chosen)

            resolver_less = root / "resolver-less.txt"
            resolver_less.write_text(
                content
                + "zzz-extra==1.0.0 \\\n"
                + f"    --hash=sha256:{'a' * 64}\n"
                + "    # via -r requirements/python/ci-test.in\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(LockError, "resolver package"):
                verify_pair(source, resolver_less)

    def test_verify_hashes_allows_added_files_but_rejects_unknown_digests(
        self,
    ) -> None:
        # Offline proof that the hash check allows extra public PyPI files
        # (including yanked files) but rejects a locked digest that no file of
        # the exact release version provides.
        locked: dict[tuple[str, str], tuple[str, ...]] = {}
        for path in sorted(LOCK_ROOT.glob("*.txt")):
            for name, (version, hashes) in parse_lock(path).items():
                locked[(name, version)] = hashes

        def exact(requirement: Requirement) -> list[str]:
            return list(locked[(requirement.normalized_name, requirement.version)])

        def with_added_file(requirement: Requirement) -> list[str]:
            return exact(requirement) + ["e" * 64]

        verify_hashes(with_added_file)

        tampered = {"done": False}

        def unknown_digest(requirement: Requirement) -> list[str]:
            hashes = exact(requirement)
            if requirement.normalized_name == "pytest" and not tampered["done"]:
                tampered["done"] = True
                hashes[0] = "0" * 64
            return hashes

        with self.assertRaisesRegex(LockError, "hashes do not match"):
            verify_hashes(unknown_digest)
        self.assertTrue(tampered["done"])

    def test_release_hashes_includes_yanked_files_for_exact_version(self) -> None:
        payload = {
            "urls": [
                {"digests": {"sha256": "a" * 64}, "yanked": False},
                {"digests": {"sha256": "b" * 64}, "yanked": "superseded"},
            ]
        }
        with mock.patch(
            "scripts.generate_python_locks.pypi_json", return_value=payload
        ):
            self.assertEqual(
                release_hashes(Requirement("demo", "1.0.0")),
                ["a" * 64, "b" * 64],
            )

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
        # pip check must still fail for anything besides those known gaps, while
        # a future complete closure reporting no problems also succeeds. The
        # tolerated package names come from one job-level definition.
        self.assertIn("No broken requirements found.", embedded)
        self.assertIn(
            "PLATFORMIO_ABSENT_PACKAGES: starlette uvicorn wsproto", embedded
        )
        self.assertIn(
            'requires (${absent_regex}), which is not installed', embedded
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
