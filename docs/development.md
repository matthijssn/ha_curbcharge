# Development and releases

## Development

The protected `main` branch requires the `test`, `hassfest`, and `hacs` check
contexts. The Hassfest and HACS workflows use distinct job contexts so each
validator can block merges independently.

The `test` workflow checks the minimum Home Assistant 2024.12.0 release with
Python 3.12, `pytest-homeassistant-custom-component` 0.13.190, and Core's
2024.12.0 package constraints. It pins `pycares==4.8.0` because newer resolver
versions start a shutdown-loop thread that this older test plugin reports as a
teardown leak. The current-version job runs Home Assistant 2026.10.4 on
Python 3.14.2. Test plugin 0.13.375 pins `pytest==9.0.3` and
`homeassistant==2026.10.4`, so Dependabot ignores pytest,
pytest-homeassistant-custom-component, and Home Assistant updates until a
compatible set can be upgraded together. Independent tools such as Ruff remain
in the weekly group. The current-version test run exposes `DeprecationWarning`
messages.

Treat the `pytest`, `pytest-homeassistant-custom-component`, and current
Home Assistant pins as a tested set: the test plugin may pin exact pytest and
Home Assistant versions. Before updating any member, verify that
`pip install -r requirements-dev.txt` resolves and run the minimum and current
Home Assistant test environments. The minimum environment has its own plugin
and constraints; keep those separate unless that matrix is tested too. Remove
the Dependabot ignores only after the compatible set passes both test
environments.

The supported development environments are Linux:

- Minimum: CPython 3.12, Home Assistant 2024.12.0, and the same pinned test
  plugin and `pycares` override used by CI:

```bash
python3.12 -m venv .venv-min
source .venv-min/bin/activate
python -m pip install --constraint https://raw.githubusercontent.com/home-assistant/core/2024.12.0/homeassistant/package_constraints.txt pytest-homeassistant-custom-component==0.13.190 pycares==4.8.0
python -m pytest
deactivate
```

