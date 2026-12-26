from __future__ import annotations

import json
import tomllib
import unittest
from pathlib import Path

from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]


class PackageMetadataTests(unittest.TestCase):
    def test_python_distribution_metadata_is_complete(self) -> None:
        with (REPO_ROOT / "python/pyproject.toml").open("rb") as handle:
            project = tomllib.load(handle)["project"]

        self.assertEqual(project["name"], "adxl355")
        self.assertEqual(project["version"], "0.1.0")
        self.assertEqual(project["readme"], "README.md")
        self.assertEqual(project["license"], "GPL-3.0-only")
        self.assertEqual(
            project["urls"]["Repository"], "https://github.com/oaslananka/adxl355"
        )
        self.assertEqual(
            project["urls"]["Documentation"],
            "https://github.com/oaslananka/adxl355/tree/main/docs",
        )
        self.assertEqual(
            project["urls"]["Changelog"],
            "https://github.com/oaslananka/adxl355/blob/main/CHANGELOG.md",
        )
        self.assertEqual(
            project["urls"]["Security"],
            "https://github.com/oaslananka/adxl355/security/policy",
        )

    def test_rust_distribution_uses_available_name_and_preserves_import_name(
        self,
    ) -> None:
        with (REPO_ROOT / "rust/Cargo.toml").open("rb") as handle:
            manifest = tomllib.load(handle)

        package = manifest["package"]
        self.assertEqual(package["name"], "adxl355-driver")
        self.assertEqual(package["version"], "0.1.0")
        self.assertEqual(manifest["lib"]["name"], "adxl355")
        self.assertEqual(package["repository"], "https://github.com/oaslananka/adxl355")
        self.assertEqual(package["homepage"], "https://github.com/oaslananka/adxl355")
        self.assertEqual(package["documentation"], "https://docs.rs/adxl355-driver")
        self.assertEqual(
            package["include"],
            ["src/**", "Cargo.toml", "Cargo.lock", "README.md", "LICENSE", "COPYRIGHT"],
        )

    def test_node_distribution_uses_owned_scope_and_optional_linux_exports(
        self,
    ) -> None:
        package = json.loads((REPO_ROOT / "node/package.json").read_text())
        lock = json.loads((REPO_ROOT / "node/package-lock.json").read_text())

        self.assertEqual(package["name"], "@oaslananka/adxl355")
        self.assertEqual(lock["name"], "@oaslananka/adxl355")
        self.assertEqual(lock["packages"][""]["name"], "@oaslananka/adxl355")
        self.assertEqual(package["version"], "0.1.0")
        # Keep exact X.Y.Z dependency pins and lock agreement while
        # allowing a reviewed update of any line: the Node.js jobs run
        # the real test suite, so a new vitest major needs no edit here.
        vitest_version = package["devDependencies"]["vitest"]
        self.assertRegex(vitest_version, r"^\d+\.\d+\.\d+$")
        ci_policy.assert_version_at_least(
            self, vitest_version, (5, 0, 5), location="node/package.json vitest"
        )
        self.assertEqual(
            lock["packages"][""]["devDependencies"]["vitest"], vitest_version
        )
        for package_name in ("vitest", "@vitest/mocker", "@vitest/spy"):
            self.assertEqual(
                lock["packages"][f"node_modules/{package_name}"]["version"],
                vitest_version,
                package_name,
            )
        self.assertEqual(package["publishConfig"], {"access": "public"})
        self.assertEqual(set(package["exports"]), {".", "./linux/spi", "./linux/i2c"})
        # Exact optional transport pins with reviewed minimums: a
        # reviewed transport update passes without a test edit.
        ci_policy.assert_optional_transport_pins(self, package, lock)
        self.assertEqual(package["files"], ["dist", "README.md", "LICENSE", "COPYRIGHT"])

    def test_registry_package_readmes_link_policy_and_history(self) -> None:
        for relative in ("node/README.md", "rust/README.md"):
            text = (REPO_ROOT / relative).read_text()
            self.assertIn("CHANGELOG.md", text, relative)
            self.assertIn("security/policy", text, relative)
            self.assertIn("LICENSE", text, relative)

    def test_go_submodule_tag_convention_is_documented(self) -> None:
        versioning = (REPO_ROOT / "docs/versioning.md").read_text()
        publishing = (REPO_ROOT / "docs/publishing.md").read_text()
        self.assertIn("go/v0.1.0", versioning)
        self.assertIn("go/v0.1.0-alpha.3", publishing)
        self.assertIn("module github.com/oaslananka/adxl355/go", versioning)

    def test_registry_name_decisions_are_dated_and_rechecked_before_publish(
        self,
    ) -> None:
        text = (REPO_ROOT / "docs/versioning.md").read_text()
        self.assertIn("2026-08-05", text)
        self.assertIn("PyPI", text)
        self.assertIn("@oaslananka/adxl355", text)
        self.assertIn("adxl355-driver", text)
        self.assertIn("re-check", text)


if __name__ == "__main__":
    unittest.main()
