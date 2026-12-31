# Releasing Mercury

This guide covers release selection, artifact assembly, and target-system
acceptance. For command tutorials, use [CLI.md](CLI.md); for dependencies and
build-record requirements, use [BUILDING.md](BUILDING.md).

[GitHub Actions](GITHUB_ACTIONS.md) can build the complete browser matrix,
Linux DEB/RPM packages, and one XPI bundle per platform. Windows and macOS use
Linux cross builds; a macOS runner exports the SDK. Separate workflows regenerate
branding and installer inputs. The commands below remain the local assembly
route. Both routes leave target-system acceptance and publication to the release
maintainer.

## Release model

Build one `en-US` base for each platform/CPU variant being published. The full
configured release matrix contains **11 base variants**:

| Target | CPU variants | Base packages from `mercury package` |
| --- | --- | --- |
| Linux x86-64 | SSE3, SSE4, AVX, AVX2 | `.tar.xz` |
| Linux ARM64 | ARMv8-A with Cortex-A72 tuning | `.tar.xz` |
| Windows x86-64 | SSE3, SSE4, AVX, AVX2 | Application `.zip` and full `.installer.exe` |
| macOS Intel | AVX2 | `.dmg` with the cross profile; native format depends on configuration |
| macOS Apple silicon | Apple M1 baseline | `.dmg` with the cross profile; native format depends on configuration |

