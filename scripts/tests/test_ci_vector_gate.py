from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from scripts.generate_python_locks import parse_input, parse_lock
from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
CONSISTENCY_LOCK = REPO_ROOT / "requirements/python/consistency.txt"


class VectorGateWorkflowTests(unittest.TestCase):
    def load_ci(self) -> dict[str, Any]:
        return cast(dict[str, Any], yaml.safe_load(CI_WORKFLOW.read_text()))

    def test_required_consistency_job_runs_strict_vector_verifier(self) -> None:
        ci = self.load_ci()
        job = ci["jobs"]["consistency"]
        self.assertEqual(
            set(job["needs"]),
            {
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
            },
        )
        commands = "\n".join(
            step.get("run", "") for step in job["steps"] if isinstance(step, dict)
        )
        self.assertIn("python scripts/verify_vectors.py --ci", commands)
        self.assertIn(
            "spec/generate_fifo_vectors_header.py",
            (REPO_ROOT / "scripts/verify_vectors.py").read_text(),
        )

    def test_vector_gate_installs_all_required_toolchains(self) -> None:
        job = self.load_ci()["jobs"]["consistency"]
        uses = [step.get("uses", "") for step in job["steps"] if isinstance(step, dict)]
        for action in (
            "actions/setup-python",
            "actions/setup-node",
            "actions/setup-go",
            "dtolnay/rust-toolchain",
        ):
            self.assertTrue(any(value.startswith(action) for value in uses), action)
        commands = "\n".join(
            step.get("run", "") for step in job["steps"] if isinstance(step, dict)
        )
        self.assertIn("cmake", commands)
        self.assertIn("g++", commands)

    def test_vector_gate_pins_new_dependencies(self) -> None:
        job = self.load_ci()["jobs"]["consistency"]
        uses = [step.get("uses", "") for step in job["steps"] if isinstance(step, dict)]
        rust_actions = [
            value for value in uses if value.startswith("dtolnay/rust-toolchain@")
        ]
        self.assertGreaterEqual(len(rust_actions), 1)
        for rust_action in rust_actions:
            self.assertRegex(rust_action, r"@[0-9a-f]{40}$")

        commands = "\n".join(
            step.get("run", "") for step in job["steps"] if isinstance(step, dict)
        )
        self.assertIn("--no-build-isolation --no-deps -e ./python", commands)
        self.assertIn("requirements/python/consistency.txt", commands)
        self.assertIn("--require-hashes", commands)
        lock_text = CONSISTENCY_LOCK.read_text().lower()
        # Hash-locked CI tooling with reviewed minimums: a reviewed lock
        # refresh may raise the pins, never drop them.
        ci_policy.assert_python_pin_at_least(
            self, lock_text, "pytest", (9, 1, 1), location="consistency.txt"
        )
        ci_policy.assert_python_pin_at_least(
            self, lock_text, "pyyaml", (6, 0, 3), location="consistency.txt"
        )
        sources = {
            requirement.normalized_name: requirement.version
            for requirement in parse_input(CONSISTENCY_LOCK.with_suffix(".in"))
        }
        lock = parse_lock(CONSISTENCY_LOCK)
        for dependency in ("pytest", "pyyaml"):
            self.assertIn(dependency, sources)
            self.assertEqual(lock[dependency][0], sources[dependency])
        self.assertNotIn("./python[dev]", commands)


if __name__ == "__main__":
    unittest.main()
