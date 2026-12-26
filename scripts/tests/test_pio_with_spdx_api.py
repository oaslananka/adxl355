from __future__ import annotations

import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import yaml  # type: ignore[import-untyped]

from scripts import pio_with_spdx_api

CI_WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
RAW_SPDX_URL = "https://raw.githubusercontent.com/spdx/license-list-data/v3.28.0/json/licenses.json"
API_SPDX_URL = (
    "https://api.github.com/repos/spdx/license-list-data/"
    "contents/json/licenses.json?ref=v3.28.0"
)
PACK_COMMAND = (
    'scripts/retry.sh --attempts 4 --pauses "5 15 30" -- '
    "python scripts/pio_with_spdx_api.py pkg pack . --output "
    "artifacts/platformio/adxl355-arduino.tar.gz"
)
PACK_STEP = "Verify Arduino library package contents"


def fake_platformio_modules(schema: types.ModuleType) -> dict[str, object]:
    """Build the PlatformIO module chain main() imports, without PlatformIO."""
    entry = types.ModuleType("platformio.__main__")
    entry.main = mock.Mock(return_value=0)
    return {
        "platformio.package.manifest.schema": schema,
        "platformio.__main__": entry,
    }


class WrapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original = mock.Mock(return_value="original body")

    def run_fetch(self, url, job_token=None, response=None):
        """Call the wrapper against a stubbed requests module, without network."""
        response = response if response is not None else mock.Mock(text="api body")
        get = mock.Mock(return_value=response)
        self.enterContext(mock.patch.dict(sys.modules, {"requests": mock.Mock(get=get)}))
        self.enterContext(mock.patch.dict(os.environ, {"GITHUB_TOKEN": job_token or ""}))
        result = pio_with_spdx_api.wrap(self.original)(url)
        return get, result

    def test_spdx_url_uses_the_api_and_the_header_only_with_a_token(self) -> None:
        credential = "job-secret-value"
        get, result = self.run_fetch(RAW_SPDX_URL, job_token=credential)
        self.assertEqual(result, "api body")
        get.assert_called_once_with(API_SPDX_URL, headers=mock.ANY, timeout=30)
        self.assertEqual(
            get.call_args.kwargs["headers"],
            {
                "Accept": "application/vnd.github.raw+json",
                "Authorization": "Bearer job-secret-value",
            },
        )
        self.original.assert_not_called()
        get, _ = self.run_fetch(RAW_SPDX_URL)
        self.assertNotIn("Authorization", get.call_args.kwargs["headers"])

    def test_foreign_and_lookalike_urls_go_to_the_original_function(self) -> None:
        lookalike = "https://raw.githubusercontent.com.example.org"
        for url in (
            f"{lookalike}/spdx/license-list-data/v3.28.0/json/licenses.json",
            "https://example.com/spdx/license-list-data/v3.28.0/json/licenses.json",
            "http://raw.githubusercontent.com/spdx/license-list-data/v3.28.0/json/licenses.json",
        ):
            with self.subTest(url=url):
                get, _ = self.run_fetch(url)
                get.assert_not_called()
                self.original.assert_called_with(url)

    def test_an_http_error_from_the_api_stays_an_error(self) -> None:
        class ApiHttpError(Exception):
            pass

        response = mock.Mock(text="api body")
        response.raise_for_status.side_effect = ApiHttpError("403 Client Error")
        with self.assertRaises(ApiHttpError):
            self.run_fetch(RAW_SPDX_URL, response=response)


class MainTests(unittest.TestCase):
    def test_main_wraps_schema_and_runs_platformio_or_stops(self) -> None:
        schema = types.ModuleType("platformio.package.manifest.schema")
        modules = fake_platformio_modules(schema)
        self.enterContext(mock.patch.dict(sys.modules, modules))
        with self.assertRaisesRegex(SystemExit, "fetch_remote_content"):
            pio_with_spdx_api.main(["pio_with_spdx_api.py", "pkg", "pack"])
        modules["platformio.__main__"].main.assert_not_called()
        schema.fetch_remote_content = mock.Mock(return_value="original body")
        status = pio_with_spdx_api.main(["pio_with_spdx_api.py", "pkg", "pack"])
        self.assertEqual(status, 0)
        modules["platformio.__main__"].main.assert_called_once_with(
            ["pio_with_spdx_api.py", "pkg", "pack"]
        )


class WorkflowTests(unittest.TestCase):
    def test_pack_step_runs_the_script_with_retry_and_the_token(self) -> None:
        rendered = CI_WORKFLOW.read_text(encoding="utf-8")
        embedded = yaml.safe_load(rendered)["jobs"]["embedded"]
        pack = next(s for s in embedded["steps"] if s.get("name") == PACK_STEP)
        self.assertIn(PACK_COMMAND, str(pack["run"]))
        self.assertEqual(pack["env"]["GITHUB_TOKEN"], "${{ github.token }}")
        # The job token is handed to this one step only.
        self.assertEqual(rendered.count("${{ github.token }}"), 1)