Native and Linux-hosted cross builds are alternative routes for the same
Windows or macOS variants. Record the selected route; their binaries are not
assumed to be identical. Debug profiles are development inputs, and no Windows
ARM64 browser profile is configured. See
[profile selection](CLI.md#choose-a-build-profile) and
[runtime requirements](SYSTEM_REQUIREMENTS.md) for exact flags and CPU features.

All release profiles enable LTO. Linux releases default to official PGO and
Thin cross-language LTO, using locked x86-64 host tools for either Linux target.
Local Linux PGO is optional and requires a host that can run the target browser.
Windows native/cross releases consume official PGO with full cross-language
LTO; macOS native/cross releases use architecture-specific official PGO with
Thin cross-language LTO. Native builds use checked native compilers and SDKs;
the Linux cross deployments provide their own tools and SDKs. Local C/C++ PGO
training is optional for native Windows/macOS as well as Linux. Official-profile
builds do not run a local training pass. See
[optimization policy](BUILDING.md#optimization-and-cpu-profiles).

Choose either or both localization outputs:

- **English bases plus language packs:** publish the base packages and matching
  XPIs. Language-pack generation needs a configured target, but no base archive.
- **Localized applications:** repackage each variant's recorded English base
  into localized application packages plus XPIs. The native browser binaries
  are reused; there is no separate C++/Rust build or PGO training per language.

The selected subset of targets, variants, formats, and locales should be stated
in the release notes. Configured profiles are not evidence that all variants
have passed a build or runtime validation.

## Freeze inputs and isolate variants

Before building, select an audited Mercury revision and review these inputs
as one release set:

- [release.json](../release.json): Firefox version, source commit, and l10n commit.
- [Patches and overlays](PATCHES.md): product changes, branding, policies,
  and generated installer resources.
- [Build profiles](../mozconfigs/) and the
  [Linux](../build-config/linux.json),
  [Windows](../build-config/windows-cross.json) or
  [macOS](../build-config/macos-cross.json) toolchain locks used by the build.
- [Localization inputs](LOCALIZATION.md#inputs-and-directories): translation
  catalog, generator, and patched English references.
- [Privacy notice](PRIVACY.md), [source instructions](SOURCE_CODE.md), MPL text,
  and retained upstream/component notices. Update the source instructions when
  changing the pinned Firefox or localization revision.

For releases that include external locales, select them and complete their
[translation reviews](LOCALIZATION.md#maintaining-translations-and-upgrading-firefox)
before preparing the localization workspace. Check the records and save a review
sheet, replacing the example locales with the release selection:

```bash
./mercury l10n locales review-status --translations l10n/translations.json \
  --locales zh-CN zh-TW --require-reviewed \
  --output /path/to/staging/translation-review.tsv
```

Omit `--locales` to check the entire external-locale catalog. Current review
counts come from this command, not from a status snapshot in this guide. Once
the selected messages pass, commit and freeze the release inputs, including
review records, before preparing the workspace and building. Adding a review
record later changes the catalog hash and requires a new localization workspace
and output directory. Draft preparation remains available for development.

Use separate Firefox checkouts or worktrees for concurrent variants. Set
`MOZ_SRC_DIR` explicitly for each command sequence. All release profiles have
separate object directories for the platform, route, and variant and can be switched
sequentially in one checkout; they still share its mozconfig and sources.
Other profiles may share a default object directory. Do not switch or build
profiles concurrently in one checkout.

Keep release staging outside the Firefox checkout and separate each variant's
files. Switching profiles within the same Firefox revision does not require
`source sync`. Source cleanup can discard work and artifacts; see
[GIT_SETUP.md](GIT_SETUP.md#cleanup-scope) before using it.

Prepare the localization workspace once from the pinned l10n repository and a
prepared Firefox checkout, then set `L10NBASEDIR`. The workspace can be reused
for the same release across variants whose localization inputs match.
Recreate it when its controlled inputs change, following
[LOCALIZATION.md](LOCALIZATION.md#resume-and-changed-inputs).

## Build and stage English bases

Prepare the host and deploy the selected locked tools first:
[Linux](CLI.md#build-linux-releases-with-official-pgo),
[native Windows/macOS](CLI.md#build-native-windows-and-macos-releases),
[Windows cross](WINDOWS_CROSS.md), or [macOS cross](MACOS_CROSS.md). A successful tool
check or configure run does not replace compilation and packaging.

For each variant, run preparation, build, and packaging through the wrappers.
For example, Linux AVX, from the Mercury repository root in Bash:

```bash
export MOZ_SRC_DIR=/path/to/firefox-linux-avx
./mercury linux prepare
./mercury setup --linux --check
./mercury setup --linux
./mercury build
./mercury package
```

Substitute the chosen profile for **both** setup commands. Native Windows
uses `py -3 mercury`; see [command invocation](CLI.md#run-commands-and-get-help).
The setup check validates preparation inputs; it does not certify a completed
build or usable cross toolchain.

A successful build writes `mercury-build.json` in its object directory.
Packaging requires a matching record, verifies the embedded product identity
and native binaries, and writes `<package>.mercury.json` beside each package.
Preserve the build record for release records and copy each package **with its
sidecar** into the appropriate staging directory.

Use the exact output paths printed by `mercury package`; unrelated files in
`dist/` are not release packages. Native package names may omit the CPU variant.
Use a distinct `MOZ_SIMPLE_PACKAGE_NAME` when packaging, or retain separate
variant directories. If renaming a base archive, rename its sidecar to
`<new-package-name>.mercury.json` too, without editing its recorded contents.
Never change a file extension to claim a different package format.

Both macOS cross profiles explicitly create DMGs. Native developer builds may
produce TARs; configure actual DMG packaging if a release requires DMGs. The
current workflow omits Windows certificate signing and macOS Developer ID
signing/notarization. Preserve any technically required macOS ad-hoc signing
and verify launch behavior on the target OS.

## Generate localization outputs

Keep `MOZ_SRC_DIR` on the matching variant and `L10NBASEDIR` on the prepared
workspace. `--platform` describes the **target**, not the host. Use an explicit
destination outside the source tree for each variant and output mode.

For full localized applications, pass the staged English base:

```bash
./mercury l10n repack --platform linux --all-locales \
  --package /path/to/staging/base/linux-x86_64-avx/mercury-base.tar.xz \
  --dest /path/to/staging/localized/linux-x86_64-avx
```

The base and its sidecar must match the selected source, target, and CPU
profile. Windows requires the application ZIP, not the EXE. Keep bases outside
localization staging/output directories; inputs overlapping fixed
`dist/target.*` outputs are rejected. Full repacks produce the platform's
application formats listed above plus an XPI for each selected external locale.

For language packs without localized application archives:

```bash
./mercury l10n repack --platform linux --all-locales --langpacks-only \
  --dest /path/to/staging/langpacks/linux-x86_64
```

Use the corresponding configured targets for Windows and macOS. A language
pack can be shared across CPU tuning variants of the same release, platform,
and architecture. Generate separately for other platform/architecture pairs;
compare XPI hashes and validate those targets before deduplicating. macOS uses
`ja-JP-mac` where Linux and Windows use `ja`. XPI basenames contain version and
locale but no target tag, so keep separate output trees until sharing is verified.

Use `--locales` or `--locales-file` for a subset. `--all-locales` selects the
supported external locales for the target and excludes `en-US`.
`MERCURY_L10N_REPACK` is managed by the wrapper's child processes; do not export
it for base builds.

Require a zero exit status, the successful final summary, and
`# overall=success` in `localization-manifest.tsv`. Manifest progress alone does
not prove that XPIs or application packages exist. Preserve the complete output
tree and its records. On interruption, repeat the same command with `--resume`;
full repacks still require the original base and sidecar. Changed inputs need
a new destination. See [LOCALIZATION.md](LOCALIZATION.md) for validation,
resume rules, and the optional multi-locale route.

The localization manifest records Mercury review per message in
`reviewed_mercury_messages`. Every external locale must supply all four Mercury
delta messages; newly generated drafts are not automatically reviewed. The
`adapted_upstream_fallbacks` column reports gaps in the small set of upstream
resources Mercury adapts. Upstream coverage counts come from the XPI's merge
index and say `not-recorded` if unavailable; they are not a count of visible
English text. Preserve these records with the artifacts. Check independent-project
and trademark wording with native speakers before claiming translation review.

## Optional Debian, RPM, and portable formats

These commands wrap already compiled packages. Select the matching source and
profile with `MOZ_SRC_DIR`; conversion does not change the CPU baseline.

| Format | Producer and inputs | Output records |
| --- | --- | --- |
| Debian `.deb` | `mercury deb`: recorded Linux en-US archive plus a prepared `L10NBASEDIR` for desktop translations | The wrapper does not generate a new package sidecar; retain the input records and validate/checksum the DEB separately. |
| RPM `.rpm` | `mercury rpm`: recorded Linux en-US release archive plus a prepared `L10NBASEDIR` for desktop translations | A new `.mercury.json` sidecar with source-package provenance, CPU variant, RPM tool version, dependencies and payload inventory digest |
| Linux portable `.zip` | `mercury portable`: recorded Linux application TAR | A new `.mercury.json` sidecar |
| Windows portable `.zip` | `mercury portable`: recorded Windows application ZIP | A new `.mercury.json` sidecar |

Portable conversion accepts either an English base with its sidecar or a
validated localized archive with its parent localization records. It does not
accept EXE installers, DMGs, DEB or RPM packages. The output includes a launcher
and creates a separate `USER_DATA` directory on first use.

Debian architecture is detected from the packaged ELF binaries; a conflicting
`DEB_ARCH` is rejected. CPU variants use the same Debian package identity and
are alternatives, not parallel installations. Use distinct output filenames.
Commands and dependencies are in
[additional package formats](CLI.md#find-packages-and-create-additional-formats)
and [BUILDING.md](BUILDING.md#prerequisites).

RPM packages use the `mercury-browser` name and `/usr/lib/mercury` installation
directory, with a `/usr/bin/mercury-browser` launcher. Their Release field records
the build number and CPU variant. Keep variants in separate publication channels;
package-manager architecture checks do not enforce SSE3/SSE4/AVX/AVX2 support.
The current command creates an unsigned base RPM, not language-pack subpackages.
Keep matching XPIs separate. Validate package dependencies, install/upgrade/remove,
desktop integration and launch behavior on each supported RPM distribution;
successful repackaging alone does not establish Fedora or openSUSE compatibility.

## Source availability and notices

Export the committed release inputs selected above into a new directory outside
the checkout:

```bash
./mercury source export /path/to/staging/sources-162.0.2
```

For Mercury releases, publish the resulting source TAR, `SOURCE-RECORD.json` and
`SHA256SUMS` alongside the matching binaries. This record format is a project
convention; [SOURCE_CODE.md](SOURCE_CODE.md) distinguishes it from licence
obligations. The record identifies the exact Mercury, Firefox and localization
commits. Keep the pinned upstream sources accessible to recipients,
or distribute their source archives too. Include any additional Firefox or
localization changes made outside the recorded Mercury recipe. A generic link to
the latest branch or a build checksum is not a substitute for corresponding source.

Export rejects uncommitted public changes and excludes known private paths such
as `mozconfigs/ga`. Audit tracked files before committing: this is not a general
secret scanner. Do not add SDKs, downloaded toolchains, signing keys, credentials
or browser profiles to the release source archive. Nothing is uploaded by this
command, and the export does not assert that an arbitrary binary matches it.

Setup copies the privacy notice, source instructions and MPL text into the
application's `distribution/` directory. Language packs carry the same files in
`browser/`. Package validation rejects missing or stale notices. The About dialog
links to Mercury's privacy notice; `about:license` and upstream translation credits
remain available. These distributed notices are build inputs: changing them
requires updated preparation and, for application packages or full localized
repacks, refreshed base build/package records. If only these notices changed,
`--langpacks-only` needs `setup` and a new XPI output directory, without a full
browser build. Follow the [input-change rules](BUILDING.md#build-records-and-input-changes)
for workspace reuse and other changes.
Verify the hosted notice URL before publishing each release.

## Keep release records

| Artifact set | Records to retain |
| --- | --- |
| English bases | Each `<package>.mercury.json` plus the corresponding `mercury-build.json` |
| Localization batches | `mercury-inputs.json`, `.mercury-repackage.json`, `localization-manifest.tsv`, and `SHA256SUMS`, together with the locale directories |
| Portable packages | Each output's `.mercury.json`, retaining the original package records |
| Debian packages | The input archive and provenance, packaging parameters, and output checksums |
| RPM packages | The RPM and its `.mercury.json`, matching base archive/provenance, localization inputs and target-distribution validation results |
| Corresponding sources | Mercury source TAR, `SOURCE-RECORD.json`, source checksums, pinned upstream source access, and any additional downstream edits |
| Acceptance | Translation review TSV and reviewer records; OS/CPU, package hashes, tester, date and result for each runtime check |

Keep localization directory structure and filenames intact when archiving a
batch, including the hidden `.mercury-repackage.json` file. Its records refer
to specific artifacts; collecting only the visible XPIs loses resume and
conversion metadata. Language-pack names can collide between target batches,
so do not flatten unverified outputs into one directory.

Local records and hashes provide traceability, not signer authentication or
runtime acceptance. Missing or stale records must be regenerated through the
appropriate wrappers. See
[build records and input changes](BUILDING.md#build-records-and-input-changes)
for changes that require rebuilding, repackaging, or a new localization run.

## Validate and publish

Before uploading the selected release artifacts:

Repeat the translation review check from
[input freezing](#freeze-inputs-and-isolate-variants) for the same selected locales
and unchanged catalog. If it needs corrections, update the inputs and regenerate
the affected localization outputs before publication. Fluent validity alone does
not establish the accuracy of attribution in each language.

1. Match release pins, source changes, CPU profiles, toolchain locks, build
   records, and package sidecars to the audited Mercury revision. Keep English
   bases separate from localized outputs.
2. Check the requested artifact matrix and localization manifests for missing
   or incomplete outputs. Verify checksums against the files actually staged.
3. Install and launch each published variant and package family on its target
   OS and compatible CPU. `mercury check-simd --profile PROFILE` checks the x86
   machine on which it runs; a cross-build host's result does not validate the
   target. ARM64 needs target-system checks too.
4. Check fresh and existing profiles, locale switching and restart, About and
   network-error pages, and package-specific behavior. For Debian, check desktop
   entries and the temporary-profile action; for portable ZIPs, check the
   launcher and separate user-data directory. Inspect application/installer/icons,
   first-run screens, Settings and developer tools; verify the privacy link,
   packaged notices, external-product attribution, text wrapping, keyboard access,
   screen readers and right-to-left text. Capture actual network connections with
   the reviewed default configuration and compare them with the privacy notice.
5. Inspect the actual signing state and record target-OS launch results. State
   the absence of certificate signing and notarization accurately; payload
   inspection with `7zz`/`7z` does not certify these properties.
6. Generate and publish checksums for all final uploaded packages and metadata.
   Localization `SHA256SUMS` files cover their own batch artifacts, not the
   entire release. Include provenance sidecars, localization review status and
   corresponding source records. Check that recipients can obtain each source
   snapshot without privileged credentials.
7. Tag the audited Mercury commit and publish the selected artifacts with notes
   describing variants, minimum requirements, validation results, and known
   limitations. Uploading and release publication are manual steps in the
   current workflow.

A successful build, package check, or localization manifest is one validation
stage. Record target-system acceptance separately against the actual artifact
hashes, with the tester, date, environment and result. Keep unexecuted checks
marked pending in those release records; this guide is not an acceptance report.
