"""Shared policy checks for workflow and manifest version assertions.

The tests used to compare workflow and manifest values with exact
version literals, so every reviewed dependency update failed the suite
even when the real builds were green. The helpers below encode the rules
behind those literals instead:

* a required job runs on a pinned GitHub-hosted image of the expected
  system and architecture - never a ``-latest`` alias, an expression, or
  a self-hosted label list;
* every workflow pins one and the same Go version, that pin is one of
  the Go job's ``matrix.go`` test versions whose oldest entry equals the
  ``go`` directive of ``go/go.mod``, and no workflow uses any other Go
  version;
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

# A ``go-version`` value that delegates to a ``strategy.matrix`` key, for
# example ``${{ matrix.go }}`` in the Go job of ci.yml.
GO_MATRIX_EXPRESSION = re.compile(r"^\$\{\{\s*matrix\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$")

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


def _same_version(left: tuple[int, ...], right: tuple[int, ...]) -> bool:
    """Compare versions padded with trailing zeros (``1.26`` == ``1.26.0``)."""
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) == right + (0,) * (width - len(right))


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


def _workflow_go_versions() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Collect the ``go-version`` values of every workflow file.

    Returns ``(pins, matrix_values)`` keyed by workflow file name. A
    value shaped like ``${{ matrix.<key> }}`` resolves to the job's
    ``strategy.matrix.<key>`` list and is recorded as a matrix version;
    every other value is a literal pin. A matrix expression without a
    matching non-empty list of string values raises ``ValueError``
    instead of being recorded as an unresolvable pin.
    """
    pins: dict[str, list[str]] = {}
    matrix_values: dict[str, list[str]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        literal: list[str] = []
        resolved: list[str] = []
        for job in (workflow.get("jobs") or {}).values():
            if not isinstance(job, dict):
                continue
            strategy = job.get("strategy")
            matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
            for step in job.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                with_block = step.get("with")
                if not isinstance(with_block, dict):
                    continue
                value = with_block.get("go-version")
                if value is None:
                    continue
                text = str(value)
                match = GO_MATRIX_EXPRESSION.fullmatch(text)
                if match is None:
                    literal.append(text)
                    continue
                key = match.group(1)
                values = matrix.get(key) if isinstance(matrix, dict) else None
                if (
                    not isinstance(values, list)
                    or not values
                    or not all(isinstance(item, str) for item in values)
                ):
                    raise ValueError(
                        f"{path.name}: {text} needs a non-empty string list at "
                        f"strategy.matrix.{key}"
                    )
                resolved.extend(values)
        if literal:
            pins[path.name] = literal
        if resolved:
            matrix_values[path.name] = resolved
    return pins, matrix_values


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
    """Assert one shared Go pin plus the Go job's ``matrix.go`` versions.

    The rule behind every workflow ``go-version`` value:

    * all literal pins must be identical - that shared pin is the
      repository's current Go version;
    * the Go job must resolve ``${{ matrix.go }}`` to its
      ``strategy.matrix.go`` list, and the shared pin must be one of
      those matrix versions, so the current version is always tested;
    * the oldest matrix version must equal the ``go`` directive of
      ``go/go.mod``, so the lowest supported toolchain stays tested too;
    * no workflow may use any version outside that matrix; a repository
      without any scannable ``go.mod`` is a failure, not a vacuous pass.

    Returns the shared pinned version.
    """
    try:
        pins, matrix_values = _workflow_go_versions()
    except ValueError as error:
        test.fail(str(error))
        return ""
    used_pins = sorted({value for values in pins.values() for value in values})
    test.assertTrue(
        used_pins or matrix_values,
        "no workflow pins a go-version",
    )
    if not used_pins:
        test.fail("no workflow pins a literal go-version")
        return ""
    if len(used_pins) != 1:
        detail = ", ".join(
            f"{name}={'+'.join(values)}" for name, values in sorted(pins.items())
        )
        test.fail(f"workflows must pin one shared go-version; found {detail}")
        return ""
    pin = used_pins[0]
    try:
        pin_tuple = version_tuple(pin)
    except ValueError:
        test.fail(f"shared go-version {pin!r} is not a dotted numeric version")
        return ""
    used_matrix = {value for values in matrix_values.values() for value in values}
    if not used_matrix:
        test.fail(
            "no workflow resolves a go-version from a strategy matrix; "
            "the Go job must test matrix.go"
        )
        return ""
    try:
        ordered_matrix = sorted(used_matrix, key=version_tuple)
    except ValueError:
        test.fail(
            f"Go matrix versions must be dotted numbers; found {sorted(used_matrix)}"
        )
        return ""
    if not any(
        _same_version(pin_tuple, version_tuple(item)) for item in ordered_matrix
    ):
        test.fail(
            f"shared go-version {pin} is not one of the Go matrix versions "
            f"{', '.join(ordered_matrix)}"
        )
    directives = go_mod_directives()
    test.assertTrue(
        directives,
        "no go.mod with a go directive was found in the repository",
    )
    floor = next(
        (directive for name, directive in directives if name == "go/go.mod"),
        None,
    )
    if floor is None:
        test.fail("go/go.mod with a go directive was not found in the repository")
    elif not _same_version(version_tuple(ordered_matrix[0]), floor):
        test.fail(
            f"oldest Go matrix version {ordered_matrix[0]} must equal the go "
            f"{_floor_text(floor)} directive of go/go.mod"
        )
    for name, directive in directives:
        if not _at_least(pin_tuple, directive):
            test.fail(
                f"go-version {pin} pinned by the workflows is older than "
                f"the go {_floor_text(directive)} directive of {name}"
            )
    return pin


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
