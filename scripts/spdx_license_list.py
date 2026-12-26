#!/usr/bin/env python3
"""Provide the SPDX license list that PlatformIO validates manifests against.

PlatformIO Core downloads
``https://raw.githubusercontent.com/spdx/license-list-data/v<version>/json/licenses.json``
(``ManifestSchema.load_spdx_licenses``) every time it validates the
``license`` field of a manifest. GitHub rate-limits that address per host,
so a shared CI runner can be refused for longer than any retry window.

This helper keeps the validation on the real SPDX list without contacting
that address:

* ``fetch`` reads the SPDX list version from the installed PlatformIO
  source, downloads the very same file for that version through the GitHub
  API with the job token, and refuses anything that is not a non-empty
  SPDX license list;
* ``serve`` answers the exact URL PlatformIO requests from a local proxy
  whose certificate chains to a throwaway CA written next to the list, so
  TLS verification stays on and the real host is never contacted.

A PlatformIO update that asks for another SPDX list version is followed
automatically because the version comes from the installed source. Any
shape this script does not understand fails loudly instead of guessing.
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
import re
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

FETCH_TIMEOUT_SECONDS = 30
HEADER_TIMEOUT_SECONDS = 30
IDLE_TIMEOUT_SECONDS = 60
MAX_HEADER_BYTES = 65536


class ArrangementError(RuntimeError):
    """The SPDX list could not be provided; never treat this as success."""


@dataclass(frozen=True)
class SpdxTarget:
    """The exact URLs PlatformIO uses for one SPDX list version."""

    version: str
    host: str
    repository: str
    file_path: str

    @property
    def request_path(self) -> str:
        return f"/{self.repository}/v{self.version}/{self.file_path}"

    @property
    def raw_url(self) -> str:
        return f"https://{self.host}{self.request_path}"

    @property
    def api_url(self) -> str:
        return (
            f"https://api.github.com/repos/{self.repository}"
            f"/contents/{self.file_path}?ref=v{self.version}"
        )


def derive_target(schema_source: str) -> SpdxTarget:
    """Read the SPDX list URL out of PlatformIO's ``load_spdx_licenses``."""
    marker = "def load_spdx_licenses"
    if marker not in schema_source:
        raise ArrangementError(
            "the PlatformIO manifest schema no longer defines load_spdx_licenses"
        )
    body = schema_source.split(marker, 1)[1]
    end = re.search(r"\n    (?:@|def )|\nclass ", body)
    if end:
        body = body[: end.start()]
    version_match = re.search(r'version\s*=\s*"([^"]+)"', body)
    if not version_match:
        raise ArrangementError(
            "the SPDX list version could not be read from load_spdx_licenses"
        )
    version = version_match.group(1)
    if not re.fullmatch(r"\d+(?:\.\d+)*", version):
        raise ArrangementError(
            f"unexpected SPDX list version format: {version!r}"
        )
    host_match = re.search(
        r'"https://([A-Za-z0-9.-]+)/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/"', body
    )
    if not host_match:
        raise ArrangementError(
            "the raw SPDX list URL could not be read from load_spdx_licenses"
        )
    path_match = re.search(r'f"v\{version\}/([^"]+)"', body)
    if not path_match:
        raise ArrangementError(
            "the SPDX list file path could not be read from load_spdx_licenses"
        )
    return SpdxTarget(
        version=version,
        host=host_match.group(1),
        repository=host_match.group(2),
        file_path=path_match.group(1),
    )


