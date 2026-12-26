# Software supply-chain policy

This repository uses one primary control for each security category. External
services may provide supplementary review, but the repository does not add
multiple local scanners that enforce the same policy with duplicate findings.

## Control ownership

| Category | Primary control | Enforcement |
|---|---|---|
| Dependency updates | Renovate | Weekly, rate-limited PRs for GitHub Actions, Python package metadata, hash-locked Python tool requirements, Rust, Node.js, Go, and the PlatformIO platform pinned in `embedded/platformio/uno/platformio.ini`; minimum release age before PRs open (seven days for non-major updates, fourteen days for majors); major upgrades are scheduled monthly and auto-merged only when required checks pass (see `renovate.json` for schedule and rules) |
| Changed dependencies in pull requests | GitHub Dependency Review | A newly introduced dependency finding at moderate or higher severity blocks the PR (`fail-on-severity` in `.github/workflows/dependency-review.yml` is the configured threshold) |
| Static application security testing | CodeQL | Required analysis for C/C++, Python, JavaScript/TypeScript, and Go on pull requests, `main`, and a weekly schedule |
| Secret prevention | GitHub secret scanning and push protection | Repository setting; secrets are blocked before push where GitHub can identify them |
| Release inventory | Syft through `anchore/sbom-action` | SPDX JSON SBOM generated from the verified release artifacts |
| Release vulnerability policy | Grype through `anchore/scan-action` | Any high severity or critical result blocks the release bundle, whether or not a fix is already published |
| Artifact integrity and provenance | SHA-256 checksums plus `actions/attest` | GitHub OIDC produces SLSA provenance and an SBOM attestation for the final release bundle |
| Private disclosure | GitHub Security Advisories | Private vulnerability reporting with the response targets in `SECURITY.md` |
| Project security health | OpenSSF Scorecard | Weekly, default-branch, and ruleset-change analysis; bounded SARIF is uploaded to code scanning and the intended public Scorecard API summary |

CodeQL is the primary SAST result for repository-owned workflow policy. Sonar,
Semgrep, DeepScan, and Socket may appear as supplementary hosted checks. Their
presence does not justify adding another overlapping scanner workflow here.

## OpenSSF project-health evidence

The official OpenSSF Scorecard Action runs on `main`, a weekly schedule, manual
dispatch, and branch-protection/ruleset changes. It uses only repository read,
SARIF upload, and OIDC publication permissions. The bounded five-day SARIF
artifact supports diagnosis; GitHub code scanning and the public Scorecard API
are the durable review surfaces. Raw scan dumps are not committed.

Scorecard is a project-health signal, not a replacement for CodeQL, dependency
review, release scanning, or physical HIL. Findings are triaged only when they
map to a reproducible repository setting or workflow gap. Numeric score changes
alone do not create release blockers.

For OSPS Baseline Level 1, live repository controls provide the principal
evidence: public version control and licensing, documented contribution and
security processes, protected `main`, required CI/security checks, dependency
maintenance, immutable action pins, private vulnerability reporting, and
checksummed/SBOM-attested release artifacts. OpenSSF Best Practices registration
is an external maintainer-owned project record; its registration status is
tracked in the implementation issue rather than represented by a repository
metadata or audit file.

## Renovate maintenance policy

`renovate.json` is the single version-update bot configuration. It scans GitHub
Actions, Python package metadata, the hash-locked Python tooling under
`requirements/python/`, Rust, Node.js, Go, and the PlatformIO platform pinned in
`embedded/platformio/uno/platformio.ini` every Monday between
03:00 and 07:00 in the `Europe/Istanbul` timezone. Newly released non-major
versions wait seven days before an update PR opens; major updates wait fourteen
days (see `minimumReleaseAge` in `renovate.json`). Renovate creates the PR
immediately after that wait so pull-request CI can run. The concurrent and
hourly PR limits leave room beyond a few failing PRs, so red updates cannot push
the rest of the queue, including the weekly group and lock file maintenance,
back onto the Dependency Dashboard as rate-limited.

All non-major updates arrive together in one weekly PR, and the `go` directives
of every Go module move together. Major updates open once a month, one PR each,
after fourteen days on the registry. Node.js and pnpm majors are not opened
automatically because they are planned runtime upgrades, and neither are
`@types/node` majors: the types describe the API of one Node.js release, while
`node/package.json` allows Node.js 22 or >= 24 (Node.js 23 is excluded), so a
major bump could type-check code against functions the runtime does not have.
The lockfile refresh runs monthly, and security advisory PRs open at any time.

