from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from scripts.generate_python_locks import LOCK_ROOT, parse_lock
from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
CPP_HEADER = REPO_ROOT / "cpp" / "include" / "adxl355" / "adxl355.hpp"
ARDUINO_ADAPTER = (
    REPO_ROOT / "embedded" / "arduino" / "include" / "adxl355" / "arduino_spi.hpp"
)
PLATFORMIO_INI = REPO_ROOT / "embedded" / "platformio" / "uno" / "platformio.ini"
LIBRARY_JSON = REPO_ROOT / "library.json"
RETRY_SCRIPT = REPO_ROOT / "scripts" / "retry.sh"
RETRY_PREFIX = 'scripts/retry.sh --attempts 4 --pauses "5 15 30" --'


class CppEmbeddedTests(unittest.TestCase):
    def load_jobs(self) -> dict[str, Any]:
        workflow = cast(dict[str, Any], yaml.safe_load(CI_WORKFLOW.read_text()))
        return cast(dict[str, Any], workflow["jobs"])

    def test_cpp_header_exposes_odr_and_exception_free_surface(self) -> None:
        text = CPP_HEADER.read_text()
        for phrase in (
            "enum class Odr",
            "class NoexceptDevice",
            "struct Result",
            "Status setOdr(Odr odr) noexcept",
            "void setOdr(Odr odr)",
            "ADXL355_CPP_NO_EXCEPTIONS",
        ):
            self.assertIn(phrase, text)
        no_exception_prefix = text.split("#ifndef ADXL355_CPP_NO_EXCEPTIONS", 1)[0]
        self.assertNotIn("<memory>", no_exception_prefix)
        self.assertNotIn("<stdexcept>", no_exception_prefix)

    def test_noexcept_target_is_exported_and_compiled_without_exceptions(self) -> None:
        cmake = (REPO_ROOT / "cpp" / "CMakeLists.txt").read_text()
        tests = (REPO_ROOT / "cpp" / "tests" / "CMakeLists.txt").read_text()
        smoke = (REPO_ROOT / "cmake" / "smoke" / "cpp" / "CMakeLists.txt").read_text()
        self.assertIn("adxl355::cpp_noexcept", cmake)
        self.assertIn("ADXL355_CPP_NO_EXCEPTIONS=1", cmake)
        self.assertIn("adxl355_cpp_noexcept", cmake)
        self.assertIn("-fno-exceptions", tests)
        self.assertIn("-fno-rtti", tests)
        self.assertIn("adxl355::cpp_noexcept", smoke)
        self.assertIn("-fno-exceptions", smoke)

    def test_arduino_adapter_is_thin_and_mode_zero(self) -> None:
        text = ARDUINO_ADAPTER.read_text()
        self.assertIn("class SpiBus final : public BusInterface", text)
        self.assertIn("SPI_MODE0", text)
        self.assertIn("(reg << 1U) | 0x01U", text)
        self.assertIn("reg << 1U", text)
        self.assertNotIn("ADXL355_REG_", text)
        bridge = (
            REPO_ROOT / "embedded" / "arduino" / "src" / "adxl355_core.c"
        ).read_text()
        self.assertIn('#include "../../../c/src/adxl355.c"', bridge)
        self.assertNotIn("adxl355_probe", bridge)

    def test_platformio_manifest_and_uno_fixture_are_pinned(self) -> None:
        manifest = json.loads(LIBRARY_JSON.read_text())
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertEqual(manifest["frameworks"], ["arduino"])
        self.assertEqual(manifest["platforms"], ["atmelavr"])
        self.assertEqual(manifest["build"]["srcDir"], "embedded/arduino/src")
        self.assertIn(
            "embedded/arduino/src/adxl355_core.c", manifest["export"]["include"]
        )
        fixture = PLATFORMIO_INI.read_text()
        self.assertIn("platform = atmelavr@5.3.0", fixture)
        self.assertIn("board = uno", fixture)
        self.assertIn("framework = arduino", fixture)
        self.assertIn("symlink://../../..", fixture)
        self.assertIn("ADXL355_CPP_NO_EXCEPTIONS=1", fixture)

    def test_embedded_job_is_hosted_hash_locked_and_required(self) -> None:
        jobs = self.load_jobs()
        embedded = jobs["embedded"]
        self.assertEqual(embedded["name"], "Embedded (Arduino Uno)")
        ci_policy.assert_hosted_runner(
            self,
            embedded["runs-on"],
            system="ubuntu",
            arch="x64",
            minimum=ci_policy.UBUNTU_IMAGE_MINIMUM,
            location="ci.yml embedded",
        )
        self.assertEqual(embedded["timeout-minutes"], 12)
        rendered = str(embedded)
        self.assertNotIn("self-hosted", rendered)
        self.assertNotIn("secrets.", rendered)
        commands = "\n".join(str(step.get("run", "")) for step in embedded["steps"])
        self.assertIn("requirements/python/platformio.txt", commands)
        self.assertIn("--require-hashes", commands)
        self.assertIn("pio pkg pack", commands)
        self.assertIn("pio run -d embedded/platformio/uno", commands)
        self.assertIn("embedded", jobs["consistency"]["needs"])
        lock = parse_lock(LOCK_ROOT / "platformio.txt")
        # Reviewed hash-locked PlatformIO tool pin: a reviewed lock
        # refresh may raise it, never drop it.
        ci_policy.assert_version_at_least(
            self,
            lock["platformio"][0],
            (6, 1, 19),
            location="requirements/python/platformio.txt",
        )
        self.assertEqual(len(lock), 16)
        for excluded in ("starlette", "uvicorn", "wsproto", "anyio", "h11"):
            self.assertNotIn(excluded, lock)
        self.assertIn("Verify command-scoped PlatformIO dependency boundary", rendered)
        self.assertIn("u.find_spec(p) is None", commands)
        self.assertIn("pio --version", commands)

    def test_embedded_pack_and_install_retry_but_compile_runs_once(self) -> None:
        # A short network failure in the two steps that download must be
        # retried through the shared helper; the compile and the archive
        # content checks must run exactly once, unweakened.
        embedded = self.load_jobs()["embedded"]
        steps = {
            str(step.get("name", "")): step
            for step in embedded["steps"]
            if isinstance(step, dict)
        }
        pack = str(steps["Verify Arduino library package contents"]["run"])
        install = str(steps["Install PlatformIO packages for Uno fixture"]["run"])
        compile_once = str(steps["Compile exception-free Arduino Uno fixture"]["run"])

        self.assertEqual(pack.count("scripts/retry.sh"), 1)
        self.assertIn(
            f"{RETRY_PREFIX} pio pkg pack . "
            "--output artifacts/platformio/adxl355-arduino.tar.gz",
            pack,
        )
        self.assertEqual(
            install.strip(),
            f"{RETRY_PREFIX} pio pkg install -d embedded/platformio/uno",
        )
        self.assertNotIn("scripts/retry.sh", compile_once)
        self.assertEqual(compile_once.strip(), "pio run -d embedded/platformio/uno")

        # The archive checks stay exactly as they were and run once, on
        # the single archive the retried pack produced.
        self.assertEqual(pack.count("tar -tzf"), 1)
        self.assertIn(
            "tar -tzf artifacts/platformio/adxl355-arduino.tar.gz "
            "> artifacts/platformio/contents.txt",
            pack,
        )
        for entry in (
            "c/src/adxl355.c",
            "cpp/include/adxl355/adxl355.hpp",
            "embedded/arduino/include/adxl355/arduino_spi.hpp",
        ):
            self.assertEqual(pack.count(f"grep -Fx '{entry}'"), 1, entry)
        self.assertIn(
            "if grep -E '(^|/)(node_modules|target|build|dist|artifacts)/' "
            "artifacts/platformio/contents.txt; then",
            pack,
        )

        for name in (
            "Verify Arduino library package contents",
            "Install PlatformIO packages for Uno fixture",
            "Compile exception-free Arduino Uno fixture",
        ):
            self.assertEqual(
                steps[name].get("env"),
                {"PLATFORMIO_CORE_DIR": "${{ runner.temp }}/platformio"},
                name,
            )
        for step in embedded["steps"]:
            self.assertNotIn("continue-on-error", step)


