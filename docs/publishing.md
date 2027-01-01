# Publishing Guide

> **Current state (2027-01-02):** `0.3.1` is the current release. Releases from
> `0.2.0` on are GPL-3.0-only. `0.1.0` (published 2026-11-06, MIT) stays public on
> PyPI, npm, crates.io and as `go/v0.1.0`. Neither had new paired physical HIL.
>
> **Earlier prerelease (2026-08-02):** [`v0.1.0-alpha.3`](https://github.com/oaslananka/adxl355/releases/tag/v0.1.0-alpha.3)
> is published as a GitHub prerelease from exact commit
> `71de69b8727a9f8eef254de586d9bce7bc8fa8ac`. Matching package versions are
> public as PyPI `adxl355==0.1.0a3`, npm `@oaslananka/adxl355@0.1.0-alpha.3`,
> and crates.io `adxl355-driver@0.1.0-alpha.3`. Release Gate run
> `30748595754` published the verified Python wheel and sdist through PyPI
> Trusted Publishing; their public SHA-256 digests match the workflow artifacts
> byte-for-byte. npm and crates.io were bootstrap-published from the same release
> tag and were subsequently verified idempotently by the workflow. TestPyPI is
> not published and is not part of the production release workflow.
> Final SPI run `30736413982` and I2C run `30736668298` passed on the release
> commit with device revision `0x01`; permanent sanitized reports remain attached
> to the GitHub release. `REGISTRY_PUBLISHING_ENABLED` is returned to `false`
> after each controlled publication attempt.

## Hardware validation disclosure (maintainer-authorized release policy)

**Current v0.3.1 sensor-facing code is NOT VERIFIED by new paired SPI/I2C
physical HIL.** The prior alpha.3 reports cover an earlier exact commit and
must not be represented as acceptance of this release. The maintainer
explicitly authorized publishing v0.3.1 without requiring a new physical
fixture. This is a risk acceptance, not a hardware test result or certification.

Daily CI, source review, dependencies, package dry-runs and release packaging
remain hardware-free. The tag-triggered `hil-policy` job still resolves the
immutable source commit, validated historical baseline and all changed paths.
It writes a JSON classification and a prominent **NOT VERIFIED** GitHub Actions
warning and step summary for any sensor-facing changes. Such a report is
informational, not a physical-HIL PASS.

The strict manual diagnostic is still available:

```bash
bash scripts/check_hil_release.sh "$(git rev-parse HEAD)"
```

It returns exit 2 when new paired hardware evidence would be required under
the previous strict policy. The release workflow uses `--report-only` to
record the same exact-SHA classification without blocking publication. Missing
or invalid baseline metadata, invalid Git ancestry, an unknown classification,
or a broken report still fail rather than being treated as an acceptable risk.

To obtain genuine hardware assurance later, perform separate real SPI and I2C
acceptance on the exact source candidate, archive independent reports with
SHA-256 digests and provenance, and advance the validated baseline through
normal code review. Never modify, backdate or fabricate older reports.

**Unchanged publication gates:** protected CI, reproducible package validation,
vulnerability scanning, checksum and SBOM/provenance verification, immutable
tags, exact trusted-publisher OIDC bindings and release environment approval.
A GitHub Release or registry page must plainly disclose that the new
sensor-facing behavior has not undergone physical SPI/I2C acceptance.

## Automated release verification and publication boundary

Pushing a root `v*` tag starts `.github/workflows/release.yml`. The workflow always:

1. re-runs required CI on the tagged commit;
2. verifies tag, commit, and ecosystem version identity;
3. builds each package exactly once;
4. inspects and smoke-tests the built artifacts;
5. records per-package checksums and size evidence;
6. creates and scans the aggregate SPDX release bundle; and
7. attests the final bundle with GitHub OIDC.

Registry publication is a later, separate phase in the same workflow. It runs only
when the repository variable `REGISTRY_PUBLISHING_ENABLED` equals `true`, after the
aggregate bundle succeeds, and after the protected `release` environment is
approved. The publication jobs download the already-verified artifacts from the
same workflow run; they do not rebuild Python or npm packages. The Rust job
repackages the exact tagged source and requires its `.crate` SHA-256 to equal the
previously verified artifact before requesting a short-lived crates.io credential.

Publication jobs use the GitHub-hosted runner configured in `.github/workflows/release.yml` with only:

```yaml
permissions:
  contents: read
  id-token: write
environment: release
```

No registry token secret is read by `.github/workflows/release.yml`. No long-lived registry token is required or permitted by the default design.

## Exact trusted-publisher bindings

Configure each registry with these exact values. A filename or environment change
requires updating the registry binding before publication is re-enabled.

| Registry | Package | GitHub owner | Repository | Workflow | Environment |
|---|---|---|---|---|---|
| PyPI | `adxl355` | `oaslananka` | `adxl355` | `release.yml` | `release` |
| npm | `@oaslananka/adxl355` | `oaslananka` | `adxl355` | `release.yml` | `release` |
| crates.io | `adxl355-driver` | `oaslananka` | `adxl355` | `release.yml` | `release` |

The GitHub `release` environment is restricted to tags matching `v[0-9]*` and
requires review by `@oaslananka`. Publication must remain disabled if that
protection or any registry binding drifts.

## Registry bootstrap sequence

### PyPI: `adxl355`

PyPI supports a pending Trusted Publisher for a project that does not yet exist.
That bootstrap path was used for `adxl355`; no PyPI password or API token was added
to GitHub. Release Gate run `30748595754` exchanged GitHub OIDC through
`pypa/gh-action-pypi-publish` and created `adxl355==0.1.0a3` from the previously
verified wheel and sdist.

Independent verification downloaded both public files, matched their SHA-256
values to the workflow artifacts, installed the exact version in a clean virtual
environment, and imported `adxl355`. The production page is
`https://pypi.org/project/adxl355/`. TestPyPI is a separate registry and remains
outside this workflow.

### npm: `@oaslananka/adxl355`

npm requires the package to exist before a Trusted Publisher can be attached. The
first package reservation/publication for `0.1.0-alpha.3` used a one-time
maintainer bootstrap. The maintained sequence is:

1. re-check that the `oaslananka` scope is controlled by the maintainer account;
2. publish the already-verified `.tgz` with a short-lived, least-privilege npm
   credential from a clean maintainer environment;
3. bind the package to the exact GitHub workflow/environment above;
4. revoke the bootstrap credential immediately; and
5. verify later releases use npm CLI 11.5.1 or newer and GitHub OIDC only.

Do not store the bootstrap credential in repository, environment, or organization
secrets. The package README links to the repository, changelog, security policy,
and license. Verify the first release at
`https://www.npmjs.com/package/@oaslananka/adxl355`.

### crates.io: `adxl355-driver`

crates.io also requires an initial crate release before Trusted Publishing can be
configured. That initial crate release, `adxl355-driver@0.1.0-alpha.3`, was
bootstrap-published from the exact
verified `.crate`. Configure the binding above, enable trusted-publishing-only
mode, and keep the bootstrap credential revoked. Subsequent new-version workflow
runs obtain an ephemeral token through `rust-lang/crates-io-auth-action`; the
action revokes that token in its post step.

The crate README links to the repository, changelog, security policy, and license.
Verify the first release at `https://crates.io/crates/adxl355-driver` and confirm
`docs.rs` builds the intended public surface.

### ESP Component Registry: `adxl355`

The `publish-esp-component` job uploads the ESP-IDF component (C core, C++ header
and SPI adapter only, see `files` in `idf_component.yml`) with
`espressif/upload-components-ci-action` and GitHub OIDC. No API token is stored.

The maintainer performs these steps once at `https://components.espressif.com`:

1. sign in with GitHub and open **Permissions** from the user menu;
2. select the namespace, create the component `adxl355` with **+**, and open it;
3. add a **Trusted Uploader** with Repository `oaslananka/adxl355`, Workflow
   `release.yml`, Environment `release`, and no branch;
4. set the repository variable `ESP_COMPONENT_NAMESPACE` to that namespace.

Until the variable is set the job is skipped. The upload uses the tagged source
and starts with the first tag that contains the job; `0.3.0` is not uploaded.

## Enabling publication

Enable the repository variable only after all three package registry prerequisites
are satisfied:

```text
REGISTRY_PUBLISHING_ENABLED=true
```

Create the next immutable release tag from a commit that already contains this
workflow, then let the tag-triggered release run reach the protected publication
jobs and approve the `release` environment. The existing `v0.1.0-alpha.3` tag was
never moved or recreated; a controlled manual verification run used that immutable
tag to complete the PyPI bootstrap while npm and crates.io were safely recognized
as already published. Keep the variable `false` outside an approved release
attempt; a missing or drifting publisher binding must fail rather than silently
fall back to a token.

## Idempotent retry and partial-publication recovery

`scripts/registry_release.py` compares the downloaded artifact to public registry
metadata before and after each publish operation:

- an absent version is eligible for publication;
- an existing version with the exact expected digest is treated as already
  published and skipped safely;
- a partial file set, changed digest, or identity mismatch is a hard failure.

If one registry succeeds and another fails, fix only the failed binding/service and
rerun the same workflow for the same immutable tag. Already-published exact
artifacts are skipped; missing artifacts are published. Never increment or move a
tag merely to retry an infrastructure failure.

If the registry contains the same version with a different digest, stop. Preserve
the evidence, disable `REGISTRY_PUBLISHING_ENABLED`, remove or disable the affected
publisher binding, and investigate through private security channels when tampering
is possible.

## Rollback and deprecation

Published artifacts are immutable. Do not delete or overwrite a released version
to hide a defect.

- **PyPI:** publish a corrected higher version. When appropriate, yank the
  affected release with a reason so existing locked installs remain resolvable.
- **npm:** publish a corrected higher version. Use `npm deprecate` with an
  actionable message for the affected version range; do not use `npm unpublish`
  as a routine rollback mechanism.
- **crates.io:** publish a corrected higher version and yank the affected crate
  version when necessary. Yanking prevents new resolution without breaking
  existing lockfiles.
- **Go module:** never move or recreate a public tag. Publish a higher `go/v...`
  tag. If a module version must be retracted, add a `retract` directive in a newer
  `go.mod` release with a reason.
- **GitHub artifacts/tags:** preserve checksums and the original tag. Mark the
  release as affected and point users to the replacement version.

Every rollback or deprecation must be recorded in the changelog and security
advisory process when the defect has security impact.

## Go module

The nested Go module uses its own immutable tag:

```bash
git tag go/v0.1.0-alpha.3
git push origin go/v0.1.0-alpha.3
```

The public Go proxy discovers the tag without a registry credential.

## Pre-publish checklist

- [ ] Registry names and account ownership were re-checked immediately before use
- [ ] Exact trusted-publisher bindings match the table above
- [ ] The protected `release` environment still restricts `v[0-9]*` tags and requires review
- [ ] `REGISTRY_PUBLISHING_ENABLED` is `true` only for an approved release attempt
- [ ] Hardware validation report is recorded for the exact release SHA; if sensor-facing code changed without fresh paired SPI/I2C acceptance, release notes explicitly state **NOT VERIFIED** (maintainer-authorized disclosure, never a fictitious test pass)
- [ ] Required CI and the aggregate high-severity vulnerability gate pass
- [ ] Package checksums, size reports, SBOM, and bundle attestations verify
- [ ] Python wheel, npm tarball, and Rust crate install from clean consumers
- [ ] Registry package pages expose repository, license, changelog, and security links
- [ ] No long-lived registry credential is configured in GitHub
- [ ] Partial-failure recovery preserves every immutable tag and version

### Deterministic source archives

Before checksums and attestations, the release workflow normalizes the Python
sdist tar and gzip metadata using `scripts/normalize_sdist.py` and the commit's
`SOURCE_DATE_EPOCH`. This preserves source file contents while fixing nonsemantic
archive timestamps, owner IDs and entry order. The Python wheel, Rust crate,
npm package and C static library were reproduced byte-for-byte in independent
local builds on 2026-11-04. The evidence and the opt-in repeat command live in
[quality evidence](quality-evidence.md). Bitwise identity on a single controlled
Linux toolchain does not prove cross-platform reproducibility or hardware behavior.
