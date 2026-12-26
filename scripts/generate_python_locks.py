#!/usr/bin/env python3
"""Regenerate, verify, and report on reviewed SHA-256 Python tool lock files."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import shlex
import shutil
import subprocess  # nosec B404
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
from typing import Final

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
LOCK_ROOT: Final = REPO_ROOT / "requirements" / "python"
EXACT_REQUIREMENT = re.compile(
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;]+)"
)
HASH_LINE = re.compile(r"\s+--hash=sha256:(?P<digest>[0-9a-f]{64})(?: \\)?$")
# Renovate only recognises a compile command on a "#    <command>" line that
# follows at least one other comment line in the lock header.
HEADER_COMMAND = re.compile(r"^# {4}(?P<command>\S+)(?: (?P<arguments>.*))?$")
UNSAFE_TOKENS = ("://", "--index-url", "--extra-index-url", "--trusted-host", "@")
UV_PROGRAM: Final = "uv"
PYTHON_VERSION_311: Final = "--python-version=3.11"

# Extra `uv pip compile` options per lock group. `--generate-hashes` and the
# output/input paths are always added by compile_argv(). Renovate re-runs the
# command recorded in each .txt header during an update, so verify() requires
# the recorded command to match this table exactly.
COMPILE_ARGS: Final[dict[str, tuple[str, ...]]] = {
    "ci-quality": ("--python-version=3.12",),
    "ci-test": (PYTHON_VERSION_311,),
    "consistency": (PYTHON_VERSION_311,),
    "hil-build": (PYTHON_VERSION_311,),
    "hil-i2c": (PYTHON_VERSION_311,),
    "hil-spi": (PYTHON_VERSION_311,),
    # PlatformIO's web/server closure stays out of the command-scoped
    # environment; uv resolves it but must not emit it (see
    # docs/security/supply-chain.md for the reason).
    "platformio": (
        "--python-version=3.12",
        "--no-emit-package=starlette",
        "--no-emit-package=uvicorn",
        "--no-emit-package=wsproto",
        "--no-emit-package=anyio",
        "--no-emit-package=h11",
        "--no-emit-package=typing-extensions",
    ),
    "release": (PYTHON_VERSION_311,),
}


class LockError(RuntimeError):
    """Raised when a lock input or output violates the repository policy."""


# `--verify-hashes` runs in a required CI job, so one dropped connection or one
# 503 from pypi.org must not fail it: transient lookup failures are retried a
# bounded number of times with short pauses. Non-transient HTTP errors such as
# 404 still fail at once.
PYPI_ATTEMPTS: Final = 4
PYPI_BACKOFF_SECONDS: Final = (1.0, 2.0, 4.0)
PYPI_MAX_RETRY_AFTER: Final = 30.0


@dataclass(frozen=True, order=True)
class Requirement:
    name: str
    version: str

    @property
    def normalized_name(self) -> str:
        return re.sub(r"[-_.]+", "-", self.name).lower()

    @property
    def line(self) -> str:
        return f"{self.normalized_name}=={self.version}"


@dataclass(frozen=True)
class LockedRequirement:
    version: str
    hashes: tuple[str, ...]
    via: tuple[str, ...]


def lock_pairs() -> list[tuple[Path, Path]]:
    inputs = sorted(LOCK_ROOT.glob("*.in"))
    if not inputs:
        raise LockError(f"no lock inputs found below {LOCK_ROOT}")
    return [(path, path.with_suffix(".txt")) for path in inputs]


def parse_input(path: Path) -> list[Requirement]:
    requirements: list[Requirement] = []
    seen: set[str] = set()
    previous = ""
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if any(token in line for token in UNSAFE_TOKENS) or any(
            operator in line for operator in (">=", "<=", "~=", "!=", "===", "<", ">")
        ):
            raise LockError(
                f"{path}:{number}: requirement must be one exact public version"
            )
        match = EXACT_REQUIREMENT.fullmatch(line)
        if match is None:
            raise LockError(
                f"{path}:{number}: unsupported requirement syntax: {line!r}"
            )
        requirement = Requirement(match.group("name"), match.group("version"))
        if requirement.normalized_name in seen:
            raise LockError(
                f"{path}:{number}: duplicate package {requirement.normalized_name}"
            )
        if requirement.normalized_name < previous:
            raise LockError(
                f"{path}:{number}: inputs must be sorted by normalized package name"
            )
        previous = requirement.normalized_name
        seen.add(requirement.normalized_name)
        requirements.append(requirement)
    if not requirements:
        raise LockError(f"{path}: lock input is empty")
    return requirements


def retryable_status(code: int) -> bool:
    """Return whether one HTTP status is transient enough to be retried."""
    return code == 429 or 500 <= code < 600


def retry_pause(attempt: int, error: urllib.error.HTTPError | None) -> float:
    """Return the pause before the next attempt.

    A numeric Retry-After header wins but is capped at PYPI_MAX_RETRY_AFTER
    seconds; anything else falls back to the attempt's backoff pause.
    """
    if error is not None and error.headers is not None:
        header = error.headers.get("Retry-After")
        if header is not None:
            try:
                seconds = float(header.strip())
            except ValueError:
                seconds = -1.0
            if seconds >= 0:
                return min(seconds, PYPI_MAX_RETRY_AFTER)
    return PYPI_BACKOFF_SECONDS[min(attempt, len(PYPI_BACKOFF_SECONDS) - 1)]


def _pypi_metadata_error(context: str, error: Exception) -> LockError:
    return LockError(f"cannot read PyPI metadata for {context}: {error}")


def _fetch_pypi_payload(
    request: urllib.request.Request, context: str
) -> dict[str, object]:
    """Fetch and parse one PyPI JSON response."""
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise LockError(f"PyPI metadata for {context} is not a JSON object")
    return payload


def pypi_json(url: str, context: str) -> dict[str, object]:
    """Fetch one PyPI JSON document, retrying transient network failures.

    Connection errors, timeouts, interrupted or incomplete response bodies
    (including http.client.HTTPException such as IncompleteRead), HTTP 429
    and HTTP 5xx are retried up to PYPI_ATTEMPTS times with short pauses.
    Other HTTP errors such as 404 fail at once. After the last attempt the
    failure is raised as LockError with the context and the last error, so a
    failed lookup can never count as verified.
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": "adxl355-lock-generator/1"}
    )
    last_error: Exception | None = None
    delay = 0.0
    for attempt in range(PYPI_ATTEMPTS):
        if attempt:
            time.sleep(delay)
        http_error: urllib.error.HTTPError | None = None
        try:
            return _fetch_pypi_payload(request, context)
        except urllib.error.HTTPError as error:
            if not retryable_status(error.code):
                raise _pypi_metadata_error(context, error) from error
            http_error = error
            last_error = error
        except (OSError, http.client.HTTPException) as error:
            last_error = error
        except json.JSONDecodeError as error:
            raise _pypi_metadata_error(context, error) from error
        delay = retry_pause(attempt, http_error)
    raise _pypi_metadata_error(context, last_error) from last_error


