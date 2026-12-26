"""Protect the SPDX license list arrangement of the embedded CI job.

PlatformIO Core downloads ``licenses.json`` from raw.githubusercontent.com
every time it validates the ``license`` field of a manifest, and GitHub
rate-limits that address per host, which failed the required embedded
check. The arrangement keeps validation on the real SPDX list without
contacting that address: the job fetches the file for the version the
installed PlatformIO asks for through the GitHub API with the job token,
and a local mirror serves it at the exact URL PlatformIO requests, trusted
through a job-local certificate authority. These tests pin the derivation,
the validation, the mirror, and the workflow wiring.
"""

from __future__ import annotations

import base64
import http.server
import json
import shutil
import socket
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, cast
from unittest import mock

try:  # The embedded CI environment ships PlatformIO without PyYAML.
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - exercised only without PyYAML
    yaml = None  # type: ignore[assignment]

from scripts import spdx_license_list

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
LIBRARY_JSON = REPO_ROOT / "library.json"
RETRY_PREFIX = 'scripts/retry.sh --attempts 4 --pauses "5 15 30" --'

# A verbatim copy of the PlatformIO function that names the SPDX list.
PLATFORMIO_SCHEMA_SNIPPET = '''    @staticmethod
    @memoized(expire="1h")
    def load_spdx_licenses():
        version = "3.28.0"
        spdx_data_url = (
            "https://raw.githubusercontent.com/spdx/license-list-data/"
            f"v{version}/json/licenses.json"
        )
        return json.loads(fetch_remote_content(spdx_data_url))
'''

# The same function after a hypothetical move to another host: the
# arrangement must refuse to guess instead of serving the wrong file.
MOVED_HOST_SNIPPET = '''    @staticmethod
    @memoized(expire="1h")
    def load_spdx_licenses():
        version = "3.28.0"
        spdx_data_url = "https://downloads.example.org/spdx/licenses.json"
        return json.loads(fetch_remote_content(spdx_data_url))
'''

# A version that is not a dotted number: refuse rather than build a URL.
NON_NUMERIC_VERSION_SNIPPET = '''    @staticmethod
    @memoized(expire="1h")
    def load_spdx_licenses():
        version = "latest"
        spdx_data_url = (
            "https://raw.githubusercontent.com/spdx/license-list-data/"
            f"v{version}/json/licenses.json"
        )
        return json.loads(fetch_remote_content(spdx_data_url))
'''

SMALL_LIST = {
    "licenseListVersion": "3.28.0",
    "releaseDate": "2026-02-20T00:00:00Z",
    "licenses": [{"licenseId": "0BSD"}, {"licenseId": "MIT"}],
}


def contents_api_response(payload: bytes) -> bytes:
    return json.dumps(
        {
            "content": base64.b64encode(payload).decode("ascii"),
            "encoding": "base64",
        }
    ).encode("utf-8")


def read_http_message(
    connection: socket.socket | ssl.SSLSocket,
) -> tuple[str, dict[str, str], bytes]:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = connection.recv(4096)
        if not chunk:
            raise ConnectionError("peer closed before the header block ended")
        data += chunk
        if len(data) > 65536:
            raise ConnectionError("header block larger than 64 KiB")
    head, separator, body = data.partition(b"\r\n\r\n")
    if not separator:
        raise ConnectionError("no header terminator in the received block")
    lines = head.decode("latin-1").split("\r\n")
    status: str = lines[0]
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    length = int(headers.get("content-length", "0"))
    while len(body) < length:
        chunk = connection.recv(4096)
        if not chunk:
            break
        body += chunk
    return status, headers, body


class _UpstreamHandler(http.server.BaseHTTPRequestHandler):
    """Plain HTTP endpoint used to prove that non-mirror traffic tunnels."""

    def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
        body = b"upstream-ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        pass