Renovate enables GitHub auto-merge on its PRs. GitHub merges a PR only when the
required `Tests`, `Dependency Audit`, `dependency-review`, and CodeQL checks pass
on a head that is up to date with `main`, so a failing update stays open for
review. Renovate keeps its own branches up to date with `main` itself, because
the default `rebaseWhen=auto` behaviour is not guaranteed once
`platformAutomerge` is enabled. Each action update keeps an immutable action SHA
and a matching semver annotation. GitHub rulesets remain the final merge
authority.

GitHub Dependabot alerts and security graph features remain enabled, but
`.github/dependabot.yml` is intentionally absent so Dependabot version updates do
not duplicate Renovate PRs. Dependency changes must still pass the same CI,
CodeQL, dependency review, package-content, and compatibility checks as any other
contribution.

Compatibility caps must be narrow and documented. The Python package requires
Python 3.11 or later: Python 3.10 reached end of life in October 2026, and the
build backend uses patched `setuptools>=83` rather than retaining a vulnerable
backend for older interpreters. Dependency
updates must not be capped below a security fix without a dated, reviewed
exception.

## Hash-locked Python workflow tooling

Third-party Python packages downloaded by CI, release verification, and the
self-hosted HIL workflow are installed from reviewed files below
`requirements/python/` with `pip --require-hashes`. Separate lock groups reflect
the actual trust and runtime boundaries: the Python test matrix, Python 3.12
quality/build tools, Python 3.11 cross-language verification, Python 3.11 release
builds, HIL build tooling, SPI/I2C adapters, and the command-scoped PlatformIO
tooling.

Each `.in` file is a small, sorted list of exact direct tool pins only.
The resolver selects transitive packages, including Python-version marker
backports, into the matching hash-locked `.txt` file.
`scripts/generate_python_locks.py` drives `uv pip compile` with
`--generate-hashes` plus the per-group options recorded in its `COMPILE_ARGS`
table (`--python-version` for every group, and `--no-emit-package` for the
PlatformIO exclusions). It rejects ranges, direct URLs, alternate indexes,
trusted hosts, credentials, duplicates, and unsorted inputs before compiling.
Generated `.txt` files contain no timestamp, index URL, or environment-specific
secret, and each header records the exact `uv pip compile` command that produced
it. The CI, HIL, and release workflows ignore host pip configuration
(`PIP_CONFIG_FILE=/dev/null`, empty `PIP_EXTRA_INDEX_URL`) and explicitly use
only `https://pypi.org/simple`, and every workflow lock install uses
`--require-hashes`, so an inherited mirror or extra index cannot silently
supply a different file.

Check public PyPI for newer versions, then regenerate only after reviewing the
intended update (`uv` must be on `PATH` for regeneration):

```bash
python scripts/generate_python_locks.py --check-latest
# Edit the exact versions in the relevant requirements/python/*.in files.
python scripts/generate_python_locks.py
python scripts/generate_python_locks.py --verify
python scripts/generate_python_locks.py --verify-hashes
python -m unittest scripts.tests.test_python_locks -v
```

`--check-latest` is read-only and reports every group/current/latest tuple for
direct pins. It does not choose compatibility policy or rewrite files.
`--verify` runs offline: every `.in` pin must appear in its `.txt` at the same
version, every other locked package must have a `# via` provenance comment naming
a resolver package rather than only its `-r ...in` source line, every entry must
carry SHA-256 hashes, and the recorded header command must match the configured
compile command, so a stale header that Renovate could not re-run fails the
check. `--verify-hashes` re-reads public PyPI metadata for each locked package's
exact version and rejects any locked digest that does not belong to a file of
that version. It does not require equality with the current PyPI file list:
extra files added to the same release, including yanked files, are permitted,
while a hand-edited unknown digest fails even though pip accepts a hash set as
soon as one listed digest matches the downloaded file. A transient lookup
failure (connection error, timeout, interrupted body, HTTP 429 or 5xx) is
retried up to four times with pauses of 1, 2 and 4 seconds, honouring a numeric
`Retry-After` of at most 30 seconds, while a version PyPI does not know fails at
once. Review both sides of the final change: `.in` files prove which direct tool
versions are intended, while `.txt` files show the resolver-selected,
authenticated PyPI artifact set.
Unexpected direct pins or transitive packages, source-only substitutions, or
large platform expansion require investigation before merge.

The lock and workflow tests assert these rules rather than fixed package counts
or tool versions, so a routine reviewed refresh does not require test edits.
Temporary test inputs are created in a temporary directory outside
`requirements/python/`.

Every workflow that installs a lock also runs `python -m pip check` afterwards, so
a set of locked versions that no longer fits together fails CI even when each
hash is valid. The CI consistency job additionally runs
`scripts/generate_python_locks.py --verify-hashes`, which re-reads every locked
hash set from the public PyPI release files. The PlatformIO `pip check` step
tolerates the exact clean `No broken requirements found.` result for a future
complete closure, and otherwise tolerates only the expected missing web/server
package lines derived from one job-level `PLATFORMIO_ABSENT_PACKAGES` list; any
other output fails.