def release_hashes(requirement: Requirement) -> list[str]:
    """Return all public PyPI SHA-256 digests for one exact version.

    Yanked files remain valid authenticated artifacts for the exact version
    already reviewed, so their digests are included.
    """
    package = urllib.parse.quote(requirement.normalized_name, safe="")
    version = urllib.parse.quote(requirement.version, safe="")
    url = f"https://pypi.org/pypi/{package}/{version}/json"
    payload = pypi_json(url, requirement.line)
    files = payload.get("urls")
    if not isinstance(files, list):
        raise LockError(f"PyPI metadata has no release files for {requirement.line}")
    hashes = sorted(
        {
            str(digest)
            for entry in files
            if isinstance(entry, dict)
            and isinstance((digests := entry.get("digests")), dict)
            and (digest := digests.get("sha256"))
        }
    )
    if not hashes or any(
        re.fullmatch(r"[0-9a-f]{64}", digest) is None for digest in hashes
    ):
        raise LockError(
            f"PyPI metadata has no valid SHA-256 files for {requirement.line}"
        )
    return hashes


def verify_hashes(
    lookup: Callable[[Requirement], list[str]] = release_hashes,
) -> None:
    """Require every locked hash to belong to the exact PyPI release version.

    Extra files added to a release (or yanked files) are permitted; locked
    digests that do not match any file of that version are rejected.
    """
    cache: dict[tuple[str, str], list[str]] = {}
    checked = 0
    for _source, lock in lock_pairs():
        for name, (version, hashes) in parse_lock(lock).items():
            key = (name, version)
            allowed = cache.get(key)
            if allowed is None:
                allowed = lookup(Requirement(name, version))
                cache[key] = allowed
            if not allowed or any(
                re.fullmatch(r"[0-9a-f]{64}", digest) is None for digest in allowed
            ):
                raise LockError(
                    f"{lock}: PyPI has no valid SHA-256 files for {name}=={version}"
                )
            unknown = sorted(set(hashes) - set(allowed))
            if unknown:
                raise LockError(
                    f"{lock}: {name}=={version} hashes do not match the "
                    f"public PyPI release files (unknown={unknown})"
                )
            checked += 1
    print(
        f"verified {checked} locked hash sets against PyPI "
        f"({len(cache)} unique packages)"
    )


