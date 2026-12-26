"""Release-called CI must build the preflight SHA in an isolated CI group.

The release gate reuses ``.github/workflows/ci.yml``. Two wiring faults are
guarded here:

* every checkout in the called CI workflow must honor the ``ref`` input, so a
  release run checks out ``needs.preflight.outputs.release_sha`` instead of
  whatever commit the caller event happens to point at;
* release runs must get a concurrency group and cancellation policy that no
  direct CI run can share, while direct pull request, push and manual runs
  keep today's group and cancel-in-progress behavior.

Group, cancellation and checkout values are computed by rendering the
workflow's own expressions with GitHub's documented operator semantics:
``&&``/``||`` return an operand, ``!`` negates truthiness, and a missing
property dereferences to the empty string.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any, cast

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
RELEASE_WORKFLOW = REPO_ROOT / ".github/workflows/release.yml"

CHECKOUT_ACTION = "actions/checkout@"
CALLER_REF_INPUT = "${{ inputs.ref || github.sha }}"
RELEASE_SHA_INPUT = "${{ needs.preflight.outputs.release_sha }}"
ALLOWED_CONCURRENCY_CONTEXTS = {"github", "inputs", "vars"}

# Stand-ins for the values GitHub supplies to each scenario. Only the release
# scenarios carry the ``ref`` input that release preflight resolves.
RELEASE_SHA = "1" * 40
PR_NUMBER = 42

SCENARIOS: dict[str, dict[str, Any]] = {
    "pull request": {
        "github": {
            "sha": "pr-merge-commit",
            "ref": "refs/pull/42/merge",
            "event": {"pull_request": {"number": PR_NUMBER}},
        },
        "inputs": {},
    },
    "push to main": {
        "github": {"sha": "pushed-commit", "ref": "refs/heads/main", "event": {}},
        "inputs": {},
    },
    "manual CI": {
        "github": {"sha": "dispatched-commit", "ref": "refs/heads/main", "event": {}},
        "inputs": {},
    },
    "tag push": {
        "github": {
            "sha": "tag-event-commit",
            "ref": "refs/tags/v0.1.0",
            "event": {},
        },
        "inputs": {"ref": RELEASE_SHA},
    },
    "manual release": {
        "github": {"sha": "main-head-commit", "ref": "refs/heads/main", "event": {}},
        "inputs": {"ref": RELEASE_SHA},
    },
}

DIRECT_SCENARIOS = ("pull request", "push to main", "manual CI")
RELEASE_SCENARIOS = ("tag push", "manual release")

EXPECTED_GROUPS = {
    "pull request": f"ci-{PR_NUMBER}",
    "push to main": "ci-refs/heads/main",
    "manual CI": "ci-refs/heads/main",
    "tag push": f"ci-release-{RELEASE_SHA}",
    "manual release": f"ci-release-{RELEASE_SHA}",
}

_SYMBOL = re.compile(r"\s*(\|\||&&|!|\(|\)|'[^']*'|[A-Za-z_][A-Za-z0-9_.\-]*)")
_PROPERTY = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]*")
_INTERPOLATION = re.compile(r"\$\{\{(.*?)\}\}")


def _truthy(value: Any) -> bool:
    return value not in ("", None, False, 0)


def _lookup(context: dict[str, Any], path: str) -> Any:
    current: Any = context
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            # GitHub dereferences a nonexistent property to an empty string.
            return ""
        current = current[part]
    return "" if current is None else current


def _evaluate(inner: str, context: dict[str, Any]) -> Any:
    symbols: list[str] = []
    position = 0
    while position < len(inner):
        match = _SYMBOL.match(inner, position)
        if match is None:
            if inner[position:].strip() == "":
                break
            raise AssertionError(f"unsupported expression: {inner!r}")
        symbols.append(match.group(1))
        position = match.end()

    def parse_or(index: int) -> tuple[Any, int]:
        value, index = parse_and(index)
        while index < len(symbols) and symbols[index] == "||":
            right, index = parse_and(index + 1)
            value = value if _truthy(value) else right
        return value, index

    def parse_and(index: int) -> tuple[Any, int]:
        value, index = parse_not(index)
        while index < len(symbols) and symbols[index] == "&&":
            right, index = parse_not(index + 1)
            value = value if not _truthy(value) else right
        return value, index

    def parse_not(index: int) -> tuple[Any, int]:
        if index < len(symbols) and symbols[index] == "!":
            value, index = parse_not(index + 1)
            return not _truthy(value), index
        return parse_primary(index)

    def parse_primary(index: int) -> tuple[Any, int]:
        if index >= len(symbols):
            raise AssertionError(f"unexpected end of expression: {inner!r}")
        symbol = symbols[index]
        if symbol == "(":
            value, index = parse_or(index + 1)
            if index >= len(symbols) or symbols[index] != ")":
                raise AssertionError(f"unbalanced parentheses: {inner!r}")
            return value, index + 1
        if symbol.startswith("'"):
            return symbol[1:-1], index + 1
        return _lookup(context, symbol), index + 1

    value, index = parse_or(0)
    if index != len(symbols):
        raise AssertionError(f"unparsed expression tail: {inner!r}")
    return value


def evaluate(value: Any, context: dict[str, Any]) -> Any:
    """Evaluate a workflow value that is exactly one ``${{ ... }}``."""
    if not isinstance(value, str):
        return value
    match = re.fullmatch(r"\$\{\{(.*)\}\}", value.strip(), re.DOTALL)
    if match is None:
        raise AssertionError(f"not a single expression: {value!r}")
    return _evaluate(match.group(1), context)


def render(value: Any, context: dict[str, Any]) -> str:
    """Render a workflow value with its interpolations resolved to text."""
    if not isinstance(value, str):
        return str(value)
    return _INTERPOLATION.sub(
        lambda match: str(_evaluate(match.group(1), context)), value
    )


def load_workflow(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load(path.read_text()))


def triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], workflow.get("on", workflow.get(True, {})))


def checkout_steps(workflow: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    for job_id, job in cast(dict[str, Any], workflow["jobs"]).items():
        for step in cast(list[Any], job.get("steps", [])):
            if str(step.get("uses", "")).startswith(CHECKOUT_ACTION):
                found.append((job_id, cast(dict[str, Any], step)))
    return found


def expression_roots(value: Any) -> set[str]:
    """Root context names referenced by a workflow value."""
    if not isinstance(value, str):
        return set()
    roots: set[str] = set()
    for match in _INTERPOLATION.finditer(value):
        for symbol in _SYMBOL.findall(match.group(1)):
            if _PROPERTY.fullmatch(symbol):
                roots.add(symbol.split(".", 1)[0])
    return roots


class CalledCiCheckoutTests(unittest.TestCase):
    """The called CI workflow must build exactly the release SHA."""

    def test_ci_declares_the_workflow_call_ref_input(self) -> None:
        call = triggers(load_workflow(CI_WORKFLOW)).get("workflow_call") or {}
        inputs = cast(dict[str, Any], call.get("inputs") or {})
        self.assertIn("ref", inputs)
        ref_input = inputs["ref"]
        self.assertEqual(ref_input.get("type"), "string")
        self.assertIsNot(ref_input.get("required"), True)
        self.assertEqual(ref_input.get("default"), "")

    def test_every_ci_checkout_selects_the_ref_input_with_event_fallback(
        self,
    ) -> None:
        checkouts = checkout_steps(load_workflow(CI_WORKFLOW))
        self.assertGreaterEqual(len(checkouts), 10)
        wrong = [
            job_id
            for job_id, step in checkouts
            if step.get("with", {}).get("ref") != CALLER_REF_INPUT
        ]
        self.assertEqual(
            wrong,
            [],
            f"checkouts missing 'ref: {CALLER_REF_INPUT}': {wrong}",
        )

    def test_release_required_ci_job_needs_preflight_and_passes_its_sha(self) -> None:
        jobs = cast(dict[str, Any], load_workflow(RELEASE_WORKFLOW)["jobs"])
        ci_job = jobs["ci"]
        self.assertEqual(ci_job["uses"], "./.github/workflows/ci.yml")
        self.assertEqual(ci_job["name"], "Required CI")
        self.assertIn("preflight", ci_job.get("needs", []))
        self.assertEqual(ci_job.get("with", {}).get("ref"), RELEASE_SHA_INPUT)
        self.assertEqual(ci_job.get("permissions"), {"contents": "read"})
        self.assertNotIn("secrets", ci_job)

    def test_direct_runs_keep_the_default_checkout_and_release_runs_override_it(
        self,
    ) -> None:
        expressions = {
            step.get("with", {}).get("ref")
            for _, step in checkout_steps(load_workflow(CI_WORKFLOW))
        }
        self.assertEqual(expressions, {CALLER_REF_INPUT})
        ref_expression = expressions.pop()
        for scenario in DIRECT_SCENARIOS:
            self.assertEqual(
                evaluate(ref_expression, SCENARIOS[scenario]),
                SCENARIOS[scenario]["github"]["sha"],
                scenario,
            )
        for scenario in RELEASE_SCENARIOS:
            self.assertEqual(
                evaluate(ref_expression, SCENARIOS[scenario]),
                RELEASE_SHA,
                scenario,
            )

    def test_required_check_names_are_unchanged(self) -> None:
        ci = load_workflow(CI_WORKFLOW)
        release = load_workflow(RELEASE_WORKFLOW)
        self.assertEqual(ci["name"], "CI")
        self.assertEqual(release["name"], "Release Gate")
        self.assertEqual(ci["jobs"]["tests"]["name"], "Tests")
        self.assertEqual(release["jobs"]["ci"]["name"], "Required CI")


class CalledCiConcurrencyTests(unittest.TestCase):
    """Release runs must never share or be cancelled by direct CI runs."""

    @staticmethod
    def concurrency() -> dict[str, Any]:
        return cast(dict[str, Any], load_workflow(CI_WORKFLOW)["concurrency"])

    def test_release_scenarios_use_groups_no_direct_ci_run_can_share(self) -> None:
        group = self.concurrency()["group"]
        groups = {
            scenario: render(group, context)
            for scenario, context in SCENARIOS.items()
        }
        for scenario, expected in EXPECTED_GROUPS.items():
            self.assertEqual(groups[scenario], expected, scenario)
        direct = {groups[name] for name in DIRECT_SCENARIOS}
        release = {groups[name] for name in RELEASE_SCENARIOS}
        self.assertTrue(release.isdisjoint(direct))
        self.assertNotEqual(groups["manual release"], groups["push to main"])
        self.assertNotEqual(groups["manual release"], groups["pull request"])

    def test_release_ci_runs_are_never_cancelled_by_later_ci_runs(self) -> None:
        cancel = self.concurrency()["cancel-in-progress"]
        for scenario in DIRECT_SCENARIOS:
            self.assertIs(evaluate(cancel, SCENARIOS[scenario]), True, scenario)
        for scenario in RELEASE_SCENARIOS:
            self.assertIs(evaluate(cancel, SCENARIOS[scenario]), False, scenario)

    def test_concurrency_expressions_use_only_documented_contexts(self) -> None:
        concurrency = self.concurrency()
        for key in ("group", "cancel-in-progress"):
            roots = expression_roots(concurrency[key])
            self.assertLessEqual(
                roots,
                ALLOWED_CONCURRENCY_CONTEXTS,
                f"concurrency.{key} references a context GitHub does not allow",
            )


if __name__ == "__main__":
    unittest.main()
