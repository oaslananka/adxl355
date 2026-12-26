from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests import ci_policy


class GoModuleScanTests(unittest.TestCase):
    """The go.mod scan behind the shared Go version rule must see every
    module of a real checkout and still skip generated trees."""

    @staticmethod
    def checkout_with_modules(root: Path) -> Path:
        (root / "go").mkdir(parents=True)
        (root / "go" / "go.mod").write_text(
            "module github.com/oaslananka/adxl355\n\ngo 1.26.0\n",
            encoding="utf-8",
        )
        (root / "tools" / "govulncheck").mkdir(parents=True)
        (root / "tools" / "govulncheck" / "go.mod").write_text(
            "module github.com/oaslananka/adxl355/tools/govulncheck\n\n"
            "go 1.27.0\n",
            encoding="utf-8",
        )
        (root / "build").mkdir()
        (root / "build" / "go.mod").write_text(
            "module example.com/generated\n\ngo 9.9.9\n",
            encoding="utf-8",
        )
        return root

    def test_checkout_below_generated_directory_is_still_scanned(self) -> None:
        # The checkout itself sits below a directory named "build"; the
        # generated-tree exclusion must not skip every module because of
        # the absolute checkout path.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout_with_modules(Path(tmp) / "build" / "checkout")
            with mock.patch.object(ci_policy, "REPO_ROOT", root):
                directives = ci_policy.go_mod_directives()
        self.assertEqual(
            directives,
            [
                ("go/go.mod", (1, 26, 0)),
                ("tools/govulncheck/go.mod", (1, 27, 0)),
            ],
        )

    def test_generated_subtree_is_excluded_from_the_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout_with_modules(Path(tmp) / "checkout")
            with mock.patch.object(ci_policy, "REPO_ROOT", root):
                directives = ci_policy.go_mod_directives()
        self.assertEqual(
            [name for name, _ in directives],
            ["go/go.mod", "tools/govulncheck/go.mod"],
        )

    def test_uniform_go_version_fails_when_no_module_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "checkout"
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text(
                "jobs:\n"
                "  go:\n"
                "    strategy:\n"
                "      matrix:\n"
                '        go: ["1.27.0"]\n'
                "    steps:\n"
                f"      - uses: actions/setup-go@{'a' * 40}\n"
                "        with:\n"
                "          go-version: ${{ matrix.go }}\n",
                encoding="utf-8",
            )
            (workflows / "release.yml").write_text(
                "jobs:\n"
                "  release:\n"
                "    steps:\n"
                f"      - uses: actions/setup-go@{'b' * 40}\n"
                "        with:\n"
                '          go-version: "1.27.0"\n',
                encoding="utf-8",
            )
            probe = unittest.TestCase()
            with (
                mock.patch.object(ci_policy, "REPO_ROOT", root),
                mock.patch.object(ci_policy, "WORKFLOWS", workflows),
            ):
                with self.assertRaisesRegex(
                    AssertionError, "no go.mod with a go directive"
                ):
                    ci_policy.assert_uniform_go_version(probe)