class RetryScriptTests(unittest.TestCase):
    """Behaviour of scripts/retry.sh itself, without real pauses."""

    @staticmethod
    def run_retry(
        command: list[str], *, attempts: int, pauses: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                str(RETRY_SCRIPT),
                "--attempts",
                str(attempts),
                "--pauses",
                pauses,
                "--",
                *command,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_command_that_fails_twice_then_succeeds_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            counter = Path(temp) / "attempts.txt"
            probe = (
                'n=0; if [ -f "$1" ]; then n=$(cat "$1"); fi; '
                'n=$((n + 1)); printf "%s" "$n" > "$1"; '
                '[ "$n" -ge 3 ]'
            )
            result = self.run_retry(
                ["sh", "-c", probe, "probe", str(counter)],
                attempts=4,
                pauses="0 0 0",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(counter.read_text(), "3")
            self.assertIn("attempt 1 of 4 failed", result.stderr)
            self.assertIn("attempt 2 of 4 failed", result.stderr)

    def test_command_that_never_succeeds_keeps_its_exit_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            counter = Path(temp) / "attempts.txt"
            result = self.run_retry(
                ["sh", "-c", 'printf x >> "$1"; exit 42', "probe", str(counter)],
                attempts=3,
                pauses="0 0",
            )
            self.assertEqual(result.returncode, 42)
            # Exactly the configured number of attempts, no more, no less.
            self.assertEqual(counter.read_text(), "xxx")
            for attempt in (1, 2, 3):
                self.assertIn(f"attempt {attempt} of 3 failed", result.stderr)

    def test_arguments_with_spaces_arrive_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "argv.txt"
            result = self.run_retry(
                [
                    sys.executable,
                    "-c",
                    "import pathlib, sys; "
                    "pathlib.Path(sys.argv[1]).write_text('\\n'.join(sys.argv[2:]))",
                    str(output),
                    "two words",
                    "three four",
                ],
                attempts=1,
                pauses="",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                output.read_text().splitlines(), ["two words", "three four"]
            )


if __name__ == "__main__":
    unittest.main()