def validate_license_list(payload: bytes) -> dict[str, Any]:
    """Require a real, non-empty SPDX license list; never accept less."""
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise ArrangementError(f"the SPDX license list is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ArrangementError("the SPDX license list is not a JSON object")
    list_version = data.get("licenseListVersion")
    if not isinstance(list_version, str) or not list_version.strip():
        raise ArrangementError("the SPDX license list has no licenseListVersion")
    licenses = data.get("licenses")
    if not isinstance(licenses, list) or not licenses:
        raise ArrangementError("the SPDX license list contains no licenses")
    for entry in licenses:
        if not isinstance(entry, dict):
            raise ArrangementError("the SPDX license list has a malformed entry")
        license_id = entry.get("licenseId")
        if not isinstance(license_id, str) or not license_id:
            raise ArrangementError(
                "the SPDX license list has an entry without a licenseId"
            )
    return data


def _http_get(url: str, headers: dict[str, str]) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(512).decode("utf-8", "replace").strip()
        except OSError:
            pass
        raise ArrangementError(f"GET {url} failed with HTTP {exc.code}: {detail}") from exc


def _json_object(payload: bytes, url: str) -> dict[str, Any]:
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise ArrangementError(f"{url} did not return JSON") from exc
    if not isinstance(data, dict):
        raise ArrangementError(f"{url} did not return a JSON object")
    message = data.get("message")
    if isinstance(message, str) and message:
        raise ArrangementError(f"{url}: {message}")
    return data


def _decode_content(data: dict[str, Any], url: str) -> bytes | None:
    if (
        data.get("encoding") == "base64"
        and isinstance(data.get("content"), str)
        and data["content"]
    ):
        return base64.b64decode(data["content"])
    # The contents API omits content above 1 MB; the blob API does not.
    return None


def fetch_license_list(
    target: SpdxTarget,
    auth_value: str | None,
    http_get: Callable[[str, dict[str, str]], bytes] | None = None,
) -> bytes:
    """Fetch ``target``'s file through the GitHub API and validate it."""
    get = http_get if http_get is not None else _http_get
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "adxl355-spdx-license-list",
    }
    if auth_value:
        headers["Authorization"] = f"Bearer {auth_value}"
    data = _json_object(get(target.api_url, headers), target.api_url)
    payload = _decode_content(data, target.api_url)
    if payload is None:
        blob_url = data.get("git_url")
        if not isinstance(blob_url, str) or not blob_url:
            raise ArrangementError(
                f"{target.api_url} returned no file content and no blob URL"
            )
        blob = _json_object(get(blob_url, headers), blob_url)
        payload = _decode_content(blob, blob_url)
        if payload is None:
            raise ArrangementError(f"{blob_url} returned no file content")
    validate_license_list(payload)
    return payload


def load_license_list(path: Path) -> bytes:
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise ArrangementError(
            f"the fetched SPDX license list is missing at {path}: {exc}"
        ) from exc
    validate_license_list(payload)
    return payload


def _installed_schema_source() -> str:
    try:
        spec = importlib.util.find_spec("platformio.package.manifest.schema")
    except ModuleNotFoundError as exc:
        raise ArrangementError(
            "PlatformIO Core is not installed; cannot derive the SPDX list version"
        ) from exc
    if spec is None or not spec.origin:
        raise ArrangementError(
            "the PlatformIO manifest schema module could not be located"
        )
    return Path(spec.origin).read_text(encoding="utf-8")


def _default_ca_bundle() -> Path | None:
    try:
        import certifi  # type: ignore[import-not-found]
    except ImportError:
        certifi = None  # type: ignore[assignment]
    if certifi is not None:
        candidate = Path(certifi.where())
        if candidate.is_file():
            return candidate
    system = Path("/etc/ssl/certs/ca-certificates.crt")
    if system.is_file():
        return system
    return None


