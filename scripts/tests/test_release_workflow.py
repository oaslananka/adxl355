from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, cast

import yaml

from scripts.generate_python_locks import parse_input, parse_lock
from scripts.tests import ci_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE_WORKFLOW = REPO_ROOT / ".github/workflows/release.yml"
RELEASE_LOCK = REPO_ROOT / "requirements/python/release.txt"
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
PUBLISH_JOBS = {"publish-python", "publish-node", "publish-rust"}
PACKAGE_JOBS = {
    "python-package",
    "rust-package",
    "node-package",
    "go-package",
    "c-cpp-package",
}


class ReleaseWorkflowTests(unittest.TestCase):
    def load_release(self) -> dict[str, Any]:
        return cast(dict[str, Any], yaml.safe_load(RELEASE_WORKFLOW.read_text()))

    def test_publish_verification_outlasts_registry_propagation(self) -> None:
        # npm 0.2.1 was published but not yet visible after 60 seconds.
        jobs = self.load_release()["jobs"]
        for job_name in PUBLISH_JOBS:
            verify = [
                str(step["run"])
                for step in jobs[job_name]["steps"]
                if "--require-published" in str(step.get("run", ""))
            ]
            self.assertEqual(len(verify), 1, job_name)
            words = verify[0].replace("\\\n", " ").split()
            attempts = int(words[words.index("--attempts") + 1])
            interval = int(words[words.index("--interval-seconds") + 1])
            self.assertGreaterEqual((attempts - 1) * interval, 300, job_name)

    def test_esp_component_upload_is_gated_pinned_and_token_free(self) -> None:
        job = self.load_release()["jobs"]["publish-esp-component"]
        self.assertIn("REGISTRY_PUBLISHING_ENABLED == 'true'", job["if"])
        self.assertIn("vars.ESP_COMPONENT_NAMESPACE != ''", job["if"])
        self.assertEqual(job["environment"], "release")
        self.assertEqual(
            job["permissions"], {"contents": "read", "id-token": "write"}
        )
        self.assertEqual(job["needs"], ["preflight", "release-bundle", "hil-policy"])
        release_sha = "${{ needs.preflight.outputs.release_sha }}"
        checkout, upload = job["steps"]
        self.assertEqual(checkout["with"]["ref"], release_sha)
        self.assertRegex(
            upload["uses"], r"^espressif/upload-components-ci-action@[0-9a-f]{40}$"
        )
        self.assertEqual(upload["with"]["commit_sha"], release_sha)
        self.assertNotIn("api_token", upload["with"])

    def test_placeholder_gate_is_removed(self) -> None:
        text = RELEASE_WORKFLOW.read_text()
        self.assertNotIn("assumes CI was green", text)
        self.assertNotIn("In a real workflow", text)

    def test_release_reuses_ci_workflow(self) -> None:
        release = self.load_release()
        self.assertEqual(release["jobs"]["ci"]["uses"], "./.github/workflows/ci.yml")
        ci = yaml.safe_load(CI_WORKFLOW.read_text())
        triggers = ci.get("on", ci.get(True, {}))
        self.assertIn("workflow_call", triggers)

    def test_registry_publication_discloses_unverified_hardware_without_blocking_ci(
        self,
    ) -> None:
        jobs = self.load_release()["jobs"]
        self.assertIn("hil-policy", jobs)
        policy = jobs["hil-policy"]
        self.assertEqual(
            policy["if"], "${{ vars.REGISTRY_PUBLISHING_ENABLED == 'true' }}"
        )
        self.assertEqual(policy["needs"], ["preflight"])
        self.assertEqual(policy["permissions"], {"contents": "read"})
        self.assertEqual(
            policy["steps"][0]["with"]["ref"],
            "${{ needs.preflight.outputs.release_sha }}",
        )
        self.assertEqual(policy["steps"][0]["with"]["fetch-depth"], 0)
        self.assertTrue(policy["steps"][0]["with"]["fetch-tags"])
        script = "\n".join(str(step.get("run", "")) for step in policy["steps"])
        self.assertIn("scripts/check_hil_release.sh --report-only", script)
        self.assertIn("hardware-validation-disclosure.json", script)
        self.assertIn("Hardware validation: NOT VERIFIED", script)
        self.assertIn("::warning title=Hardware acceptance not verified", script)
        self.assertNotIn("--require-software-only", script)
        self.assertIn("RELEASE_SHA", script)
        for name in PUBLISH_JOBS:
            self.assertIn("hil-policy", jobs[name]["needs"])
        for name in PACKAGE_JOBS:
            self.assertNotIn("hil-policy", jobs[name]["needs"])
        self.assertNotIn("hil-policy", jobs["ci"].get("needs", []))

    def test_every_package_job_requires_ci_and_preflight(self) -> None:
        jobs = self.load_release()["jobs"]
        for job_name in PACKAGE_JOBS:
            self.assertEqual(set(jobs[job_name]["needs"]), {"ci", "preflight"})

    def test_release_has_job_scoped_least_privilege_and_bundle_artifact(self) -> None:
        release = self.load_release()
        jobs = release["jobs"]
        self.assertEqual(release["permissions"], {})
        for job_name in {"ci", "preflight", *PACKAGE_JOBS}:
            self.assertEqual(jobs[job_name]["permissions"], {"contents": "read"})
        self.assertEqual(
            jobs["release-bundle"]["permissions"],
            {
                "contents": "read",
                "id-token": "write",
                "attestations": "write",
                "artifact-metadata": "write",
            },
        )
        self.assertIn("release-bundle", jobs)
        self.assertIn("actions/upload-artifact", RELEASE_WORKFLOW.read_text())

    def test_dependency_installation_is_pinned_and_script_safe(self) -> None:
        text = RELEASE_WORKFLOW.read_text()
        self.assertIn("requirements/python/release.txt", text)
        self.assertIn("--require-hashes", text)
        self.assertIn("python -m build --no-isolation", text)
        # Reviewed hash-locked release tooling: an update may raise the
        # exact pin but never drop below it.
        ci_policy.assert_python_pin_at_least(
            self,
            RELEASE_LOCK.read_text(),
            "build",
            (1, 5, 0),
            location="requirements/python/release.txt",
        )
        release_inputs = {
            requirement.normalized_name: requirement.version
            for requirement in parse_input(RELEASE_LOCK.with_suffix(".in"))
        }
        self.assertIn("build", release_inputs)
        self.assertEqual(parse_lock(RELEASE_LOCK)["build"][0], release_inputs["build"])
        self.assertIn("npm ci --ignore-scripts", text)
        preflight_commands = "\n".join(
            str(step.get("run", ""))
            for step in self.load_release()["jobs"]["preflight"]["steps"]
        )
        self.assertNotIn("--github-output", preflight_commands)

    def test_python_release_normalizes_sdist_before_checksums(self) -> None:
        text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        build = text.index("python -m build --no-isolation python --outdir")
        normalize = text.index("python scripts/normalize_sdist.py")
        checksum = text.index("sha256sum -- ./*.whl ./*.tar.gz")
        self.assertLess(build, normalize)
        self.assertLess(normalize, checksum)
        self.assertIn('SOURCE_DATE_EPOCH="$(git show -s --format=%ct HEAD)"', text)

    def test_package_jobs_checkout_preflight_sha_and_upload_checksums(self) -> None:
        jobs = self.load_release()["jobs"]
        workflow_text = RELEASE_WORKFLOW.read_text()
        self.assertGreaterEqual(workflow_text.count("sha256sum"), len(PACKAGE_JOBS) + 1)
        for job_name in PACKAGE_JOBS:
            checkout_steps = [
                step
                for step in jobs[job_name]["steps"]
                if step.get("uses", "").startswith("actions/checkout")
            ]
            self.assertEqual(len(checkout_steps), 1)
            self.assertEqual(
                checkout_steps[0]["with"]["ref"],
                "${{ needs.preflight.outputs.release_sha }}",
            )
            self.assertTrue(
                any(
                    step.get("uses", "").startswith("actions/upload-artifact")
                    for step in jobs[job_name]["steps"]
                )
            )

    def test_preflight_checks_out_the_requested_release_tag(self) -> None:
        steps = self.load_release()["jobs"]["preflight"]["steps"]
        checkout_steps = [
            step
            for step in steps
            if str(step.get("uses", "")).startswith("actions/checkout@")
        ]
        self.assertEqual(len(checkout_steps), 1)
        self.assertEqual(checkout_steps[0]["with"]["ref"], "${{ env.RELEASE_TAG }}")
        self.assertEqual(checkout_steps[0]["with"]["fetch-depth"], 0)
        self.assertFalse(checkout_steps[0]["with"]["persist-credentials"])

    def test_preflight_resolves_the_requested_immutable_tag_commit(self) -> None:
        commands = "\n".join(
            str(step.get("run", ""))
            for step in self.load_release()["jobs"]["preflight"]["steps"]
        )
        self.assertIn('git rev-parse "${RELEASE_TAG}^{commit}"', commands)
        self.assertIn('--sha "$resolved_sha"', commands)
        self.assertNotIn("RELEASE_SHA: ${{ github.sha }}", RELEASE_WORKFLOW.read_text())

    def test_preflight_exports_ecosystem_versions_and_package_names(self) -> None:
        outputs = self.load_release()["jobs"]["preflight"]["outputs"]
        self.assertEqual(
            set(outputs),
            {
                "tag",
                "version",
                "python_version",
                "core_version",
                "go_tag",
                "rust_crate_name",
                "node_package_name",
                "release_sha",
                "short_sha",
            },
        )

    def test_every_package_artifact_is_inspected_and_smoke_tested(self) -> None:
        jobs = self.load_release()["jobs"]
        for job_name in PACKAGE_JOBS:
            commands = "\n".join(
                str(step.get("run", "")) for step in jobs[job_name]["steps"]
            )
            self.assertIn("scripts/release_artifacts.py", commands, job_name)
            self.assertNotIn("--no-smoke", commands, job_name)
        rust_commands = "\n".join(
            str(step.get("run", "")) for step in jobs["rust-package"]["steps"]
        )
        self.assertIn("adxl355-driver-${VERSION}.crate", rust_commands)

    def test_registry_publication_has_no_untrusted_trigger_or_runner(self) -> None:
        release = self.load_release()
        triggers = release.get("on", release.get(True, {}))
        self.assertNotIn("pull_request", triggers)
        self.assertNotIn("pull_request_target", triggers)
        self.assertNotIn("workflow_run", triggers)
        for job_name in PUBLISH_JOBS:
            job = release["jobs"][job_name]
            ci_policy.assert_hosted_runner(
                self,
                job["runs-on"],
                system="ubuntu",
                arch="x64",
                minimum=ci_policy.UBUNTU_IMAGE_MINIMUM,
                location=f"release.yml {job_name}",
            )
            self.assertNotIn("continue-on-error", job)

    def test_each_registry_job_downloads_only_its_verified_family(self) -> None:
        jobs = self.load_release()["jobs"]
        expected = {
            "publish-python": "package-python-",
            "publish-node": "package-node-",
            "publish-rust": "package-rust-",
        }
        for job_name, prefix in expected.items():
            downloads = [
                step
                for step in jobs[job_name]["steps"]
                if str(step.get("uses", "")).startswith("actions/download-artifact@")
            ]
            self.assertEqual(len(downloads), 1)
            self.assertTrue(str(downloads[0]["with"]["name"]).startswith(prefix))
        self.assertNotIn("skip-existing", RELEASE_WORKFLOW.read_text())

    def test_release_publication_cannot_cancel_an_in_progress_run(self) -> None:
        release = self.load_release()
        self.assertFalse(release["concurrency"]["cancel-in-progress"])

    def test_registry_publish_jobs_use_current_tooling_for_old_tags(self) -> None:
        jobs = self.load_release()["jobs"]
        for job_name in ("publish-python", "publish-node"):
            checkouts = [
                step
                for step in jobs[job_name]["steps"]
                if str(step.get("uses", "")).startswith("actions/checkout@")
            ]
            self.assertEqual(len(checkouts), 1)
            self.assertEqual(checkouts[0]["with"]["ref"], "${{ github.sha }}")
            self.assertFalse(checkouts[0]["with"]["persist-credentials"])

        rust_checkouts = [
            step
            for step in jobs["publish-rust"]["steps"]
            if str(step.get("uses", "")).startswith("actions/checkout@")
        ]
        self.assertEqual(len(rust_checkouts), 2)
        self.assertEqual(
            rust_checkouts[0]["with"]["ref"],
            "${{ needs.preflight.outputs.release_sha }}",
        )
        self.assertEqual(rust_checkouts[1]["with"]["ref"], "${{ github.sha }}")
        self.assertEqual(rust_checkouts[1]["with"]["path"], ".release-tooling")
        rust_commands = "\n".join(
            str(step.get("run", "")) for step in jobs["publish-rust"]["steps"]
        )
        self.assertIn(".release-tooling/scripts/registry_release.py", rust_commands)

    def test_registry_publish_jobs_reuse_verified_artifacts_with_oidc(self) -> None:
        release = self.load_release()
        jobs = release["jobs"]
        for job_name in PUBLISH_JOBS:
            job = jobs[job_name]
            ci_policy.assert_hosted_runner(
                self,
                job["runs-on"],
                system="ubuntu",
                arch="x64",
                minimum=ci_policy.UBUNTU_IMAGE_MINIMUM,
                location=f"release.yml {job_name}",
            )
            self.assertEqual(job["environment"], "release")
            self.assertEqual(
                job["permissions"], {"contents": "read", "id-token": "write"}
            )
            self.assertIn("release-bundle", job["needs"])
            self.assertIn("preflight", job["needs"])
            actions = [str(step.get("uses", "")) for step in job["steps"]]
            self.assertTrue(
                any(
                    action.startswith("actions/download-artifact@")
                    for action in actions
                )
            )
            commands = "\n".join(str(step.get("run", "")) for step in job["steps"])
            self.assertIn("scripts/registry_release.py", commands)
            self.assertIn("sha256sum --check SHA256SUMS", commands)

    def test_registry_publish_jobs_are_idempotent_and_token_free(self) -> None:
        text = RELEASE_WORKFLOW.read_text()
        self.assertIn("publish_required", text)
        self.assertIn("--require-published", text)
        self.assertIn("vars.REGISTRY_PUBLISHING_ENABLED == 'true'", text)
        self.assertNotRegex(text, r"secrets\.(NPM|PYPI|CARGO|TWINE|REGISTRY).*TOKEN")
        # Reviewed PyPI trusted-publishing Action: SHA-pinned with its
        # release annotation, shared by every reference, and never below
        # the reviewed release line.
        ci_policy.assert_action_pin_floor(
            self,
            "pypa/gh-action-pypi-publish",
            minimum=(1, 0, 0),
            require_present=True,
        )
        # Official crates.io OIDC credential Action updates are manually
        # reviewed: every reference shares one immutable SHA + semver
        # annotation and never drops below the reviewed minimum release,
        # so an ordinary minor or major update keeps this test green.
        ci_policy.assert_action_pin_floor(
            self,
            "rust-lang/crates-io-auth-action",
            minimum=(1, 0, 5),
            require_present=True,
        )

    def test_c_cpp_release_job_reuses_the_verified_c_core_build(self) -> None:
        jobs = self.load_release()["jobs"]
        commands = "\n".join(
            str(step.get("run", "")) for step in jobs["c-cpp-package"]["steps"]
        )
        self.assertIn("-DCMAKE_PREFIX_PATH=${{ github.workspace }}/c/build", commands)

    def test_release_enforces_and_uploads_package_size_evidence(self) -> None:
        text = RELEASE_WORKFLOW.read_text()
        for family in ("python", "rust", "node", "go", "native", "release"):
            self.assertIn(f"--family {family}", text)
        self.assertGreaterEqual(text.count("SIZE_REPORT.json"), len(PACKAGE_JOBS))
        self.assertIn("RELEASE_SIZE_REPORT.json", text)


if __name__ == "__main__":
    unittest.main()