class GoVersionPolicyTests(unittest.TestCase):
    """One shared literal pin plus the Go job's ``matrix.go`` values are
    the only Go versions any workflow may use; the oldest matrix value
    must equal the ``go`` directive of ``go/go.mod``."""

    SETUP_GO = f"      - uses: actions/setup-go@{'a' * 40}\n"

    @staticmethod
    def checkout(root: Path, workflows: dict[str, str]) -> Path:
        (root / "go").mkdir(parents=True)
        (root / "go" / "go.mod").write_text(
            "module github.com/oaslananka/adxl355\n\ngo 1.26.0\n",
            encoding="utf-8",
        )
        directory = root / ".github" / "workflows"
        directory.mkdir(parents=True, exist_ok=True)
        for name, content in workflows.items():
            (directory / name).write_text(content, encoding="utf-8")
        return directory

    @staticmethod
    def pinned(version: str) -> str:
        return (
            "jobs:\n"
            "  other:\n"
            "    steps:\n"
            f"{GoVersionPolicyTests.SETUP_GO}"
            "        with:\n"
            f'          go-version: "{version}"\n'
        )

    @staticmethod
    def matrixed(versions: list[str]) -> str:
        listed = ", ".join(f'"{version}"' for version in versions)
        return (
            "jobs:\n"
            "  go:\n"
            "    strategy:\n"
            "      matrix:\n"
            f"        go: [{listed}]\n"
            "    steps:\n"
            f"{GoVersionPolicyTests.SETUP_GO}"
            "        with:\n"
            "          go-version: ${{ matrix.go }}\n"
        )

    def run_rule(self, workflows: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "checkout"
            directory = self.checkout(root, workflows)
            probe = unittest.TestCase()
            with (
                mock.patch.object(ci_policy, "REPO_ROOT", root),
                mock.patch.object(ci_policy, "WORKFLOWS", directory),
            ):
                return ci_policy.assert_uniform_go_version(probe)

    def assert_rejected(self, workflows: dict[str, str], message: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "checkout"
            directory = self.checkout(root, workflows)
            probe = unittest.TestCase()
            with (
                mock.patch.object(ci_policy, "REPO_ROOT", root),
                mock.patch.object(ci_policy, "WORKFLOWS", directory),
            ):
                with self.assertRaisesRegex(AssertionError, message):
                    ci_policy.assert_uniform_go_version(probe)

    def test_shared_pin_and_go_matrix_are_accepted(self) -> None:
        # The current pin ("1.26") is shared by every other workflow and
        # is itself one of the Go job's matrix values.
        self.assertEqual(
            self.run_rule(
                {
                    "ci.yml": self.matrixed(["1.26", "1.27"]),
                    "release.yml": self.pinned("1.26"),
                }
            ),
            "1.26",
        )

    def test_shared_pin_may_be_the_newest_matrix_value(self) -> None:
        # After Renovate raises every literal pin to "1.27" the rule must
        # still pass without any test edit: the pin stays inside the
        # unchanged matrix and the oldest entry still floors go/go.mod.
        self.assertEqual(
            self.run_rule(
                {
                    "ci.yml": self.matrixed(["1.26", "1.27"]),
                    "release.yml": self.pinned("1.27"),
                }
            ),
            "1.27",
        )

    def test_pin_outside_the_matrix_is_rejected(self) -> None:
        self.assert_rejected(
            {
                "ci.yml": self.matrixed(["1.26", "1.27"]),
                "release.yml": self.pinned("1.28"),
            },
            "not one of the Go matrix versions",
        )

    def test_oldest_matrix_value_must_floor_go_mod_directive(self) -> None:
        self.assert_rejected(
            {
                "ci.yml": self.matrixed(["1.27", "1.28"]),
                "release.yml": self.pinned("1.27"),
            },
            "oldest Go matrix version 1.27 must equal the go 1.26.0 directive",
        )

    def test_third_version_outside_the_matrix_is_rejected(self) -> None:
        self.assert_rejected(
            {
                "ci.yml": self.matrixed(["1.26", "1.27"]),
                "release.yml": self.pinned("1.26"),
                "coverage.yml": self.pinned("1.25"),
            },
            "one shared go-version",
        )

    def test_matrix_expression_without_a_matrix_is_rejected(self) -> None:
        self.assert_rejected(
            {
                "ci.yml": (
                    "jobs:\n"
                    "  go:\n"
                    "    steps:\n"
                    f"{self.SETUP_GO}"
                    "        with:\n"
                    "          go-version: ${{ matrix.go }}\n"
                ),
                "release.yml": self.pinned("1.26"),
            },
            "strategy.matrix",
        )


class HostedRunnerArchitectureTests(unittest.TestCase):
    """``macos-NN`` labels carry no architecture suffix, so the helper
    accepts the declared reviewed architecture and rejects others."""

    def test_macos_image_accepts_the_declared_arm64_architecture(self) -> None:
        ci_policy.assert_hosted_runner(
            unittest.TestCase(),
            "macos-15",
            system="macos",
            arch="arm64",
            minimum=ci_policy.MACOS_IMAGE_MINIMUM,
            location="ci.yml native-macos",
        )

    def test_macos_image_rejects_an_unreviewed_architecture(self) -> None:
        probe = unittest.TestCase()
        with self.assertRaises(AssertionError):
            ci_policy.assert_hosted_runner(
                probe,
                "macos-15",
                system="macos",
                arch="arm",
                minimum=ci_policy.MACOS_IMAGE_MINIMUM,
                location="ci.yml native-macos",
            )


class ActionPinFloorTests(unittest.TestCase):
    """The shared pin floor keeps one non-zero commit per action and
    lets reviewed minor and major updates pass."""

    @staticmethod
    def write_workflow(directory: Path, uses_lines: list[str]) -> Path:
        workflow = directory / "ci.yml"
        workflow.write_text(
            "jobs:\n"
            "  upload:\n"
            "    steps:\n" + "".join(f"      - uses: {line}\n" for line in uses_lines),
            encoding="utf-8",
        )
        return workflow

    def test_reviewed_minor_and_major_updates_pass_the_floor(self) -> None:
        for version in ("7.1.2", "8.0.1"):
            with self.subTest(version=version):
                with tempfile.TemporaryDirectory() as tmp:
                    workflow = self.write_workflow(
                        Path(tmp), [f"actions/checkout@{'3' * 40} # v{version}"]
                    )
                    ci_policy.assert_action_pin_floor(
                        unittest.TestCase(),
                        "actions/checkout",
                        minimum=(7, 0, 1),
                        require_present=True,
                        paths=[workflow],
                    )

    def test_all_zero_commit_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workflow = self.write_workflow(
                Path(tmp), [f"actions/checkout@{'0' * 40} # v7.0.1"]
            )
            probe = unittest.TestCase()
            with self.assertRaises(AssertionError):
                ci_policy.assert_action_pin_floor(
                    probe,
                    "actions/checkout",
                    minimum=(7, 0, 1),
                    require_present=True,
                    paths=[workflow],
                )

    def test_mixed_commits_for_one_action_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workflow = self.write_workflow(
                Path(tmp),
                [
                    f"actions/checkout@{'1' * 40} # v7.0.1",
                    f"actions/checkout@{'2' * 40} # v7.0.1",
                ],
            )
            probe = unittest.TestCase()
            with self.assertRaises(AssertionError):
                ci_policy.assert_action_pin_floor(
                    probe,
                    "actions/checkout",
                    minimum=(7, 0, 1),
                    require_present=True,
                    paths=[workflow],
                )


if __name__ == "__main__":
    unittest.main()