class SpdxTargetDerivationTests(unittest.TestCase):
    def test_derives_the_urls_platformio_requests_from_its_schema_source(
        self,
    ) -> None:
        target = spdx_license_list.derive_target(PLATFORMIO_SCHEMA_SNIPPET)
        self.assertEqual(target.version, "3.28.0")
        self.assertEqual(target.host, "raw.githubusercontent.com")
        self.assertEqual(target.repository, "spdx/license-list-data")
        self.assertEqual(target.file_path, "json/licenses.json")
        self.assertEqual(
            target.raw_url,
            "https://raw.githubusercontent.com/spdx/license-list-data/"
            "v3.28.0/json/licenses.json",
        )
        self.assertEqual(
            target.request_path,
            "/spdx/license-list-data/v3.28.0/json/licenses.json",
        )
        self.assertEqual(
            target.api_url,
            "https://api.github.com/repos/spdx/license-list-data/contents/"
            "json/licenses.json?ref=v3.28.0",
        )

    def test_a_schema_shape_we_do_not_understand_is_a_loud_error(self) -> None:
        cases = {
            "empty source": "",
            "no such function": "class Other:\n    pass\n",
            "no version": "def load_spdx_licenses():\n    pass\n",
            "moved host": MOVED_HOST_SNIPPET,
            "non-numeric version": NON_NUMERIC_VERSION_SNIPPET,
        }
        for label, source in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(spdx_license_list.ArrangementError):
                    spdx_license_list.derive_target(source)

    def test_installed_platformio_requests_exactly_the_url_we_serve(self) -> None:
        # The end-to-end Renovate guard: PlatformIO's own code builds the
        # URL, a stub records it without any network access, and the
        # recorded URL must equal the one this arrangement derives.
        try:
            from platformio.package.manifest import schema as pio_schema
        except ImportError:
            self.skipTest("PlatformIO Core is not installed in this environment")
        source = Path(cast(str, pio_schema.__file__)).read_text(encoding="utf-8")
        target = spdx_license_list.derive_target(source)
        recorded: list[str] = []

        def record_fetch(url: str) -> str:
            recorded.append(url)
            return json.dumps({"licenses": []})

        try:
            with mock.patch.object(pio_schema, "fetch_remote_content", record_fetch):
                pio_schema.ManifestSchema.load_spdx_licenses()
        finally:
            pio_schema.ManifestSchema.load_spdx_licenses.reset()
        self.assertEqual(recorded, [target.raw_url])


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.target = spdx_license_list.derive_target(PLATFORMIO_SCHEMA_SNIPPET)

    def test_fetch_attaches_the_job_authorization_and_returns_exact_bytes(
        self,
    ) -> None:
        list_payload = json.dumps(SMALL_LIST).encode("utf-8")
        recorded: dict[str, Any] = {}

        def fake_get(url: str, headers: dict[str, str]) -> bytes:
            recorded["url"] = url
            recorded["headers"] = dict(headers)
            return contents_api_response(list_payload)

        result = spdx_license_list.fetch_license_list(
            self.target, auth_value="job-credential", http_get=fake_get
        )
        self.assertEqual(result, list_payload)
        self.assertEqual(recorded["url"], self.target.api_url)
        auth_header = recorded["headers"].get("Authorization")
        self.assertEqual(auth_header, "Bearer job-credential")

        recorded.clear()
        spdx_license_list.fetch_license_list(
            self.target, auth_value=None, http_get=fake_get
        )
        self.assertNotIn("Authorization", recorded["headers"])

    def test_fetch_falls_back_to_the_blob_endpoint_when_content_is_truncated(
        self,
    ) -> None:
        list_payload = json.dumps(SMALL_LIST).encode("utf-8")
        blob_url = "https://api.github.com/repos/spdx/license-list-data/git/blobs/abc"
        responses = iter(
            [
                json.dumps(
                    {"content": "", "encoding": "none", "git_url": blob_url}
                ).encode("utf-8"),
                contents_api_response(list_payload),
            ]
        )
        requested: list[str] = []

        def fake_get(url: str, _headers: dict[str, str]) -> bytes:
            requested.append(url)
            return next(responses)

        result = spdx_license_list.fetch_license_list(
            self.target, auth_value=None, http_get=fake_get
        )
        self.assertEqual(result, list_payload)
        self.assertEqual(requested, [self.target.api_url, blob_url])

    def test_a_missing_or_empty_license_list_is_never_accepted(self) -> None:
        broken_payloads = [
            b"not json at all",
            b"[]",
            b"{}",
            b'{"licenses": [{"licenseId": "MIT"}]}',
            b'{"licenseListVersion": "3.28.0"}',
            b'{"licenseListVersion": "3.28.0", "licenses": []}',
            b'{"licenseListVersion": "3.28.0", "licenses": [{}]}',
            b'{"licenseListVersion": "3.28.0", "licenses": [{"licenseId": ""}]}',
            b'{"licenseListVersion": "3.28.0", "licenses": ["MIT"]}',
        ]
        for payload in broken_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(spdx_license_list.ArrangementError):
                    spdx_license_list.validate_license_list(payload)
        valid = spdx_license_list.validate_license_list(
            json.dumps(SMALL_LIST).encode("utf-8")
        )
        self.assertEqual(len(valid["licenses"]), 2)

    def test_fetch_surfaces_a_missing_list_instead_of_succeeding(self) -> None:
        def fake_get(_url: str, _headers: dict[str, str]) -> bytes:
            return b'{"message": "Not Found"}'

        with self.assertRaises(spdx_license_list.ArrangementError):
            spdx_license_list.fetch_license_list(
                self.target, auth_value=None, http_get=fake_get
            )

    def test_load_license_list_rejects_missing_or_invalid_files(self) -> None:
        work_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.assertRaises(spdx_license_list.ArrangementError):
            spdx_license_list.load_license_list(work_dir / "licenses.json")
        broken = work_dir / "broken.json"
        broken.write_text("{}", encoding="utf-8")
        with self.assertRaises(spdx_license_list.ArrangementError):
            spdx_license_list.load_license_list(broken)
        good = work_dir / "licenses.json"
        good.write_bytes(json.dumps(SMALL_LIST).encode("utf-8"))
        self.assertEqual(
            spdx_license_list.load_license_list(good),
            json.dumps(SMALL_LIST).encode("utf-8"),
        )


class MirrorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.target = spdx_license_list.derive_target(PLATFORMIO_SCHEMA_SNIPPET)
        self.payload = json.dumps(SMALL_LIST).encode("utf-8")
        self.work_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def tunnel(
        self,
        mirror: spdx_license_list.MirrorServer,
        server_name: str,
        path: str,
        ca_file: Path | None,
    ) -> tuple[str, dict[str, str], bytes]:
        connection = socket.create_connection(("127.0.0.1", mirror.port), timeout=10)
        try:
            connect = (
                f"CONNECT {server_name}:443 HTTP/1.1\r\n"
                f"Host: {server_name}:443\r\n\r\n"
            )
            connection.sendall(connect.encode("ascii"))
            status, _headers, _body = read_http_message(connection)
            if not status.startswith("HTTP/1.1 200"):
                raise AssertionError(f"CONNECT refused with: {status}")
            if ca_file is None:
                context = ssl.create_default_context()
            else:
                context = ssl.create_default_context(cafile=str(ca_file))
            tls = context.wrap_socket(connection, server_hostname=server_name)
        except BaseException:
            connection.close()
            raise
        try:
            tls.sendall(
                f"GET {path} HTTP/1.1\r\nHost: {server_name}\r\n\r\n".encode("ascii")
            )
            return read_http_message(tls)
        finally:
            tls.close()

    @unittest.skipUnless(
        shutil.which("openssl"), "openssl is required to mint the mirror certificate"
    )
    def test_mirror_serves_only_the_requested_path_and_needs_its_ca(self) -> None:
        mirror = spdx_license_list.start_mirror(
            self.target, self.payload, self.work_dir
        )
        self.addCleanup(mirror.shutdown)

        # The exact URL PlatformIO requests, trusted through the CA the
        # job builds: TLS verification stays on and succeeds.
        status, _headers, body = self.tunnel(
            mirror,
            self.target.host,
            self.target.request_path,
            self.work_dir / "ca-bundle.pem",
        )
        self.assertTrue(status.startswith("HTTP/1.1 200"), status)
        self.assertEqual(body, self.payload)

        # Another path is refused: a PlatformIO URL change must fail the
        # check instead of silently receiving a stale list.
        status, _headers, _body = self.tunnel(
            mirror,
            self.target.host,
            "/spdx/license-list-data/v0.0.0/json/licenses.json",
            self.work_dir / "ca-bundle.pem",
        )
        self.assertTrue(status.startswith("HTTP/1.1 404"), status)

        # The default trust store does not accept the mirror certificate:
        # the arrangement trusts its own CA explicitly, it does not switch
        # certificate verification off.
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.tunnel(
                mirror,
                self.target.host,
                self.target.request_path,
                ca_file=None,
            )

    @unittest.skipUnless(
        shutil.which("openssl"), "openssl is required to mint the mirror certificate"
    )
    def test_mirror_forwards_hosts_other_than_the_spdx_host(self) -> None:
        upstream = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _UpstreamHandler
        )
        upstream_thread = threading.Thread(
            target=upstream.serve_forever, daemon=True
        )
        upstream_thread.start()
        self.addCleanup(upstream.shutdown)
        self.addCleanup(upstream.server_close)

        mirror = spdx_license_list.start_mirror(
            self.target, self.payload, self.work_dir
        )
        self.addCleanup(mirror.shutdown)

        upstream_port = upstream.server_address[1]
        connection = socket.create_connection(("127.0.0.1", mirror.port), timeout=10)
        try:
            connection.sendall(
                f"CONNECT 127.0.0.1:{upstream_port} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{upstream_port}\r\n\r\n".encode("ascii")
            )
            status, _headers, _body = read_http_message(connection)
            self.assertRegex(status, r"^HTTP/1\.\d 200\b")
            connection.sendall(
                b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
            )
            status, _headers, body = read_http_message(connection)
            self.assertRegex(status, r"^HTTP/1\.\d 200\b")
            self.assertEqual(body, b"upstream-ok")
        finally:
            connection.close()

    def test_mirror_refuses_an_invalid_list_payload(self) -> None:
        with self.assertRaises(spdx_license_list.ArrangementError):
            spdx_license_list.start_mirror(self.target, b"{}", self.work_dir)


