from __future__ import annotations

import json
import re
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
        self.assertEqual(manifest["version"], "0.3.1")
        self.assertEqual(manifest["frameworks"], ["arduino"])
        self.assertEqual(manifest["platforms"], ["atmelavr", "espressif32"])
        self.assertEqual(manifest["build"]["srcDir"], "embedded/arduino/src")
        self.assertIn(
            "embedded/arduino/src/adxl355_core.c", manifest["export"]["include"]
        )
        fixture = PLATFORMIO_INI.read_text()
        pattern = r"^platform\s*=\s*(atmelavr)@(\d+\.\d+\.\d+)\s*$"
        matches = list(re.finditer(pattern, fixture, re.MULTILINE))
        self.assertEqual(
            len(matches),
            1,
            "platform must be atmelavr pinned to one exact x.y.z version",
        )
        match = matches[0]
        self.assertEqual(match.group(1), "atmelavr")
        version = tuple(int(part) for part in match.group(2).split("."))
        self.assertGreaterEqual(version, (5, 3, 0))
        self.assertIn("board = uno", fixture)
        self.assertIn("framework = arduino", fixture)
        self.assertIn("symlink://../../..", fixture)
        self.assertIn("ADXL355_CPP_NO_EXCEPTIONS=1", fixture)

    def test_arduino_layout_forwards_to_the_authoritative_sources(self) -> None:
        # Arduino compiles src/ only; every file there must be a forwarder.
        sources = [path for path in (REPO_ROOT / "src").rglob("*") if path.is_file()]
        self.assertTrue(sources)
        for path in sources:
            code = [
                line
                for line in path.read_text().splitlines()
                if line and not line.startswith("/*")
            ]
            self.assertEqual(len(code), 1, path)
            match = re.fullmatch(r'#include "([^"]+)"', code[0])
            self.assertIsNotNone(match, path)
            self.assertTrue((path.parent / match.group(1)).is_file(), path)
        properties = (REPO_ROOT / "library.properties").read_text()
        self.assertIn("\narchitectures=avr,esp32\n", properties)
        self.assertIn("\nincludes=ADXL355_Driver.h\n", properties)
        sketch = REPO_ROOT / "examples" / "BasicRead" / "BasicRead.ino"
        self.assertIn("#include <ADXL355_Driver.h>", sketch.read_text())

    def test_esp_idf_component_builds_the_authoritative_c_core(self) -> None:
        cmake = (REPO_ROOT / "CMakeLists.txt").read_text()
        self.assertIn('"c/src/adxl355.c"', cmake)
        self.assertIn('"embedded/esp-idf/src/adxl355_esp_idf.c"', cmake)
        adapter = (
            REPO_ROOT / "embedded" / "esp-idf" / "src" / "adxl355_esp_idf.c"
        ).read_text()
        self.assertNotIn("ADXL355_REG_", adapter)

    def test_renovate_custom_manager_matches_platformio_pin(self) -> None:
        renovate = json.loads((REPO_ROOT / "renovate.json").read_text())
        managers = renovate.get("customManagers", [])
        platformio_managers = [
            manager
            for manager in managers
            if isinstance(manager, dict)
            and any(
                "platformio" in pattern and ".ini" in pattern
                for pattern in manager.get("managerFilePatterns", [])
                if isinstance(pattern, str)
            )
        ]
        self.assertEqual(len(platformio_managers), 1)
        manager = platformio_managers[0]
        self.assertEqual(manager.get("customType"), "regex")
        self.assertEqual(manager.get("datasourceTemplate"), "github-tags")
        self.assertEqual(
            manager.get("depNameTemplate"), "platformio/platform-atmelavr"
        )

        content = PLATFORMIO_INI.read_text()
        matches = []
        for pattern in manager.get("matchStrings", []):
            if isinstance(pattern, str):
                # Renovate's RE2 uses (?<name>...); Python's re uses (?P<name>...).
                py_pattern = re.sub(r"\(\?<([A-Za-z_]\w*)>", r"(?P<\1>", pattern)
                matches.extend(re.finditer(py_pattern, content, re.MULTILINE))
        self.assertEqual(len(matches), 1)
        version = matches[0].group("currentValue")
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        parts = tuple(int(part) for part in version.split("."))
        self.assertGreaterEqual(parts, (5, 3, 0))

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
        self.assertIn("python scripts/pio_with_spdx_api.py pkg pack", commands)
        self.assertIn("pio run -d embedded/platformio/uno", commands)
        self.assertIn("embedded", jobs["consistency"]["needs"])
        lock = parse_lock(LOCK_ROOT / "platformio.txt")
        # Reviewed hash-locked PlatformIO tool pin: a reviewed lock
        # refresh may raise it, never drop it.
        self.assertIn("platformio", lock)
        ci_policy.assert_version_at_least(
            self,
            lock["platformio"][0],
            (6, 1, 19),
            location="requirements/python/platformio.txt",
        )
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
        names = [
            str(step.get("name", ""))
            for step in embedded["steps"]
            if isinstance(step, dict)
        ]
        self.assertIn("Test the retry helper", names)
        self.assertLess(
            names.index("Test the retry helper"),
            names.index("Verify Arduino library package contents"),
        )
        self.assertEqual(
            str(steps["Test the retry helper"]["run"]).strip(),
            "bash scripts/tests/test_retry.sh",
        )

        pack = str(steps["Verify Arduino library package contents"]["run"])
        install = str(steps["Install PlatformIO packages for Uno fixture"]["run"])
        compile_once = str(steps["Compile exception-free Arduino Uno fixture"]["run"])

        self.assertEqual(pack.count("scripts/retry.sh"), 1)
        self.assertIn(
            f"{RETRY_PREFIX} python scripts/pio_with_spdx_api.py pkg pack . "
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

        # Only the pack step receives the job token: it is the only step
        # that runs PlatformIO through scripts/pio_with_spdx_api.py.
        pack_env = steps["Verify Arduino library package contents"].get("env", {})
        self.assertEqual(pack_env.get("PLATFORMIO_CORE_DIR"), "${{ runner.temp }}/platformio")
        self.assertEqual(pack_env.get("GITHUB_TOKEN"), "${{ github.token }}")
        for name in (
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



if __name__ == "__main__":
    unittest.main()
