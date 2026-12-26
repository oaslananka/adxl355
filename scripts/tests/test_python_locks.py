from __future__ import annotations

import http.client
import io
import json
import re
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, cast
from unittest import mock

from scripts.generate_python_locks import (
    LOCK_ROOT,
    PYPI_ATTEMPTS,
    LockError,
    Requirement,
    compile_argv,
    compile_arguments,
    generate,
    latest_release,
    latest_report,
    main,
    parse_input,
    parse_lock,
    parse_lock_entries,
    pypi_json,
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
        self.assertIn("PLATFORMIO_ABSENT_PACKAGES: starlette uvicorn wsproto", embedded)
        self.assertIn("requires (${absent_regex}), which is not installed", embedded)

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

    def test_parse_input_rejects_malformed_unsorted_and_empty_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content in (
                ("unsorted.in", "z==1.0.0\na==1.0.0\n"),
                ("syntax.in", "not-a-pin\n"),
                ("empty.in", "# only a comment\n\n"),
            ):
                path = root / name
                path.write_text(content, encoding="utf-8")
                with self.subTest(name=name), self.assertRaises(LockError):
                    parse_input(path)
            commented = root / "commented.in"
            commented.write_text("# header\n\n  \npkg==1.0.0\n", encoding="utf-8")
            self.assertEqual(
                [requirement.line for requirement in parse_input(commented)],
                ["pkg==1.0.0"],
            )

    def test_parse_lock_entries_rejects_malformed_lock_structures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(LockError, "missing generated lock"):
                parse_lock_entries(root / "missing.txt")
            digest = "a" * 64
            cases = {
                "empty.txt": ("", "generated lock is empty"),
                "unsafe.txt": (
                    f"pkg==1.0.0 @ https://example.invalid/pkg.whl \\\n"
                    f"    --hash=sha256:{digest}\n",
                    "unsafe lock directive",
                ),
                "continuation.txt": (
                    f"pkg==1.0.0\n    --hash=sha256:{digest}\n",
                    "must continue to hashes",
                ),
                "syntax.txt": (
                    f"not-a-pin \\\n    --hash=sha256:{digest}\n",
                    "invalid locked requirement",
                ),
                "nohash.txt": (
                    "pkg==1.0.0 \\\n    # via pytest\n",
                    "has no SHA-256 hashes",
                ),
                "unsorted-hashes.txt": (
                    f"pkg==1.0.0 \\\n"
                    f"    --hash=sha256:{'b' * 64} \\\n"
                    f"    --hash=sha256:{'a' * 64}\n",
                    "not sorted/unique",
                ),
                "unsorted.txt": (
                    f"z==1.0.0 \\\n    --hash=sha256:{digest}\n"
                    f"a==1.0.0 \\\n    --hash=sha256:{digest}\n",
                    "not sorted",
                ),
                "duplicate.txt": (
                    f"pkg==1.0.0 \\\n    --hash=sha256:{digest}\n"
                    f"pkg==1.0.0 \\\n    --hash=sha256:{digest}\n",
                    "duplicate package",
                ),
            }
            for name, (content, message) in cases.items():
                path = root / name
                path.write_text(content, encoding="utf-8")
                with (
                    self.subTest(name=name),
                    self.assertRaisesRegex(LockError, message),
                ):
                    parse_lock_entries(path)

    def test_parse_lock_via_handles_blocks_other_comments_and_missing_spaces(
        self,
    ) -> None:
        digest = "a" * 64
        content = (
            "# generated\n"
            "alpha==1.0.0 \\\n"
            f"    --hash=sha256:{digest}\n"
            "    # via\n"
            "    #   parent-one\n"
            "    #   parent-two\n"
            "#not-a-via-comment\n"
            "beta==1.0.0 \\\n"
            f"    --hash=sha256:{digest}\n"
            "    # another comment\n"
            "gamma==1.0.0 \\\n"
            f"    --hash=sha256:{digest}\n"
            "    # via pytest\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "via.txt"
            path.write_text(content, encoding="utf-8")
            entries = parse_lock_entries(path)
        self.assertEqual(entries["alpha"].via, ("parent-one", "parent-two"))
        self.assertEqual(entries["beta"].via, ())
        self.assertEqual(entries["gamma"].via, ("pytest",))

    def test_recorded_command_rejects_a_header_without_a_command(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "missing-command.txt"
            missing.write_text(
                "# autogenerated by uv\n# a comment without a command\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(LockError, "no recorded uv pip compile"):
                recorded_command(missing)
            no_args = root / "no-args.txt"
            no_args.write_text("# autogenerated by uv\n#    uv\n", encoding="utf-8")
            self.assertEqual(recorded_command(no_args), ["uv"])

    def test_compile_arguments_rejects_unknown_groups_and_outside_paths(self) -> None:
        with self.assertRaisesRegex(LockError, "no uv pip compile options"):
            compile_arguments(LOCK_ROOT / "unknown.in")
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch("scripts.generate_python_locks.REPO_ROOT", Path(directory)):
                with self.assertRaisesRegex(LockError, "outside the repository"):
                    compile_arguments(LOCK_ROOT / "ci-test.in")

    def test_generate_requires_uv_and_reports_subprocess_failures(self) -> None:
        with (
            mock.patch(
                "scripts.generate_python_locks.shutil.which", return_value=None
            ) as which,
            mock.patch("scripts.generate_python_locks.subprocess.run") as run,
        ):
            with self.assertRaisesRegex(LockError, "uv is required"):
                generate()
            which.assert_called_once_with("uv")
            run.assert_not_called()

        failed = mock.Mock(returncode=1, stderr="resolution failed\n")
        with (
            mock.patch(
                "scripts.generate_python_locks.shutil.which",
                return_value="/usr/bin/uv",
            ),
            mock.patch(
                "scripts.generate_python_locks.subprocess.run", return_value=failed
            ),
        ):
            with self.assertRaisesRegex(
                LockError, "uv pip compile failed: resolution failed"
            ):
                generate()

        with (
            mock.patch(
                "scripts.generate_python_locks.shutil.which",
                return_value="/usr/bin/uv",
            ),
            mock.patch(
                "scripts.generate_python_locks.subprocess.run",
                side_effect=FileNotFoundError,
            ),
        ):
            with self.assertRaisesRegex(LockError, "uv is required"):
                generate()

    def test_generate_compiles_every_lock_then_verifies(self) -> None:
        completed = mock.Mock(returncode=0, stderr="")
        with (
            mock.patch(
                "scripts.generate_python_locks.shutil.which",
                return_value="/usr/bin/uv",
            ),
            mock.patch(
                "scripts.generate_python_locks.subprocess.run", return_value=completed
            ) as run,
            mock.patch("scripts.generate_python_locks.verify") as verify_lock,
            mock.patch("scripts.generate_python_locks.verify_hashes") as verify_hash,
        ):
            generate()
        self.assertEqual(run.call_count, len(LOCK_NAMES))
        for call in run.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[:4], ["uv", "pip", "compile", "--generate-hashes"])
            self.assertEqual(call.kwargs["executable"], "/usr/bin/uv")
            self.assertEqual(call.kwargs["cwd"], REPO_ROOT)
        verify_lock.assert_called_once_with()
        verify_hash.assert_called_once_with()

    def test_pypi_json_reports_malformed_and_unavailable_metadata(self) -> None:
        with (
            mock.patch(
                "scripts.generate_python_locks.urllib.request.urlopen",
                side_effect=OSError("offline"),
            ),
            mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
        ):
            with self.assertRaisesRegex(LockError, "cannot read PyPI metadata"):
                pypi_json("https://pypi.org/pypi/demo/1.0.0/json", "demo==1.0.0")
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list], [1.0, 2.0, 4.0]
        )
        with mock.patch(
            "scripts.generate_python_locks.urllib.request.urlopen",
            return_value=io.BytesIO(b"{"),
        ):
            with self.assertRaisesRegex(LockError, "cannot read PyPI metadata"):
                pypi_json("https://pypi.org/pypi/demo/1.0.0/json", "demo==1.0.0")
        with mock.patch(
            "scripts.generate_python_locks.urllib.request.urlopen",
            return_value=io.BytesIO(b"[]"),
        ):
            with self.assertRaisesRegex(LockError, "not a JSON object"):
                pypi_json("https://pypi.org/pypi/demo/1.0.0/json", "demo==1.0.0")
        with mock.patch(
            "scripts.generate_python_locks.urllib.request.urlopen",
            return_value=io.BytesIO(b'{"urls": []}'),
        ):
            self.assertEqual(
                pypi_json("https://pypi.org/pypi/demo/1.0.0/json", "demo==1.0.0"),
                {"urls": []},
            )

    def test_pypi_json_retries_two_failures_then_returns_the_payload(self) -> None:
        payload = {"urls": [{"filename": "demo-1.0.0.tar.gz"}]}
        url = "https://pypi.org/pypi/demo/1.0.0/json"
        with (
            mock.patch(
                "scripts.generate_python_locks.urllib.request.urlopen",
                side_effect=[
                    OSError("connection reset"),
                    urllib.error.URLError("timed out"),
                    io.BytesIO(json.dumps(payload).encode("utf-8")),
                ],
            ) as fetch,
            mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
        ):
            self.assertEqual(pypi_json(url, "demo==1.0.0"), payload)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.0, 2.0])

    def test_pypi_json_retries_a_permanent_503_up_to_the_attempt_limit(self) -> None:
        url = "https://pypi.org/pypi/demo/1.0.0/json"
        error = urllib.error.HTTPError(
            url, 503, "Service Unavailable", {"Content-Type": "text/html"}, None
        )
        with (
            mock.patch(
                "scripts.generate_python_locks.urllib.request.urlopen",
                side_effect=error,
            ) as fetch,
            mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
        ):
            with self.assertRaises(LockError) as raised:
                pypi_json(url, "demo==1.0.0")
        self.assertEqual(fetch.call_count, PYPI_ATTEMPTS)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list], [1.0, 2.0, 4.0]
        )
        message = str(raised.exception)
        self.assertIn("cannot read PyPI metadata for demo==1.0.0", message)
        self.assertIn("Service Unavailable", message)

    def test_pypi_json_fails_at_once_for_an_unknown_version(self) -> None:
        url = "https://pypi.org/pypi/demo/1.0.0/json"
        error = urllib.error.HTTPError(url, 404, "Not Found", None, None)
        with (
            mock.patch(
                "scripts.generate_python_locks.urllib.request.urlopen",
                side_effect=error,
            ) as fetch,
            mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
        ):
            with self.assertRaisesRegex(LockError, "cannot read PyPI metadata"):
                pypi_json(url, "demo==1.0.0")
        fetch.assert_called_once()
        sleep.assert_not_called()

    def test_pypi_json_respects_and_limits_retry_after(self) -> None:
        url = "https://pypi.org/pypi/demo/1.0.0/json"
        cases = (
            ({"Retry-After": "5"}, [5.0, 5.0, 5.0]),
            ({"Retry-After": "120"}, [30.0, 30.0, 30.0]),
            ({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, [1.0, 2.0, 4.0]),
        )
        for headers, pauses in cases:
            with self.subTest(headers=headers):
                error = urllib.error.HTTPError(
                    url, 429, "Too Many Requests", headers, None
                )
                with (
                    mock.patch(
                        "scripts.generate_python_locks.urllib.request.urlopen",
                        side_effect=error,
                    ) as fetch,
                    mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
                ):
                    with self.assertRaisesRegex(LockError, "cannot read PyPI"):
                        pypi_json(url, "demo==1.0.0")
                self.assertEqual(fetch.call_count, PYPI_ATTEMPTS)
                self.assertEqual(
                    [call.args[0] for call in sleep.call_args_list], pauses
                )

    def test_pypi_json_retries_an_incomplete_response_body(self) -> None:
        class IncompleteBody:
            def __enter__(self) -> IncompleteBody:
                return self

            def __exit__(self, *exc_info: object) -> bool:
                return False

            def read(self, *args: object, **kwargs: object) -> bytes:
                raise http.client.IncompleteRead(b"partial")

        url = "https://pypi.org/pypi/demo/1.0.0/json"
        with (
            mock.patch(
                "scripts.generate_python_locks.urllib.request.urlopen",
                side_effect=[IncompleteBody(), io.BytesIO(b'{"urls": []}')],
            ) as fetch,
            mock.patch("scripts.generate_python_locks.time.sleep") as sleep,
        ):
            self.assertEqual(pypi_json(url, "demo==1.0.0"), {"urls": []})
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.0])

    def test_release_and_latest_metadata_validation(self) -> None:
        requirement = Requirement("demo", "1.0.0")
        with mock.patch(
            "scripts.generate_python_locks.pypi_json", return_value={"urls": "bad"}
        ):
            with self.assertRaisesRegex(LockError, "no release files"):
                release_hashes(requirement)
        with mock.patch(
            "scripts.generate_python_locks.pypi_json",
            return_value={
                "urls": [
                    None,
                    {"digests": "bad"},
                    {"digests": {"sha256": "a" * 64}},
                ]
            },
        ):
            self.assertEqual(release_hashes(requirement), ["a" * 64])
        with mock.patch(
            "scripts.generate_python_locks.pypi_json",
            return_value={"urls": [{"digests": {"sha256": "not-hex"}}]},
        ):
            with self.assertRaisesRegex(LockError, "no valid SHA-256 files"):
                release_hashes(requirement)
        with mock.patch("scripts.generate_python_locks.pypi_json", return_value={}):
            with self.assertRaisesRegex(LockError, "no info object"):
                latest_release(requirement)
        with mock.patch(
            "scripts.generate_python_locks.pypi_json", return_value={"info": {}}
        ):
            with self.assertRaisesRegex(LockError, "no latest version"):
                latest_release(requirement)
        with mock.patch(
            "scripts.generate_python_locks.pypi_json",
            return_value={"info": {"version": " 2.0.0 "}},
        ):
            self.assertEqual(latest_release(requirement), "2.0.0")

    def test_verify_hashes_rejects_empty_or_malformed_pypi_digests(self) -> None:
        with self.assertRaisesRegex(LockError, "no valid SHA-256 files"):
            verify_hashes(lambda requirement: [])
        with self.assertRaisesRegex(LockError, "no valid SHA-256 files"):
            verify_hashes(lambda requirement: ["not-a-digest"])

    def test_main_dispatches_modes_and_reports_lock_errors(self) -> None:
        with mock.patch("scripts.generate_python_locks.verify") as verify_lock:
            self.assertEqual(main(["--verify"]), 0)
            verify_lock.assert_called_once_with()
        with (
            mock.patch("scripts.generate_python_locks.verify") as verify_lock,
            mock.patch("scripts.generate_python_locks.verify_hashes") as verify_hash,
        ):
            self.assertEqual(main(["--verify-hashes"]), 0)
            verify_lock.assert_called_once_with()
            verify_hash.assert_called_once_with()
        with mock.patch("scripts.generate_python_locks.generate") as generate_lock:
            self.assertEqual(main([]), 0)
            generate_lock.assert_called_once_with()
        stderr = io.StringIO()
        with (
            mock.patch(
                "scripts.generate_python_locks.generate",
                side_effect=LockError("broken lock"),
            ),
            redirect_stderr(stderr),
        ):
            self.assertEqual(main([]), 1)
        self.assertIn("Python lock error: broken lock", stderr.getvalue())

    def test_main_check_latest_honours_fail_on_outdated(self) -> None:
        outdated = {
            "status": "outdated",
            "outdated": [{"package": "pytest", "group": "ci-test"}],
            "packages_checked": 1,
            "groups_checked": 1,
        }
        up_to_date = {**outdated, "status": "up-to-date", "outdated": []}
        stdout = io.StringIO()
        with (
            mock.patch(
                "scripts.generate_python_locks.latest_report", return_value=outdated
            ),
            redirect_stdout(stdout),
        ):
            self.assertEqual(main(["--check-latest"]), 0)
        self.assertIn('"status": "outdated"', stdout.getvalue())
        with mock.patch(
            "scripts.generate_python_locks.latest_report", return_value=outdated
        ):
            self.assertEqual(main(["--check-latest", "--fail-on-outdated"]), 1)
        with mock.patch(
            "scripts.generate_python_locks.latest_report", return_value=up_to_date
        ):
            self.assertEqual(main(["--check-latest", "--fail-on-outdated"]), 0)
        with self.assertRaises(SystemExit):
            main(["--fail-on-outdated"])


if __name__ == "__main__":
    unittest.main()