class EmbeddedWorkflowWiringTests(unittest.TestCase):
    @unittest.skipIf(yaml is None, "PyYAML is not installed in this environment")
    def load_jobs(self) -> dict[str, Any]:
        workflow = cast(
            dict[str, Any], yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
        )
        return cast(dict[str, Any], workflow["jobs"])

    @unittest.skipIf(yaml is None, "PyYAML is not installed in this environment")
    def test_embedded_job_fetches_and_serves_the_spdx_list(self) -> None:
        embedded = self.load_jobs()["embedded"]
        step_list = [
            step for step in embedded["steps"] if isinstance(step, dict)
        ]
        fetch_steps = [
            step
            for step in step_list
            if "spdx_license_list.py fetch" in str(step.get("run", ""))
        ]
        self.assertEqual(len(fetch_steps), 1, "exactly one SPDX fetch step")
        fetch = fetch_steps[0]
        self.assertEqual(fetch.get("env"), {"GITHUB_TOKEN": "${{ github.token }}"})
        self.assertIn(f"{RETRY_PREFIX} python scripts/spdx_license_list.py fetch", str(fetch["run"]))

        pack_index = next(
            index
            for index, step in enumerate(step_list)
            if "pio pkg pack" in str(step.get("run", ""))
        )
        fetch_index = step_list.index(fetch)
        self.assertLess(fetch_index, pack_index, "the list is fetched before the pack")

        pack_run = str(step_list[pack_index].get("run", ""))
        self.assertIn("spdx_license_list.py serve", pack_run)
        self.assertIn('--list "$spdx_dir/licenses.json"', pack_run)
        self.assertIn("HTTPS_PROXY=", pack_run)
        self.assertIn("REQUESTS_CA_BUNDLE=", pack_run)
        self.assertIn("ca-bundle.pem", pack_run)
        self.assertIn("trap", pack_run)
        self.assertLess(
            pack_run.index("spdx_license_list.py serve"),
            pack_run.index("pio pkg pack"),
            "the mirror is up before PlatformIO validates the manifest",
        )

        # The arrangement provides content; it never patches or
        # reconfigures the installed PlatformIO package.
        commands = "\n".join(
            str(step.get("run", "")) for step in embedded["steps"]
        )
        self.assertNotIn("site-packages", commands)
        self.assertNotIn("PLATFORMIO_SETTING", commands)
        self.assertNotIn("enable_proxy_strict_ssl", commands)

    @unittest.skipIf(yaml is None, "PyYAML is not installed in this environment")
    def test_embedded_checkout_stays_credential_free(self) -> None:
        embedded = self.load_jobs()["embedded"]
        checkout = next(
            step
            for step in embedded["steps"]
            if str(step.get("uses", "")).startswith("actions/checkout@")
        )
        self.assertFalse(checkout["with"]["persist-credentials"])

    def test_library_json_keeps_the_license_field_platformio_validates(self) -> None:
        manifest = json.loads(LIBRARY_JSON.read_text(encoding="utf-8"))
        license_value = manifest.get("license")
        self.assertIsInstance(license_value, str)
        self.assertTrue(license_value)


if __name__ == "__main__":
    unittest.main()