- Current: CPython 3.14.2 and the pinned Home Assistant/tool versions:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest --cov=custom_components/curbcharge --cov-fail-under=96
python -m ruff check .
python -m ruff format --check .
python -m mypy
node --test tests/curbcharge-card.test.mjs
```

The minimum environment follows the CI constraints file and avoids installing
the current-development dependency set alongside the older Core release.
Dependabot reviews the exact current tool pins in `requirements-dev.txt`.
Native Windows pytest collection is not supported by the Home Assistant test
plugin because it imports the Unix-only `fcntl` module; run the HA suites in
Linux/CI. Ruff, MyPy, and Node tests can still be run separately on Windows.

CI also enforces coverage strictly above 95% for each Python module under
`custom_components/curbcharge`; the package-wide 96% threshold does not replace
this per-module check. The aggregate baseline comparison allows decreases of up
to 0.05 percentage points while keeping both absolute coverage minimums. It uses
the current lifecycle tests in its detached base worktree so both revisions are
measured against the current Home Assistant child-device registry API.

The frontend test uses Node.js separately:

```bash
node --test tests/curbcharge-card.test.mjs
```

### Belgium snapshot memory benchmark

Run `python scripts/benchmark_belgium_snapshot.py` from the repository root with
the integration's runtime dependencies installed. It exercises discovery against
18 generated pages (18,000 sites, 72,000 EVSEs, 128.26 MiB of JSON), without
network requests. Unused synthetic publisher metadata pads the wire size to
approximate the national feed. Run the same script on both revisions.

On Windows/Python 3.14, comparing `4d8c4f2` with the compact snapshot cache:

| Traced Python allocations | Raw snapshot | Compact snapshot |
|---|---:|---:|
| Peak during discovery | 448.60 MiB | 117.71 MiB |
| Retained after discovery and GC | 373.02 MiB | 86.19 MiB |

These are `tracemalloc` measurements after runtime imports, not total process RSS
or a measurement inside Home Assistant. The workload uses static tariffs and an
empty bundled status publication; live payload shape, dynamic statuses, Python
allocator behavior, and host hardware affect actual memory use.

## HACS release smoke checklist

Run this on a clean Home Assistant instance for a full published release:

- [ ] Install the previous full release from the HACS default catalog, restart,
  and verify the integration sets up with the expected entities.
- [ ] Confirm the GitHub Release is published, `curbcharge.zip` is attached,
  and the downloaded ZIP passes the package validator.
- [ ] Upgrade to the target full release through HACS, restart, and verify the
  config entry, options, devices, and entity IDs are preserved without
  duplicates. Verify the bundled Lovelace card still loads.
- [ ] Record the Home Assistant version, source and target release tags, date,
  result, and any relevant logs in the release PR or issue. Remove credentials,
  coordinates, and personal data before attaching evidence.

HACS and Hassfest CI validate repository layout and metadata; they do not
replace this install/upgrade smoke test.

## Release ZIP packaging

The release package is a stdlib-built `dist/curbcharge.zip`. Its entries are
relative to the integration root: `manifest.json`, `__init__.py`, other runtime
modules, and the `translations/`, `brand/`, and `www/` directories.
HACS extracts release assets directly into `custom_components/curbcharge/`;
do not include a wrapper or `custom_components/curbcharge/` prefix in the ZIP.
Prefix stripping applies to repository source archives, not release assets.
The package tests reproduce direct release-asset extraction and verify the
installed files. The committed `www/curbcharge-card.js` is already the runtime
asset; there is no frontend build step.

Brand images live in `custom_components/curbcharge/brand/` because Home
Assistant 2026.3 and later serve custom-integration icons from the integration
itself through `/api/brands/integration/curbcharge/icon.png`. `icon.png` must be
256 by 256 pixels and `icon@2x.png` 512 by 512; `test_release_package.py`
enforces both. That pair is the complete set: a missing logo falls back to the
icon, and the square CurbCharge mark needs no separate `logo.png` or `dark_`
variant. Do not open a pull request against `home-assistant/brands`; it
auto-closes custom-integration submissions. The HACS dashboard still reads the
old brands CDN and therefore shows a placeholder tile until Home Assistant
2026.11 ([hacs/integration#5171](https://github.com/hacs/integration/issues/5171)).

Build and validate locally:

```bash
python3 scripts/release_package.py build
python3 scripts/release_package.py validate dist/curbcharge.zip
python3 -m unittest discover -s tests -p test_release_package.py
```

For a release tag, include `--tag vX.Y.Z` in either command. Validation checks
the ZIP layout and file inventory, manifest/tag version, JSON, Python syntax,
translations, card asset, and development-file exclusions. The inventory and
sizes are printed for review. The same ZIP built and validated by the tag
workflow is uploaded as a workflow artifact and attached to its draft GitHub
Release; it is not rebuilt for publication.

## Preparing a release

Home Assistant and HACS require a concrete version in `manifest.json`; do not
replace it with a template placeholder. To prepare a release, run the
**Release version** workflow from `main` and enter the intended GitHub tag,
such as `v0.1.2`. The workflow validates the tag, updates the manifest on a
`release/vX.Y.Z` branch, and provides a compare link for a pull request.

Review and merge that PR before creating a stable tag on `main`. Pushing the tag
runs `verify_tag`, which checks its exact commit SHA, manifest version, main
ancestry, and builds/validates `curbcharge.zip`. It then stages the exact
validated ZIP on a draft GitHub Release. The normal `test`, `hassfest`, and
`hacs` workflows also run for that tag. Publish the draft only after
`verify_tag`, `test`, `hassfest`, and `hacs` pass. Publishing triggers the
post-release verifier, which downloads and validates the attached asset. The
existing manual version-preparation job remains separately write-enabled to
push its reviewed manifest branch; tag artifact creation uses read-only
permissions, and only the draft-release job needs write permission.
The draft-release step checks out the tag to find the previous release range,
selects its repository through `GH_REPO`, and reuses the validated ZIP without
rebuilding it. New draft notes prepend a thank-you section for human PR authors
other than the repository owner whose merge commits are in the release range;
entries include PR titles and link their PRs and closing issues. Existing
drafts remain unchanged on retries.

The HACS ZIP settings are versioned with the selected release. Earlier source
releases remain unchanged and have no custom ZIP asset; the first release whose
`hacs.json` enables `zip_release` must include the matching `curbcharge.zip`
before it is published. Do not publish that release manually before the draft
asset is ready.

Before upgrading an installation, make a Home Assistant backup that includes
the configuration and `.storage`. If a published release causes a regression,
pause further promotion, document the affected version, and prepare a corrective
release with a new tag; never move or reuse a published tag. Restore the backup
if the previous installation state is needed, and do not downgrade across a
documented data migration unless the release notes confirm compatibility.
Published assets are immutable: do not replace `curbcharge.zip` on a public
stable release. Correct a bad release with a higher patch version.

### Recovering from the v0.6.0 ZIP layout error

The published v0.6.0 ZIP incorrectly nests the integration beneath
`curbcharge-release/custom_components/curbcharge/`. After extraction, Home
Assistant cannot find the integration-root manifest and may report
`Integration 'curbcharge' not found`.

Publish the corrected package in a new patch release (v0.6.1), following the
normal version-preparation PR, tag validation, and draft publication steps.
Do not replace the v0.6.0 asset or move its published tag. Back up Home Assistant,
then use HACS to upgrade to the corrective release (or redownload that version
if HACS already reports it installed), and restart Home Assistant. Do not delete
the CurbCharge config entry or edit `.storage`; packaging recovery does not
require recreating configuration. Verify the config entry, options, devices,
entity IDs, and bundled card using the smoke checklist above. Record the live
result separately; archive extraction tests cannot prove a real HACS upgrade.

## Versioning and upgrade compatibility

CurbCharge release tags use `vMAJOR.MINOR.PATCH`; `manifest.json` stores the
version without the `v`. The [Release version workflow](../.github/workflows/release-version.yml)
validates stable tags before preparing a manifest update.

While the project is pre-1.0:

- A patch release (`0.y.z`) is for fixes and maintenance and should not
  intentionally break existing behavior or stored configuration.
- A minor release (`0.(y+1).0`) is for features and should be additive where
  possible. Because CurbCharge is still 0.x, SemVer does not promise a stable
  public API; a minor release may contain a breaking change. Call it out with
  the existing [`breaking-change` release category](../.github/release.yml),
  explain its impact, and provide upgrade steps.
- After 1.0, patch and minor releases are backward-compatible; reserve major
  version bumps for intentional breaking changes.

Treat config-entry data and options, provider IDs, and station, device, and
entity unique IDs as persisted interfaces. Do not rename them casually. A
stored-data format change requires a versioned config-entry migration and
tests using an existing entry; identity changes need an explicit compatibility
and migration plan. Include required user actions in both the pull request and
release notes.

### 1.x compatibility contract

The supported 1.x compatibility surface is the documented behavior users and
automations can persist against:

- Config-entry identity, stored data/options, and `CONFIG_ENTRY_VERSION`.
- Provider IDs stored in existing entries.
- Station, site, device, and entity unique IDs registered by Home Assistant.
- Service names and documented service payload fields.
- Documented entity states, result/status codes, and attributes consumed by the
  bundled card, blueprints, and dashboard examples.

Within 1.x, patch and minor releases may add providers, entities, attributes,
and optional behavior, but must preserve existing identifiers and documented
meanings. They must not silently remove or repurpose a state, service field, or
card-consumed attribute. Required compatibility changes need a major version;
config-entry format changes also need a migration and tests against an existing
entry. Internal Python classes and coordinator implementation details are not
public APIs unless explicitly documented above.

The stability promise covers CurbCharge's behavior, not external provider
availability, source completeness, freshness, rate limits, or tariffs. Continue
to document provider-specific preview status, terms, and unknown-data limits.

## Provider architecture

`providers/base.py` defines provider errors and the normalized provider
contract; `models.py` holds immutable stations, connectors, tariffs, and
discovery settings. `providers/__init__.py` is the factory that selects a
backend by provider ID. `providers/ndw_nl.py` implements NDW, while
`providers/belgium.py`, `providers/finland.py`, `providers/nobil.py`,
`providers/switzerland.py`, `providers/luxembourg.py`,
`providers/lithuania.py`, and
`providers/afdc.py` keep source-specific behavior in their own adapters.
`providers/openchargemap.py` adds global, public/openly licensed directory
records with a user-supplied key and a bounded, shared one-hour query cache.
The provider-level country may be `None` for global coverage; station countries
come from individual records. Source/license fields and upstream truncation are
optional normalized metadata, preserving existing provider defaults.
Keep attribution in both station-summary and selected/recommendation payloads;
the bundled card displays it independently of detail visibility.
HACS's optional country restriction is omitted for global discoverability.
See [Open Charge Map source research](provider-research/openchargemap.md).
`coordinator.py` owns one provider update cycle, and `sensor.py`/
`binary_sensor.py` expose normalized data. Follow a provider's published terms
and limits, add synthetic fixtures and offline tests under `tests/providers/`,
and do not add live credentials or private
payloads to tests, issues, or logs.

Lithuania uses Via Lietuva's anonymous OCPI 2.3.0 public snapshot. The source
returns malformed `Link` pagination, so CurbCharge uses its measured numeric
offset/total contract and rejects incomplete or changing traversals. The
shared location snapshot has a five-minute minimum floor; tariffs cache for
15 minutes. The provider enforces 16 MiB of decompressed response bodies and
20 location pages, resolves cross-party tariff IDs only when unique within
the country, and leaves uncertain tax/timestamp data unresolved. User-facing
attribution and both source licences are documented in the
[user guide](usage.md#lithuania-via-lietuva) and
[source research](provider-research/lithuania.md).

Luxembourg uses Chargy's CC0, network-only KML snapshot through the keyless
data.public.lu resource redirect. Its parsed snapshot and minimum five-minute
download floor are shared across entries and connection validation. The final
redirect URL contains a publisher key and must never be retained or logged,
including in chained HTTP exceptions. Do not infer plug types from socket
numbers, HTML labels or power; prices and provider timestamps are absent.
See [Luxembourg source research](provider-research/luxembourg.md).

## Security and external tooling

Security fixes are supported for the latest stable CurbCharge release. Older
release backports are considered case by case; no response or backport timeline
is promised. Report privately using [SECURITY.md](../.github/SECURITY.md).

GitHub Actions are pinned by commit SHA and Dependabot reviews updates weekly.
The pinned HACS validator currently pulls its official `main` container image,
and Hassfest uses an official image without a version digest. Accept this
upstream-controlled freshness tradeoff for now; action SHA pinning does not
make those container contents hermetic. Reassess if upstream publishes stable
digests or a concrete integrity concern arises.

## Optional validation decisions

| Candidate | Decision | Rationale |
|---|---|---|
| Official HA container smoke | Defer | Current HA fixtures cover lifecycle behavior; exact archive checks are being added first. Reassess when a stable, isolated container runner is available. |
| HA beta | Advisory only after stable smoke | Do not increase the supported minimum or gate normal feature work on beta. |
| Branch coverage | Selective measurement | Protect changed critical branches; do not introduce a higher global threshold. |
| Browser/mobile/accessibility automation | Defer | Owner checks for keyboard, theme, narrow layout, and locales remain pending; automate only a demonstrated recurring gap. |
| CI caching/concurrency | Defer | Measure equivalent full runs before optimizing; never weaken required checks or cancel release validation. |
| Dependency review, CodeQL, dead-code tooling | Defer | Existing Dependabot, repository security controls, and required checks remain; add tools only for demonstrated value. |
| Frontend build/lint tooling | Reject for now | The card is one directly served JavaScript file with no runtime dependencies; Node tests are sufficient. |

The next-release HACS install/upgrade and `nb`/`sv` UI smoke checks have not
been run in this development environment. The owner-run locale gate remains
pending in [issue #257](https://github.com/matthijssn/ha_curbcharge/issues/257);
CI, archive validation, and source inspection are not substitutes for that
evidence.
