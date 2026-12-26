from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from scripts.generate_python_locks import parse_input, parse_lock
from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
PYTHON_PYPROJECT = REPO_ROOT / "python/pyproject.toml"
PYTHON_LOCK_ROOT = REPO_ROOT / "requirements/python"
NODE_RISK_ACCEPTANCE = REPO_ROOT / "docs/security/node-dev-dependency-risk.md"


class CiQualityGateTests(unittest.TestCase):
    def load_jobs(self) -> dict[str, Any]:
        workflow = cast(dict[str, Any], yaml.safe_load(CI_WORKFLOW.read_text()))
        return cast(dict[str, Any], workflow["jobs"])

    @staticmethod
    def commands(job: dict[str, Any]) -> str:
        return "\n".join(
            str(step.get("run", "")) for step in job["steps"] if isinstance(step, dict)
        )

    @staticmethod
    def environment(job: dict[str, Any]) -> str:
        values: list[str] = []
        for step in job["steps"]:
            if not isinstance(step, dict):
                continue
            env = step.get("env", {})
            if isinstance(env, dict):
                values.extend(f"{key}={value}" for key, value in env.items())
        return "\n".join(values)

    def test_c_and_cpp_enforce_warnings_sanitizers_and_install_smoke(self) -> None:
        jobs = self.load_jobs()
        c_commands = self.commands(jobs["c"])
        cpp_commands = self.commands(jobs["cpp"])

        for job_name, commands in (("c", c_commands), ("cpp", cpp_commands)):
            self.assertIn("ADXL355_WARNINGS_AS_ERRORS=ON", commands)
            self.assertIn("ADXL355_ENABLE_SANITIZERS=ON", commands)
            environment = self.environment(jobs[job_name])
            self.assertIn("ASAN_OPTIONS=", environment)
            self.assertIn("UBSAN_OPTIONS=", environment)
        self.assertIn("scripts/smoke_cmake_packages.sh", cpp_commands)

    def test_gcc_jobs_have_bounded_runtime_and_preinstalled_toolchains(self) -> None:
        # Hosted Ubuntu already has GCC and CMake; do not let an unattended
        # build/apt hang consume the default six-hour Actions job limit.
        jobs = self.load_jobs()
        for job_name in ("c", "cpp"):
            with self.subTest(job=job_name):
                job = jobs[job_name]
                self.assertEqual(job["timeout-minutes"], 12)
                commands = self.commands(job)
                for tool in ("gcc", "g++", "cmake"):
                    self.assertIn(f"command -v {tool}", commands)
                    self.assertIn(f"{tool} --version", commands)
                self.assertNotIn("apt-get", commands)

    def test_clang_jobs_use_preinstalled_ubuntu_tools(self) -> None:
        # GitHub-hosted Ubuntu images include Clang and CMake; apt-get
        # introduces network delays and can stall required CI jobs.
        jobs = self.load_jobs()
        for job_name in ("native-clang", "fuzz"):
            with self.subTest(job=job_name):
                job = jobs[job_name]
                ci_policy.assert_hosted_runner(
                    self,
                    job["runs-on"],
                    system="ubuntu",
                    arch="x64",
                    minimum=ci_policy.UBUNTU_IMAGE_MINIMUM,
                    location=f"ci.yml {job_name}",
                )
                commands = self.commands(job)
                for tool in ("clang", "clang++", "cmake"):
                    self.assertIn(f"command -v {tool}", commands)
                self.assertIn("clang --version", commands)
                self.assertIn("cmake --version", commands)
                self.assertNotIn("apt-get", commands)

    def test_python_runs_lint_type_package_wheel_and_examples(self) -> None:
        python_job = self.load_jobs()["python"]
        commands = self.commands(python_job)
        self.assertEqual(
            python_job["strategy"]["matrix"]["python-version"],
            ["3.11", "3.12", "3.13", "3.14", "3.15"],
        )
        self.assertIn("requirements/python/ci-test.txt", commands)
        self.assertIn("requirements/python/ci-quality.txt", commands)
        quality_lock = (PYTHON_LOCK_ROOT / "ci-quality.txt").read_text()
        # Hash-locked CI tooling: reviewed exact pins that a manual update
        # may raise but never drop. setuptools carries the security floor
        # from GHSA-h35f-9h28-mq5c / CVE-2026-59890 (docs/security).
        ci_policy.assert_python_pin_at_least(
            self,
            quality_lock,
            "setuptools",
            (83, 0, 0),
            location="requirements/python/ci-quality.txt",
        )
        ci_policy.assert_python_pin_at_least(
            self,
            quality_lock,
            "ruff",
            (0, 15, 22),
            location="requirements/python/ci-quality.txt",
        )
        ci_policy.assert_python_pin_at_least(
            self,
            quality_lock,
            "mypy",
            (1, 20, 2),
            location="requirements/python/ci-quality.txt",
        )
        quality_inputs = {
            requirement.normalized_name: requirement.version
            for requirement in parse_input(PYTHON_LOCK_ROOT / "ci-quality.in")
        }
        locked = parse_lock(PYTHON_LOCK_ROOT / "ci-quality.txt")
        for tool in ("setuptools", "ruff", "mypy"):
            self.assertIn(tool, quality_inputs)
            self.assertEqual(locked[tool][0], quality_inputs[tool])
        self.assertIn("ruff check", commands)
        self.assertIn("mypy src examples", commands)
        self.assertIn("python -m build --no-isolation", commands)
        self.assertIn("dist/*.whl", commands)
        self.assertIn("scripts.versioning import load_version", commands)
        self.assertIn("EXPECTED_VERSION", commands)
        self.assertNotIn("__version__ == '0.1.0'", commands)
        self.assertIn("examples/basic_read.py", commands)
        self.assertIn("examples/calibrate.py", commands)

    def test_python_matrix_versions_all_carry_package_classifiers(self) -> None:
        # Every version the CI matrix tests must be advertised by the
        # published package metadata, and no classifier may promise an
        # interpreter the matrix never runs.
        matrix = self.load_jobs()["python"]["strategy"]["matrix"]["python-version"]
        classifiers = {
            line.strip().rstrip(",").strip('"')
            for line in PYTHON_PYPROJECT.read_text(encoding="utf-8").splitlines()
            if line.strip().startswith('"Programming Language :: Python :: 3.')
        }
        self.assertEqual(
            {f"Programming Language :: Python :: {version}" for version in matrix},
            classifiers,
        )

    def test_rust_runs_format_hal_lint_docs_and_package_verification(self) -> None:
        commands = self.commands(self.load_jobs()["rust"])
        self.assertIn("cargo fmt --all -- --check", commands)
        self.assertIn(
            "cargo clippy --no-default-features --features hal -- -D warnings", commands
        )
        self.assertIn("cargo test --doc --all-features", commands)
        self.assertIn("cargo package", commands)

    def test_node_optional_dependency_risk_is_scoped_and_expires(self) -> None:
        text = NODE_RISK_ACCEPTANCE.read_text()
        self.assertIn("@emnapi/runtime@1.11.1", text)
        self.assertIn("2026-10-23", text)
        self.assertIn("not part of the published", text)
        self.assertIn("not a blanket ignore", text)

    def test_node_uses_supported_matrix_and_enforces_pack_and_audit(self) -> None:
        node = self.load_jobs()["node"]
        versions = node["strategy"]["matrix"]["node-version"]
        self.assertEqual(versions, ["22", "24", "26"])
        commands = self.commands(node)
        self.assertIn("npm ci --ignore-scripts", commands)
        self.assertIn("npm rebuild spi-device i2c-bus --foreground-scripts", commands)
        self.assertIn("npm run native:check", commands)
        self.assertIn("npm run typecheck", commands)
        self.assertIn("npm run pack:check", commands)
        self.assertIn("npm run pack:core-only", commands)
        self.assertIn("npm run audit:ci", commands)

    def test_all_ci_actions_are_pinned_to_full_commit_shas(self) -> None:
        # Every external action in ci.yml must be a full commit SHA, and
        # job-level reusable workflow references are checked the same way.
        ci_policy.assert_actions_pinned(self, [CI_WORKFLOW])

    def test_go_runs_format_vet_race_and_coverage_without_threshold(self) -> None:
        commands = self.commands(self.load_jobs()["go"])
        self.assertIn("gofmt -l", commands)
        self.assertIn("go mod verify", commands)
        self.assertIn("go build ./...", commands)
        self.assertIn("GOOS=linux GOARCH=arm64 go build ./...", commands)
        self.assertIn("GOOS=linux GOARCH=arm go build ./...", commands)
        self.assertIn("GOOS=windows GOARCH=amd64 go build ./...", commands)
        self.assertIn("GOOS=darwin GOARCH=arm64 go build ./...", commands)
        self.assertIn("go vet ./...", commands)
        self.assertIn("go test -race ./...", commands)
        self.assertIn("-coverprofile=coverage.out", commands)
        self.assertIn("go tool cover -func=coverage.out", commands)
        self.assertNotIn("cover-threshold", commands)

    def test_go_job_pins_one_renovate_managed_version(self) -> None:
        # The Go job keeps a single literal go-version that Renovate
        # raises together with every other workflow; it carries no
        # strategy matrix, because a matrix entry Renovate cannot raise
        # would have to be edited by hand on the next Go release. The
        # oldest supported toolchain is tested by go-oldest instead.
        go_job = self.load_jobs()["go"]
        self.assertNotIn("strategy", go_job)
        setup_go = next(
            step
            for step in go_job["steps"]
            if "actions/setup-go@" in str(step.get("uses", ""))
        )
        version = str(setup_go["with"]["go-version"])
        self.assertNotIn("${{", version)

    def test_go_oldest_job_tests_the_go_directive(self) -> None:
        jobs = self.load_jobs()
        job = jobs["go-oldest"]
        self.assertEqual(job["name"], "Go (oldest supported)")
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertIn("timeout-minutes", job)
        setup_go = next(
            step
            for step in job["steps"]
            if "actions/setup-go@" in str(step.get("uses", ""))
        )
        self.assertNotIn("go-version", setup_go["with"])
        self.assertEqual(setup_go["with"]["go-version-file"], "go/go.mod")
        commands = self.commands(job)
        for command in (
            "go env GOVERSION",
            "go mod verify",
            "go build ./...",
            "go vet ./...",
            "go test ./...",
        ):
            self.assertIn(command, commands)
        # Formatting, cross-compiling, the race detector and coverage
        # stay in the Go job; go-oldest only proves the floor builds.
        for exclusive in ("gofmt", "GOOS=", "-race", "coverprofile"):
            self.assertNotIn(exclusive, commands)
        self.assertIn("go-oldest", jobs["consistency"]["needs"])
        self.assertIn("go-oldest", jobs["tests"]["needs"])
        ci_policy.assert_oldest_go_job(self)

    def test_native_platform_matrix_is_required_by_consistency(self) -> None:
        jobs = self.load_jobs()
        expected = {
            "native-clang": ("Native (Clang/Linux)", "ubuntu", "x64"),
            "native-macos": ("Native (macOS/arm64)", "macos", "arm64"),
            "native-windows": ("Native (Windows/MSVC)", "windows", "x64"),
            "native-arm": ("Native (Linux/arm64)", "ubuntu", "arm64"),
        }
        minimums = {
            "ubuntu": ci_policy.UBUNTU_IMAGE_MINIMUM,
            "macos": ci_policy.MACOS_IMAGE_MINIMUM,
            "windows": ci_policy.WINDOWS_IMAGE_MINIMUM,
        }
        for job_id, (name, system, arch) in expected.items():
            job = jobs[job_id]
            self.assertEqual(job["name"], name)
            ci_policy.assert_hosted_runner(
                self,
                job["runs-on"],
                system=system,
                arch=arch,
                minimum=minimums[system],
                location=f"ci.yml {job_id}",
            )
            commands = self.commands(job)
            self.assertIn("ADXL355_WARNINGS_AS_ERRORS=ON", commands)
            self.assertIn("ctest --test-dir", commands)
            self.assertIn("smoke_cmake_packages", commands)

        windows_commands = self.commands(jobs["native-windows"])
        self.assertIn('$ErrorActionPreference = "Stop"', windows_commands)
        self.assertIn(
            "$PSNativeCommandUseErrorActionPreference = $true", windows_commands
        )

        for job_id in expected:
            checkout = next(
                step
                for step in jobs[job_id]["steps"]
                if str(step.get("uses", "")).startswith("actions/checkout@")
            )
            self.assertFalse(checkout["with"]["persist-credentials"])

        consistency_needs = set(jobs["consistency"]["needs"])
        self.assertTrue(set(expected).issubset(consistency_needs))

    def test_aggregate_tests_gate_enforces_every_ci_job(self) -> None:
        jobs = self.load_jobs()
        gate = jobs["tests"]
        expected = {
            "c",
            "cpp",
            "native-clang",
            "native-macos",
            "native-windows",
            "native-arm",
            "python",
            "rust",
            "node",
            "go",
            "go-oldest",
            "embedded",
            "fuzz",
            "consistency",
        }
        self.assertEqual(gate["name"], "Tests")
        self.assertEqual(set(gate["needs"]), expected)
        self.assertEqual(gate["if"], "always()")
        workflow = cast(
            dict[str, Any], yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
        )
        self.assertEqual(workflow["permissions"], {})
        for job_id in expected - {"tests"}:
            self.assertEqual(jobs[job_id]["permissions"], {"contents": "read"})
        self.assertEqual(gate["permissions"], {})
        ci_policy.assert_hosted_runner(
            self,
            gate["runs-on"],
            system="ubuntu",
            arch="x64",
            minimum=ci_policy.UBUNTU_IMAGE_MINIMUM,
            location="ci.yml tests gate",
        )
        self.assertNotIn("uses", str(gate["steps"]))
        env = gate["steps"][0]["env"]
        self.assertEqual(
            set(env), {name.upper().replace("-", "_") for name in expected}
        )
        command = str(gate["steps"][0]["run"])
        self.assertIn('test "$result" = success', command)

    def test_windows_smoke_script_is_bounded_and_uses_installed_consumers(self) -> None:
        script = (REPO_ROOT / "scripts" / "smoke_cmake_packages.ps1").read_text()
        self.assertIn('$ErrorActionPreference = "Stop"', script)
        self.assertIn("$PSNativeCommandUseErrorActionPreference = $true", script)
        self.assertIn("cmake --install", script)
        self.assertIn("adxl355_c_consumer.exe", script)
        self.assertIn("adxl355_cpp_consumer.exe", script)
        self.assertIn("CMAKE_PREFIX_PATH", script)


if __name__ == "__main__":
    unittest.main()