def latest_release(requirement: Requirement) -> str:
    """Return the public PyPI release currently advertised for one package."""
    package = urllib.parse.quote(requirement.normalized_name, safe="")
    payload = pypi_json(
        f"https://pypi.org/pypi/{package}/json",
        requirement.normalized_name,
    )
    info = payload.get("info")
    if not isinstance(info, dict):
        raise LockError(
            f"PyPI metadata has no info object for {requirement.normalized_name}"
        )
    version = info.get("version")
    if not isinstance(version, str) or not version.strip():
        raise LockError(
            f"PyPI metadata has no latest version for {requirement.normalized_name}"
        )
    return version.strip()


def latest_report(
    lookup: Callable[[Requirement], str] = latest_release,
) -> dict[str, object]:
    """Build a read-only report; never rewrite reviewed manifests automatically."""
    cache: dict[str, str] = {}
    entries: list[dict[str, str]] = []
    for source, _lock in lock_pairs():
        for requirement in parse_input(source):
            latest = cache.get(requirement.normalized_name)
            if latest is None:
                latest = lookup(requirement)
                cache[requirement.normalized_name] = latest
            if latest == requirement.version:
                continue
            entries.append(
                {
                    "group": source.stem,
                    "package": requirement.normalized_name,
                    "current": requirement.version,
                    "latest": latest,
                }
            )
    entries.sort(key=lambda item: (item["package"], item["group"], item["current"]))
    return {
        "status": "outdated" if entries else "up-to-date",
        "outdated": entries,
        "packages_checked": len(cache),
        "groups_checked": len(lock_pairs()),
    }


def compile_arguments(source: Path) -> list[str]:
    """Return the configured uv pip compile arguments for one lock group."""
    stem = source.stem
    options = COMPILE_ARGS.get(stem)
    if options is None:
        raise LockError(f"no uv pip compile options recorded for {source.name}")
    canonical_source = LOCK_ROOT / f"{stem}.in"
    canonical_lock = canonical_source.with_suffix(".txt")
    try:
        source_name = canonical_source.relative_to(REPO_ROOT).as_posix()
        lock_name = canonical_lock.relative_to(REPO_ROOT).as_posix()
    except ValueError as error:
        raise LockError(f"{source}: lock input is outside the repository") from error
    return [
        "pip",
        "compile",
        "--generate-hashes",
        *options,
        f"--output-file={lock_name}",
        source_name,
    ]