def ensure_certificates(work_dir: Path, host: str) -> None:
    """Mint a throwaway CA and a leaf certificate for the mirror host."""
    ca_key = work_dir / "ca.key"
    ca_cert = work_dir / "ca.pem"
    leaf_key = work_dir / "leaf.key"
    leaf_csr = work_dir / "leaf.csr"
    leaf_cert = work_dir / "leaf.pem"
    if all(path.is_file() for path in (ca_key, ca_cert, leaf_key, leaf_cert)):
        return
    openssl = shutil.which("openssl")
    if not openssl:
        raise ArrangementError("openssl is required to mint the mirror certificate")
    commands = [
        [
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3",
            "-subj", "/CN=local SPDX license mirror",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,digitalSignature,keyCertSign,cRLSign",
            "-keyout", str(ca_key), "-out", str(ca_cert),
        ],
        [
            openssl, "req", "-newkey", "rsa:2048", "-nodes",
            "-subj", f"/CN={host}",
            "-addext", f"subjectAltName=DNS:{host}",
            "-keyout", str(leaf_key), "-out", str(leaf_csr),
        ],
        [
            openssl, "x509", "-req", "-copy_extensions", "copy",
            "-in", str(leaf_csr), "-CA", str(ca_cert), "-CAkey", str(ca_key),
            "-CAcreateserial", "-days", "3", "-out", str(leaf_cert),
        ],
    ]
    for command in commands:
        result = subprocess.run(
            command, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise ArrangementError(
                f"openssl failed to mint the mirror certificate: "
                f"{result.stderr.strip()}"
            )
    leaf_csr.unlink(missing_ok=True)


def build_ca_bundle(work_dir: Path) -> Path:
    """Trust the mirror CA alongside the normal public CA set."""
    bundle = work_dir / "ca-bundle.pem"
    with bundle.open("wb") as handle:
        handle.write((work_dir / "ca.pem").read_bytes())
        default = _default_ca_bundle()
        if default is not None:
            handle.write(b"\n" + default.read_bytes())
    return bundle


def _read_head(connection: socket.socket | ssl.SSLSocket) -> bytes:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = connection.recv(4096)
        if not chunk:
            raise ConnectionError("peer closed before the header block ended")
        data += chunk
        if len(data) > MAX_HEADER_BYTES:
            raise ConnectionError("header block larger than 64 KiB")
    return data.split(b"\r\n\r\n", 1)[0]


def _send_response(
    connection: socket.socket | ssl.SSLSocket,
    status: str,
    body: bytes,
    content_type: str = "text/plain; charset=utf-8",
) -> None:
    head = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    )
    connection.sendall(head.encode("latin-1") + body)


def _pump(source: socket.socket, sink: socket.socket) -> None:
    while True:
        try:
            chunk = source.recv(65536)
        except OSError:
            break
        if not chunk:
            break
        try:
            sink.sendall(chunk)
        except OSError:
            break
    try:
        sink.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class _MirrorTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[socketserver.BaseRequestHandler],
        *,
        spdx_target: SpdxTarget,
        payload: bytes,
        ssl_context: ssl.SSLContext,
    ) -> None:
        super().__init__(server_address, handler_class)
        self.spdx_target = spdx_target
        self.payload = payload
        self.ssl_context = ssl_context


class _MirrorHandler(socketserver.BaseRequestHandler):
    """Answer the SPDX host locally and tunnel every other CONNECT host."""

    def handle(self) -> None:
        connection = self.request
        server = cast_server(self.server)
        try:
            connection.settimeout(HEADER_TIMEOUT_SECONDS)
            head = _read_head(connection)
            parts = head.split(b"\r\n", 1)[0].decode("latin-1").split()
            if len(parts) < 2 or parts[0] != "CONNECT":
                _send_response(connection, "501 Not Implemented", b"CONNECT only\n")
                return
            authority = parts[1]
            host, _, port_text = authority.rpartition(":")
            if host != server.spdx_target.host:
                _send_response(connection, "200 Connection Established", b"")
                self._forward(connection, host, int(port_text))
                return
            # Serve the SPDX list locally; the real host is never dialed.
            connection.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            tls = server.ssl_context.wrap_socket(connection, server_side=True)
            with tls:
                tls.settimeout(HEADER_TIMEOUT_SECONDS)
                inner_parts = _read_head(tls).split(b"\r\n", 1)[0].decode(
                    "latin-1"
                ).split()
                path = inner_parts[1] if len(inner_parts) >= 2 else ""
                if path != server.spdx_target.request_path:
                    _send_response(
                        tls,
                        "404 Not Found",
                        b"the mirror serves only the SPDX license list\n",
                    )
                    return
                _send_response(
                    tls, "200 OK", server.payload, "application/json"
                )
        except (OSError, ssl.SSLError, ValueError, ConnectionError):
            # A client that rejects the certificate or goes away surfaces
            # as its own failed request; the pack step retries and fails.
            return

    @staticmethod
    def _forward(client: socket.socket, host: str, port: int) -> None:
        upstream = socket.create_connection((host, port), timeout=30)
        with upstream:
            upstream.settimeout(IDLE_TIMEOUT_SECONDS)
            client.settimeout(IDLE_TIMEOUT_SECONDS)
            threads = [
                threading.Thread(target=_pump, args=(src, dst), daemon=True)
                for src, dst in ((client, upstream), (upstream, client))
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=IDLE_TIMEOUT_SECONDS + 10)


