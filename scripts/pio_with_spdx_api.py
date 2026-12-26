#!/usr/bin/env python3
"""Run PlatformIO with the SPDX license list fetched from the GitHub API.

``platformio.package.manifest.schema.load_spdx_licenses`` downloads the
SPDX list from raw.githubusercontent.com for every manifest license check,
and that host is rate limited per address, so the embedded check fails
with "Could not load SPDX licenses for validation" however often it is
retried. This wrapper replaces that module's ``fetch_remote_content`` for
this process only: the SPDX URL comes from the GitHub contents API with
the job token, every other URL keeps the original function, and the
installed PlatformIO files stay untouched.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable
from urllib.parse import urlparse

API_ROOT = "https://api.github.com/repos/spdx/license-list-data/contents/"
RAW_PREFIX = "/spdx/license-list-data/"


def api_target(url: str) -> str | None:
    """GitHub API URL for an SPDX list URL, None for any other URL."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
        return None
    if not parsed.path.startswith(RAW_PREFIX):
        return None
    ref, _, file_path = parsed.path[len(RAW_PREFIX) :].partition("/")
    return f"{API_ROOT}{file_path}?ref={ref}" if ref and file_path else None


def wrap(original: Callable[..., str]) -> Callable[..., str]:
    """fetch_remote_content replacement; the GitHub API for SPDX URLs only."""

    def fetch(url: str, *args: object, **kwargs: object) -> str:
        target = api_target(url)
        if target is None:
            return original(url, *args, **kwargs)
        # Only this branch talks HTTP; requests ships with PlatformIO.
        import requests

        headers = {"Accept": "application/vnd.github.raw+json"}
        job_token = os.environ.get("GITHUB_TOKEN")
        if job_token:
            headers["Authorization"] = f"Bearer {job_token}"
        response = requests.get(target, headers=headers, timeout=30)
        response.raise_for_status()
        return response.text

    return fetch


def main(argv: list[str] | None = None) -> int:
    schema = importlib.import_module("platformio.package.manifest.schema")

    original = getattr(schema, "fetch_remote_content", None)
    if not callable(original):
        raise SystemExit(
            "platformio.package.manifest.schema no longer defines "
            "fetch_remote_content; update scripts/pio_with_spdx_api.py"
        )
    schema.fetch_remote_content = wrap(original)
    from platformio.__main__ import main as pio_main

    return pio_main(list(sys.argv if argv is None else argv))


if __name__ == "__main__":
    sys.exit(main())