def compile_argv(source: Path) -> list[str]:
    """Return the configured `uv pip compile` command for one lock group."""
    return [UV_PROGRAM, *compile_arguments(source)]


def uv_executable() -> str:
    """Resolve the fixed uv executable from PATH."""
    executable = shutil.which(UV_PROGRAM)
    if executable is None:
        raise LockError(
            "uv is required to regenerate locks: https://docs.astral.sh/uv/"
        )
    return executable


def recorded_command(lock: Path) -> list[str]:
    """Read the compile command recorded in a lock header (as Renovate does)."""
    lines = lock.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if not line.startswith("#"):
            break
        if index == 0:
            continue
        match = HEADER_COMMAND.match(line)
        if match is None:
            continue
        argv = [match.group("command")]
        arguments = match.group("arguments")
        if arguments:
            argv.extend(shlex.split(arguments))
        return argv
    raise LockError(f"{lock}: no recorded uv pip compile command in the header")


def verify_header(source: Path, lock: Path) -> None:
    expected = compile_argv(source)
    actual = recorded_command(lock)
    if actual != expected:
        raise LockError(
            f"{lock}: recorded command {actual} does not match expected {expected}"
        )


PACKAGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def comment_body(line: str) -> str | None:
    """Return the text after a comment marker, or None for a non-comment."""
    stripped = line.strip()
    if not stripped.startswith("#"):
        return None
    body = stripped[1:]
    if not body or not body[0].isspace():
        return None
    return body.strip()


def parse_lock_header(path: Path, number: int, line: str) -> Requirement:
    """Parse one locked package header line."""
    if any(token in line for token in UNSAFE_TOKENS):
        raise LockError(f"{path}:{number}: unsafe lock directive")
    if not line.endswith("\\"):
        raise LockError(f"{path}:{number}: package line must continue to hashes")
    requirement_line = line[:-1].strip()
    match = EXACT_REQUIREMENT.fullmatch(requirement_line)
    if match is None:
        raise LockError(f"{path}:{number}: invalid locked requirement")
    return Requirement(match.group("name"), match.group("version"))


def parse_lock_hashes(
    path: Path, lines: list[str], index: int, requirement: Requirement
) -> tuple[tuple[str, ...], int]:
    """Parse the sorted SHA-256 hash block of one locked package."""
    hashes: list[str] = []
    while index < len(lines):
        match = HASH_LINE.fullmatch(lines[index])
        if match is None:
            break
        hashes.append(match.group("digest"))
        index += 1
    if not hashes:
        raise LockError(
            f"{path}:{index}: {requirement.normalized_name} has no SHA-256 hashes"
        )
    if hashes != sorted(set(hashes)):
        raise LockError(
            f"{path}:{index}: {requirement.normalized_name} hashes are not sorted/unique"
        )
    return tuple(hashes), index


def parse_lock_via(lines: list[str], index: int) -> tuple[tuple[str, ...], int]:
    """Parse the `# via` provenance comment block of one locked package."""
    via: list[str] = []
    while index < len(lines):
        content = comment_body(lines[index])
        if content is None or not content:
            break
        parts = content.split(None, 1)
        if parts[0] != "via":
            break
        index += 1
        if len(parts) == 2:
            via.append(parts[1].strip())
            continue
        while index < len(lines):
            entry = comment_body(lines[index])
            if entry is None or not entry:
                break
            via.append(entry)
            index += 1
        break
    return tuple(via), index