def cast_server(
    server: socketserver.BaseServer,
) -> _MirrorTCPServer:
    if not isinstance(server, _MirrorTCPServer):
        raise ArrangementError("unexpected request handler server")
    return server


class MirrorServer:
    """A running mirror with its bound loopback port."""

    def __init__(self, server: _MirrorTCPServer) -> None:
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, daemon=True, name="spdx-license-mirror"
        )
        self.port = int(server.server_address[1])
        self._thread.start()

    def wait(self) -> None:
        self._thread.join()

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def start_mirror(target: SpdxTarget, payload: bytes, work_dir: Path) -> MirrorServer:
    """Serve ``payload`` at ``target``'s URL on 127.0.0.1 with TLS."""
    validate_license_list(payload)
    work_dir.mkdir(parents=True, exist_ok=True)
    ensure_certificates(work_dir, target.host)
    build_ca_bundle(work_dir)
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    ssl_context.load_cert_chain(
        str(work_dir / "leaf.pem"), str(work_dir / "leaf.key")
    )
    server = _MirrorTCPServer(
        ("127.0.0.1", 0),
        _MirrorHandler,
        spdx_target=target,
        payload=payload,
        ssl_context=ssl_context,
    )
    return MirrorServer(server)


def _cmd_fetch(args: argparse.Namespace) -> None:
    target = derive_target(_installed_schema_source())
    auth_value = os.environ.get("GITHUB_TOKEN") or None
    payload = fetch_license_list(target, auth_value)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    data = validate_license_list(payload)
    print(
        f"spdx license list: fetched {data['licenseListVersion']} with "
        f"{len(data['licenses'])} licenses for PlatformIO v{target.version} "
        f"from {target.api_url} into {args.output}"
    )


def _cmd_serve(args: argparse.Namespace) -> None:
    target = derive_target(_installed_schema_source())
    payload = load_license_list(args.list_file)
    server = start_mirror(target, payload, args.work_dir)
    port_file = args.work_dir / "port"
    port_file.write_text(str(server.port), encoding="utf-8")
    print(
        f"spdx license list: mirroring {target.raw_url} from {args.list_file} "
        f"on 127.0.0.1:{server.port}",
        flush=True,
    )
    try:
        server.wait()
    finally:
        server.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    fetch_parser = subparsers.add_parser(
        "fetch", help="fetch the SPDX list for the installed PlatformIO"
    )
    fetch_parser.add_argument("--output", required=True, type=Path)
    serve_parser = subparsers.add_parser(
        "serve", help="serve the fetched list to PlatformIO on loopback"
    )
    serve_parser.add_argument("--list", dest="list_file", required=True, type=Path)
    serve_parser.add_argument("--work-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            _cmd_fetch(args)
        else:
            _cmd_serve(args)
    except (ArrangementError, OSError) as exc:
        print(f"spdx license list: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
