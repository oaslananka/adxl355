"""Shared policy checks for workflow and manifest version assertions.

The tests used to compare workflow and manifest values with exact
version literals, so every reviewed dependency update failed the suite
even when the real builds were green. The helpers below encode the rules
behind those literals instead:

* a required job runs on a pinned GitHub-hosted image of the expected
  system and architecture - never a ``-latest`` alias, an expression, or
  a self-hosted label list;
* every workflow pins one and the same Go version, and that version is
  never older than the ``go`` directive of any module in the repository;
* the ``go-oldest`` job of ci.yml tests exactly the ``go`` directive of
  ``go/go.mod`` through ``go-version-file`` instead of a literal a
  dependency bot could raise, and the ``Tests`` gate needs that job;
* every action reference is pinned to a full commit, and reviewed action
  pins carry one shared semver annotation that is not below the reviewed
  minimum;
* reviewed or security-patched dependency pins are compared as minimums,
  so a newer reviewed pin passes without a test edit.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")

# The ci.yml job that tests the oldest supported Go toolchain and the
# ci.yml job that aggregates every required result.
OLDEST_GO_JOB = "go-oldest"
GATE_JOB = "tests"

# Reviewed minimum GitHub-hosted runner images. A dependency update may
# move a job to a newer pinned image, but never below these floors.
UBUNTU_IMAGE_MINIMUM = (24, 4)
MACOS_IMAGE_MINIMUM = (15,)
WINDOWS_IMAGE_MINIMUM = (2025,)

# Reviewed minimums for the exact optional native transport pins in
# node/package.json: minor and patch updates pass, downgrades do not.
OPTIONAL_TRANSPORT_MINIMUMS = {
    "i2c-bus": (5, 2, 3),
    "spi-device": (3, 1, 2),
}

# Generated or vendored trees that must never be scanned for go.mod files.
GENERATED_PARTS = {".git", "artifacts", "build", "dist", "node_modules", "target"}

_RUNNER_LABELS = {
    "ubuntu": re.compile(r"ubuntu-(?P<version>\d{2}\.\d{2})(?P<arch>-arm)?"),
    "macos": re.compile(r"macos-(?P<version>\d+)"),
    "windows": re.compile(r"windows-(?P<version>\d+)"),
}

# Architectures a reviewed runner declaration may name. ``macos-NN``
# and ``windows-NNNN`` image labels do not carry an architecture
# suffix, so their declared architecture is accepted from this set
# instead of being derived from the label.
RUNNER_ARCHITECTURES = ("x64", "arm64")


def _message(location: str, detail: str) -> str:
    return f"{location}: {detail}" if location else detail


def version_tuple(value: str) -> tuple[int, ...]:
    """Parse ``1.2.3`` or ``v1.2.3`` into ``(1, 2, 3)``."""
    text = value.strip()
    if text.startswith("v"):
        text = text[1:]
    parts = text.split(".")
    if not parts or not all(part.isdigit() for part in parts):
        raise ValueError(f"not a dotted numeric version: {value!r}")
    return tuple(int(part) for part in parts)


def _at_least(actual: tuple[int, ...], minimum: tuple[int, ...]) -> bool:
    width = max(len(actual), len(minimum))
    padded_actual = actual + (0,) * (width - len(actual))
    padded_minimum = minimum + (0,) * (width - len(minimum))
    return padded_actual >= padded_minimum


def _floor_text(minimum: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in minimum)


def assert_version_at_least(
    test: unittest.TestCase,
    value: str,
    minimum: tuple[int, ...],
    *,
    location: str = "",
) -> None:
    """Assert ``value`` is a pinned numeric version not below ``minimum``."""
    try:
        actual = version_tuple(value)
    except ValueError:
        test.fail(
            _message(
                location,
                f"{value!r} is not a pinned numeric version; "
                f"expected at least {_floor_text(minimum)}",
            )
        )
        return
    if not _at_least(actual, minimum):
        test.fail(
            _message(
                location,
                f"{value} is below the reviewed minimum {_floor_text(minimum)}",
            )
        )


def python_pin(text: str, package: str) -> str | None:
    """Return the exact ``package==X.Y.Z`` pin recorded in ``text``."""
    match = re.search(rf"(?<![\w.-]){re.escape(package)}==(\d+(?:\.\d+)+)", text)
    return match.group(1) if match else None


def go_module_pin(text: str, module: str) -> str | None:
    """Return the exact ``module vX.Y.Z`` pin recorded in ``text``."""
    match = re.search(
        rf"(?<![\w/-]){re.escape(module)}[ \t]+v(\d+(?:\.\d+)+)", text
    )
    return match.group(1) if match else None


def assert_python_pin_at_least(
    test: unittest.TestCase,
    text: str,
    package: str,
    minimum: tuple[int, ...],
    *,
    location: str = "",
) -> str:
    """Assert ``text`` pins ``package`` at an exact version >= ``minimum``."""
    pin = python_pin(text, package)
    if pin is None:
        test.fail(
            _message(location, f"no exact {package}==X.Y.Z pin found; a range is not enough")
        )
        return ""
    assert_version_at_least(test, pin, minimum, location=location)
    return pin


def assert_go_module_pin_at_least(
    test: unittest.TestCase,
    text: str,
    module: str,
    minimum: tuple[int, ...],
    *,
    location: str = "",
) -> str:
    """Assert ``text`` pins ``module`` at an exact version >= ``minimum``."""
    pin = go_module_pin(text, module)
    if pin is None:
        test.fail(_message(location, f"no exact {module} vX.Y.Z pin found"))
        return ""
    assert_version_at_least(test, pin, minimum, location=location)
    return pin


def assert_go_directive_at_least(
    test: unittest.TestCase,
    name: str,
    minimum: tuple[int, ...],
) -> None:
    """Assert the ``go`` directive of module ``name`` is not below ``minimum``.

    The directive is a reviewed floor: a dependency bot may raise it
    without a test edit, an older one still fails.
    """
    directives = dict(go_mod_directives())
    directive = directives.get(name)
    if directive is None:
        test.fail(f"{name}: no go directive was found in the repository")
        return
    assert_version_at_least(
        test,
        ".".join(str(part) for part in directive),
        minimum,
        location=name,
    )


def assert_optional_transport_pins(
    test: unittest.TestCase,
    package: dict[str, Any],
    lock: dict[str, Any],
    *,
    location: str = "node/package.json",
) -> None:
    """Assert the optional Linux transport pins of the Node.js package.

    The dependency set is a project decision (exactly ``i2c-bus`` and
    ``spi-device``), each value must be an exact ``X.Y.Z`` pin not below
    the reviewed minimum, and ``package-lock.json`` must agree with
    ``package.json``. A reviewed transport update therefore passes
    without editing either test file.
    """
    optional = package.get("optionalDependencies")
    if not isinstance(optional, dict):
        test.fail(_message(location, "optionalDependencies must be a pin map"))
        return
    test.assertEqual(
        set(optional),
        set(OPTIONAL_TRANSPORT_MINIMUMS),
        _message(location, "optional transport dependency set changed"),
    )
    locked = lock.get("packages", {}).get("", {}).get("optionalDependencies")
    test.assertEqual(
        locked,
        optional,
        _message(location, "package-lock.json disagrees with package.json"),
    )
    for name, minimum in sorted(OPTIONAL_TRANSPORT_MINIMUMS.items()):
        value = optional.get(name)
        if not isinstance(value, str) or re.fullmatch(r"\d+\.\d+\.\d+", value) is None:
            test.fail(
                _message(location, f"{name} must be an exact X.Y.Z pin, got {value!r}")
            )
            continue
        assert_version_at_least(test, value, minimum, location=f"{location} {name}")
        installed = (
            lock.get("packages", {}).get(f"node_modules/{name}", {}).get("version")
        )
        test.assertEqual(
            installed,
            value,
            _message(location, f"package-lock.json entry for {name} disagrees"),
        )


def assert_hosted_runner(
    test: unittest.TestCase,
    label: object,
    *,
    system: str,
    minimum: tuple[int, ...],
    arch: str = "x64",
    location: str = "",
) -> None:
    """Assert ``label`` is a pinned GitHub-hosted image for ``system``.

    The label must be a static image name of the expected system -
    ``ubuntu-NN.NN`` (with the ``-arm`` suffix for arm64 Ubuntu images),
    ``macos-NN``, or ``windows-NNNN`` - so a ``-latest`` alias, a
    ``${{ ... }}`` expression, or a self-hosted label list is rejected.
    ``minimum`` is the reviewed image version that an update must not
    drop below. Ubuntu labels carry the architecture as the ``-arm``
    suffix and it must match ``arch``; ``macos-NN`` and ``windows-NNNN``
    labels carry no architecture, so ``arch`` is accepted from
    ``RUNNER_ARCHITECTURES`` without a suffix check.
    """
    if system not in _RUNNER_LABELS:
        raise ValueError(f"unsupported runner system: {system}")
    if not isinstance(label, str):
        test.fail(
            _message(
                location,
                f"expected one pinned GitHub-hosted {system} runner label, "
                f"got {label!r}",
            )
        )
        return
    match = _RUNNER_LABELS[system].fullmatch(label)
    if match is None:
        test.fail(
            _message(
                location,
                f"{label!r} is not a pinned GitHub-hosted {system} runner image; "
                "'-latest' aliases, expressions, and self-hosted labels are "
                "not allowed",
            )
        )
        return
    if system == "ubuntu":
        suffix = match.group("arch") or ""
        if arch == "arm64" and suffix != "-arm":
            test.fail(
                _message(location, f"{label!r} must be an arm64 Ubuntu image with the -arm suffix")
            )
            return
        if arch == "x64" and suffix == "-arm":
            test.fail(
                _message(location, f"{label!r} must be an x64 Ubuntu image without the -arm suffix")
            )
            return
    elif arch not in RUNNER_ARCHITECTURES:
        test.fail(
            _message(
                location,
                f"{label!r} carries no architecture suffix; {arch!r} is not a "
                f"reviewed architecture ({', '.join(RUNNER_ARCHITECTURES)})",
            )
        )
        return
    assert_version_at_least(test, match.group("version"), minimum, location=location)


def _workflow_go_versions() -> dict[str, list[str]]:
    """Collect the literal ``go-version`` values of every workflow file.

    Keyed by workflow file name. A job that reads its toolchain from a
    ``go-version-file`` contributes no value, so the oldest supported
    version never appears here as a pin to maintain.
    """
    found: dict[str, list[str]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        versions: list[str] = []
        for job in (workflow.get("jobs") or {}).values():
            if not isinstance(job, dict):
                continue
            for step in job.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                with_block = step.get("with")
                if not isinstance(with_block, dict):
                    continue
                value = with_block.get("go-version")
                if value is not None:
                    versions.append(str(value))
        if versions:
            found[path.name] = versions
    return found


def go_mod_directives() -> list[tuple[str, tuple[int, ...]]]:
    """Return the ``go`` directive of every module in the repository.

    Generated trees are excluded by their path relative to the
    repository root, so a checkout that itself sits below a directory
    named ``build``, ``dist`` or ``target`` is still scanned.
    """
    directives: list[tuple[str, tuple[int, ...]]] = []
    for path in sorted(REPO_ROOT.rglob("go.mod")):
        relative = path.relative_to(REPO_ROOT)
        if GENERATED_PARTS & set(relative.parts):
            continue
        match = re.search(
            r"(?m)^go (\d+(?:\.\d+)*)[ \t]*$",
            path.read_text(encoding="utf-8"),
        )
        if match is None:
            raise ValueError(f"{relative}: no go directive")
        directives.append((relative.as_posix(), version_tuple(match.group(1))))
    return directives


def assert_uniform_go_version(test: unittest.TestCase) -> str:
    """Assert one Go version is shared by every workflow and module floor.

    Every literal ``go-version`` value across all workflows must be
    identical, and it must not be older than the ``go`` directive of any
    ``go.mod`` in the repository. The ``go-oldest`` job is exempt by
    construction: it reads its toolchain from ``go/go.mod`` instead of
    pinning a literal. A repository without any scannable ``go.mod`` is
    a failure, not a vacuous pass. Returns the shared version.
    """
    found = _workflow_go_versions()
    test.assertTrue(found, "no workflow pins a go-version")
    distinct = sorted({value for values in found.values() for value in values})
    if len(distinct) != 1:
        detail = ", ".join(
            f"{name}={'+'.join(values)}" for name, values in sorted(found.items())
        )
        test.fail(f"workflows must pin one shared go-version; found {detail}")
        return ""
    version = distinct[0]
    directives = go_mod_directives()
    test.assertTrue(
        directives,
        "no go.mod with a go directive was found in the repository",
    )
    actual = version_tuple(version)
    for name, directive in directives:
        if not _at_least(actual, directive):
            test.fail(
                f"go-version {version} pinned by the workflows is older than "
                f"the go {_floor_text(directive)} directive of {name}"
            )
    return version


def assert_oldest_go_job(test: unittest.TestCase) -> None:
    """Assert the ``go-oldest`` job of ci.yml tests the ``go`` directive.

    The oldest supported toolchain must come from ``go/go.mod`` instead
    of a literal a dependency bot would raise:

    * the ``go-oldest`` job must exist and its ``actions/setup-go`` step
      must read ``go-version-file: go/go.mod`` with no ``go-version`` of
      its own;
    * the ``Tests`` gate must need the job, so a failed, cancelled or
      skipped ``go-oldest`` turns the gate red;
    * ``go/go.mod`` must carry no ``toolchain`` directive, because
      setup-go prefers it to the ``go`` directive and would then install
      a version this repository never reviewed.
    """
    path = WORKFLOWS / "ci.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    jobs = workflow.get("jobs") or {}
    job = jobs.get(OLDEST_GO_JOB)
    if not isinstance(job, dict):
        test.fail(f"ci.yml must define the {OLDEST_GO_JOB} job")
        return
    setup_go = next(
        (
            step
            for step in job.get("steps") or []
            if isinstance(step, dict)
            and str(step.get("uses", "")).startswith("actions/setup-go@")
        ),
        None,
    )
    if setup_go is None:
        test.fail(f"ci.yml {OLDEST_GO_JOB} must run actions/setup-go")
        return
    with_block = setup_go.get("with")
    with_block = with_block if isinstance(with_block, dict) else {}
    if "go-version" in with_block:
        test.fail(
            f"ci.yml {OLDEST_GO_JOB} must not pin a literal go-version; "
            "it reads go/go.mod"
        )
    if str(with_block.get("go-version-file", "")) != "go/go.mod":
        test.fail(f"ci.yml {OLDEST_GO_JOB} must read go-version-file: go/go.mod")
    gate = jobs.get(GATE_JOB)
    needs = gate.get("needs") if isinstance(gate, dict) else None
    if not isinstance(needs, list) or OLDEST_GO_JOB not in needs:
        test.fail(f"the Tests gate must need {OLDEST_GO_JOB}")
    go_mod = (REPO_ROOT / "go" / "go.mod").read_text(encoding="utf-8")
    if re.search(r"(?m)^[ \t]*toolchain[ \t]", go_mod):
        test.fail(
            "go/go.mod must not carry a toolchain directive; setup-go "
            "prefers it to the go directive"
        )


def assert_actions_pinned(test: unittest.TestCase, paths: list[Path]) -> None:
    """Assert every external action reference in ``paths`` is a full SHA."""
    for path in paths:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_name, job in (workflow.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            if "uses" in job:
                reusable = str(job["uses"])
                if not reusable.startswith("./"):
                    test.assertRegex(reusable, SHA_PIN, f"{path.name}:{job_name}")
            for step in job.get("steps") or []:
                if not isinstance(step, dict) or "uses" not in step:
                    continue
                action = str(step["uses"])
                if action.startswith("./"):
                    continue
                test.assertRegex(action, SHA_PIN, f"{path.name}:{action}")


def assert_action_pin_floor(
    test: unittest.TestCase,
    action: str,
    *,
    minimum: tuple[int, ...],
    require_present: bool = False,
    paths: list[Path] | None = None,
) -> None:
    """Assert reviewed pins for ``action`` across the workflows.

    Every reference must be ``action@<40-hex commit> # vX.Y.Z`` (a
    ``release/vN`` annotation counts as ``vN.0.0``), all references must
    share one non-zero commit and version, and that version must not be
    below ``minimum``. Reviewed action updates therefore keep the
    pinning contract without editing the test for every release.
    """
    pattern = re.compile(
        rf"^\s*(?:-\s*)?uses:\s*{re.escape(action)}@(?P<sha>[0-9a-f]{{40}})"
        rf" # (?:release/)?v(?P<version>\d+)"
        rf"(?:\.(?P<minor>\d+))?(?:\.(?P<patch>\d+))?\s*$"
    )
    identities: set[tuple[str, str]] = set()
    workflow_paths = sorted(paths) if paths is not None else sorted(WORKFLOWS.glob("*.yml"))
    for path in workflow_paths:
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if f"{action}@" not in line:
                continue
            location = f"{path.name}:{line_number}"
            match = pattern.match(line)
            if match is None:
                test.fail(
                    _message(
                        location,
                        f"{action} must be pinned to a full commit with a "
                        f"reviewed '# vX.Y.Z' annotation, got {line.strip()!r}",
                    )
                )
                continue
            if match.group("sha") == "0" * 40:
                test.fail(
                    _message(
                        location,
                        f"{action} must not be pinned to the all-zero commit",
                    )
                )
                continue
            version = ".".join(
                part
                for part in (
                    match.group("version"),
                    match.group("minor"),
                    match.group("patch"),
                )
                if part is not None
            )
            identities.add((match.group("sha"), version))
            assert_version_at_least(test, version, minimum, location=location)
    if require_present and not identities:
        test.fail(f"{action} is required but no pinned reference was found")
    if len(identities) > 1:
        test.fail(
            f"{action} references must all share one pin, found "
            f"{sorted(f'{sha} # {version}' for sha, version in identities)}"
        )