def parse_lock_entries(path: Path) -> dict[str, LockedRequirement]:
    if not path.is_file():
        raise LockError(f"missing generated lock: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    packages: dict[str, LockedRequirement] = {}
    index = 0
    previous = ""
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line or line.startswith("#"):
            continue
        requirement = parse_lock_header(path, index, line)
        if requirement.normalized_name < previous:
            raise LockError(f"{path}:{index}: packages are not sorted")
        previous = requirement.normalized_name
        hashes, index = parse_lock_hashes(path, lines, index, requirement)
        if requirement.normalized_name in packages:
            raise LockError(
                f"{path}:{index}: duplicate package {requirement.normalized_name}"
            )
        via, index = parse_lock_via(lines, index)
        packages[requirement.normalized_name] = LockedRequirement(
            requirement.version,
            hashes,
            via,
        )
    if not packages:
        raise LockError(f"{path}: generated lock is empty")
    return packages


def parse_lock(path: Path) -> dict[str, tuple[str, tuple[str, ...]]]:
    return {
        name: (entry.version, entry.hashes)
        for name, entry in parse_lock_entries(path).items()
    }


def verify_pair(source: Path, lock: Path) -> None:
    expected = {item.normalized_name: item.version for item in parse_input(source)}
    locked = parse_lock_entries(lock)
    missing = sorted(expected.keys() - locked.keys())
    changed = sorted(
        name
        for name in expected.keys() & locked.keys()
        if expected[name] != locked[name].version
    )
    if missing or changed:
        raise LockError(
            f"{lock}: does not match {source.name}; missing={missing}, changed={changed}"
        )
    for name in sorted(locked.keys() - expected.keys()):
        entry = locked[name]
        parents = [via for via in entry.via if PACKAGE_NAME.fullmatch(via)]
        if not parents:
            raise LockError(
                f"{lock}: {name}=={entry.version} is not declared in {source.name} "
                "and its '# via' comment names no resolver package"
            )
    verify_header(source, lock)


def generate() -> None:
    executable = uv_executable()
    for source, lock in lock_pairs():
        arguments = compile_arguments(source)
        # Fixed uv executable, literal program name, and list arguments: no shell.
        try:
            result = subprocess.run(  # nosec B603 B607
                ["uv", *arguments],
                executable=executable,
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as error:
            raise LockError(
                "uv is required to regenerate locks: https://docs.astral.sh/uv/"
            ) from error
        if result.returncode != 0:
            raise LockError(
                f"{lock.name}: uv pip compile failed: {result.stderr.strip()}"
            )
        print(f"compiled {lock.relative_to(REPO_ROOT)}")
    verify()
    verify_hashes()


def verify() -> None:
    stems = {path.stem for path in LOCK_ROOT.glob("*.in")}
    missing = sorted(stems - COMPILE_ARGS.keys())
    extra = sorted(COMPILE_ARGS.keys() - stems)
    if missing or extra:
        raise LockError(
            f"uv pip compile options do not match lock inputs; missing={missing}, extra={extra}"
        )
    for source, lock in lock_pairs():
        verify_pair(source, lock)
    orphaned = sorted(
        path for path in LOCK_ROOT.glob("*.txt") if not path.with_suffix(".in").exists()
    )
    if orphaned:
        raise LockError(f"orphaned generated locks: {[path.name for path in orphaned]}")
    print(f"verified {len(lock_pairs())} Python hash locks")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--verify",
        action="store_true",
        help="verify committed locks without uv or network access",
    )
    mode.add_argument(
        "--verify-hashes",
        action="store_true",
        help="verify committed lock hashes against public PyPI release files "
        "(network access required)",
    )
    mode.add_argument(
        "--check-latest",
        action="store_true",
        help="report newer public PyPI versions without changing files",
    )
    parser.add_argument(
        "--fail-on-outdated",
        action="store_true",
        help="with --check-latest, return nonzero when updates are reported",
    )
    args = parser.parse_args(argv)
    if args.fail_on_outdated and not args.check_latest:
        parser.error("--fail-on-outdated requires --check-latest")
    try:
        if args.verify:
            verify()
        elif args.verify_hashes:
            verify()
            verify_hashes()
        elif args.check_latest:
            report = latest_report()
            print(json.dumps(report, indent=2, sort_keys=True))
            if args.fail_on_outdated and report["status"] == "outdated":
                return 1
        else:
            generate()
    except LockError as error:
        print(f"Python lock error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