Renovate updates these locks through its `pip-compile` manager, which matches only
`requirements/python/*.txt`, resolves the referenced `.in` source, and marks
resolver-only packages as indirect and disabled. Transitive packages are
therefore refreshed as part of the lock closure rather than proposed as
individual version-update pull requests. During an update Renovate edits the
reviewed `.in` pin and re-runs the `uv pip compile` command recorded in the lock
header, so the `.in` pin and hashed `.txt` output change together in one pull
request instead of drifting apart. The monthly `lockFileMaintenance` schedule
uses the same recorded command to refresh every pip-compile lock closure.
Generic bot edits still cannot remove required build backends: the header
command and the offline verifier both pin the compile options, and every
Renovate lock PR must pass the offline verifier, dependency review, `pip check`,
and full CI. A local `renovate --platform=local` debug run confirms that the
indirect lock entries are disabled while direct pins are proposed and that the
pip-compile refresh branch is registered for `lockFileMaintenance`.

The release-age waiting policy is enforced by Renovate's `minimumReleaseAge`
(seven days for non-major updates, fourteen days for majors; see `renovate.json`),
with `vulnerabilityAlerts.minimumReleaseAge: null` so security fixes can open a
pull request immediately. `uv pip compile --exclude-newer` was evaluated as a
resolver-level waiting mechanism and deliberately not added: uv does accept a
relative age, but it filters every candidate inside resolution and has no
security-advisory bypass, so a security-fixed release would be unavailable until
the age elapsed even when Renovate allows the security alert through. Waiting
must remain at the Renovate layer, where vulnerability exceptions are possible.

Workflow installs use `--only-binary=:all:` where every package has a compatible
wheel. The SPI adapter is the narrow source-build exception because `spidev` is
distributed as a source archive; HIL installs the locked build tools first, then
installs the hash-verified adapter with `--no-build-isolation --no-deps`.

The PlatformIO lock is a second, command-scoped exception to a full upstream
runtime closure. The PlatformIO Core version pinned in
`requirements/python/platformio.in` declares web/server dependencies that
the tested commands never use, so the lock deliberately omits starlette,
uvicorn, wsproto, anyio, h11, and typing-extensions (the `platformio` entry
of the `COMPILE_ARGS` table in `scripts/generate_python_locks.py`). The
required CI job therefore installs a reviewed command-scoped closure and
tests only `pio --version`, `pio pkg pack`, and `pio run`. It verifies
through the `PLATFORMIO_ABSENT_PACKAGES` list in `.github/workflows/ci.yml`
that the declared-but-omitted starlette, uvicorn, and wsproto stay absent,
and the embedded lock test requires starlette, uvicorn, wsproto, anyio, and
h11 to stay out of the lock. PlatformIO Home, web/server, remote-agent, and
other commands outside that tested surface are not supported by this
environment. A future PlatformIO release may restore a full dependency
closure only after the same package/build tests pass.

Repository-local editable installs and locally built wheel smoke tests are not
external downloads; they remain separate, dependency-free, and use
`--no-build-isolation` or `--no-deps` as appropriate. No private index or registry
credential is used.

## Immutable GitHub Actions

Every external `uses:` reference is pinned to a **full commit SHA**. A version
comment beside the SHA records the reviewed upstream release.

Renovate manages GitHub Actions updates (see `renovate.json`, which also pins action digests to semver comments). When reviewing an action update:

1. confirm the commit belongs to the expected upstream release tag;
2. read release notes and breaking changes;
3. inspect permission or runtime changes, including the minimum self-hosted
   runner version required by the action's Node.js runtime;
4. run actionlint and the workflow contract tests;
5. retain the full commit SHA rather than a mutable major tag.

Local reusable workflows under `./.github/workflows/` are repository content and
do not require an external SHA.

## Release dependency gate

The release workflow first builds and smoke-tests every package artifact. It
then generates `release.spdx.json`, scans that SBOM with Grype, and fails when a
high severity or critical vulnerability is present. The gate does not use
`only-fixed`; lack of a published fix is not a reason to ship an unreviewed high
severity finding.

A temporary exception requires all of the following in a public tracking issue
or private advisory, depending on sensitivity:

- affected package and advisory identifier;
- exploitability and impact analysis for this repository;
- named owner;
- compensating controls;
- explicit expiry or reassessment date;
- release notes when users need to take action.

Do not add a blanket ignore or silently lower the severity threshold.

## Supplementary local audits

Hosted checks remain the merge authority, but maintainers can reproduce targeted
security audits locally without adding duplicate required workflows:

```bash
semgrep scan --config p/default --config p/security-audit --config p/secrets --metrics off .
osv-scanner scan source -r --call-analysis=go .
sonar analyze secrets $(git ls-files)
```

Use Semgrep for source and configuration patterns, OSV-Scanner for known dependency
vulnerabilities, and SonarQube CLI for an independent secret scan. Run OSV with a
supported Go toolchain so call analysis can suppress unreferenced standard-library
advisories. General SonarQube code analysis requires an authenticated project and
organization entitlement; lack of that entitlement is not a code finding.

These commands are supplementary evidence. CodeQL remains the primary SAST gate,
GitHub Dependency Review remains the pull-request dependency gate, and the release
SBOM/Grype job remains the release vulnerability gate.

## SBOM, checksums, and attestations

The release bundle contains:

- every verified ecosystem artifact;
- per-package and aggregate SHA-256 checksums;
- an SPDX JSON SBOM;
- the JSON vulnerability scan result;
- release metadata identifying the tag and commit;
- a checksum for the final aggregate tarball.

The final tarball receives both SLSA build provenance and an SBOM attestation
through GitHub OIDC. The workflow grants `id-token: write`, `attestations: write`,
and `artifact-metadata: write` only to the bundle job. Package build jobs retain
read-only repository permissions.

After downloading a bundle, verify its GitHub attestation with a command such as:

```bash
gh attestation verify adxl355-release-*.tar.gz --repo oaslananka/adxl355
sha256sum --check RELEASE_BUNDLE_SHA256SUMS
```

## Trusted publishing design

The default registry authentication model is **trusted publishing** with no long-lived registry token.

Registry publishing is disabled unless the repository variable
`REGISTRY_PUBLISHING_ENABLED` equals `true`. When enabled, each registry job runs
after aggregate scanning, on the GitHub-hosted runner configured in `.github/workflows/release.yml`, through the protected `release`
environment, with only `contents: read` and `id-token: write`. The workflow does
not reference a PyPI, npm, or Cargo token secret.

Every trusted publisher is bound to owner `oaslananka`, repository `adxl355`,
workflow `release.yml`, and environment `release`:

- **PyPI:** package `adxl355` uses the pinned PyPI publish action and GitHub OIDC.
  A pending publisher may establish the first project release.
- **npm:** package `@oaslananka/adxl355` uses npm CLI 11.5.1 or newer on a
  GitHub-hosted runner. Because npm requires an existing package before the
  publisher binding can be added, the first release is a one-time, short-lived
  bootstrap followed immediately by binding and credential revocation.
- **crates.io:** package `adxl355-driver` uses the pinned crates.io auth action.
  The first crate release is bootstrapped once, then trusted-publishing-only mode
  is enabled and the bootstrap credential is revoked.
- **Go:** publication uses the immutable `go/v...` Git tag and the public module
  proxy; it does not require a registry credential.

`scripts/registry_release.py` verifies public registry digests against the exact
artifacts produced earlier in the same workflow. An exact existing version is an
idempotent success; an absent version may be published; a partial or changed
version is a hard failure. Release concurrency never cancels an in-progress run,
and release-called CI runs in its own concurrency group, so a later direct CI
run cannot cancel required release CI.
A workflow filename, environment, tag policy, or publisher-binding change is a
security-sensitive change and requires maintainer review.

## Verification commands

```bash
python -m unittest scripts.tests.test_supply_chain -v
python -m unittest discover -s scripts/tests -p 'test_*.py' -v
actionlint .github/workflows/*.yml
```

## Dependency vulnerability gates

Pull requests are blocked when Dependency Review introduces a `moderate` or higher
runtime or development vulnerability. The separate `Dependency Audit` workflow
runs on pull requests, every `main` push, daily, and on manual dispatch. It combines
hash-aware `pip-audit`, Go call-reachability analysis with pinned `govulncheck`, and
an OSV-Scanner lock baseline for the non-Go ecosystems. Go modules are excluded from
OSV SARIF because `govulncheck` is the authoritative reachability gate and avoids
module/standard-library findings that are not callable by this project. Renovate
vulnerability alerts remain immediate
and do not wait for the normal update schedule.

The Go module floor and the `golang.org/x/sys` minimum are declared in
`go/go.mod`. They are kept at versions that address known reachable dependency
and standard-library advisories, including the Windows-only `golang.org/x/sys`
advisory `GO-2026-5024` and the Windows-specific standard-library advisory
`GO-2025-3750` that were previously tracked here. Go CI and release checks
use the current toolchain configured in the workflows, and the `go-oldest`
job (`Go (oldest supported)`) tests the version of the `go` directive
declared in `go/go.mod`. The previous unconditional Go floor and expired OSV
exceptions were removed rather than suppressing a known dependency advisory.
`govulncheck` remains the authoritative Go call-reachability check.
