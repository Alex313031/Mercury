# Mercury localization

This guide explains translation ownership, workspace validation, language-pack
outputs, and resumable localized releases. For downloading localization sources
and running the commands, start with
[CLI.md](CLI.md#prepare-translations-and-generate-language-packs).

The [GitHub Actions workflow](GITHUB_ACTIONS.md#language-packs) prepares the
pinned workspace and publishes one flat XPI ZIP per selected platform, with
completion records and checksums. It reuses that set across CPU variants.

Examples run from the Mercury repository root in Bash unless stated otherwise.
On native Windows, use `py -3 mercury` and PowerShell environment syntax as
shown in [CLI.md](CLI.md#run-commands-and-get-help).

## Inputs and directories

[`release.json`](../release.json) pins Firefox and the separate Firefox
localization repository. The pinned Firefox file
`browser/locales/l10n-changesets.json` determines supported locales and their
platform membership; directory names alone are not a release allowlist.

The current baseline has 103 external locales, of which each desktop platform
uses 102. Linux and Windows use `ja`; macOS uses `ja-JP-mac`. `en-US` comes from
the Firefox source tree and is not part of the external-locale batch.

| Location | Purpose |
| --- | --- |
| `MOZ_SRC_DIR` | Firefox source checkout prepared with the intended Mercury profile |
| Localization source repository | Supplies the pinned l10n commit; preparation leaves it unchanged |
| `L10NBASEDIR` | Generated Mercury localization workspace, separate from the source repository |
| `--dest` | XPI or localized-package output, separate from the workspace and base package |

`l10n prepare` accepts a normal clone, linked worktree, or bare localization
repository containing the pinned commit. Its source HEAD need not be at that
commit: preparation creates a separate checkout at the pin. Uncommitted edits
in the source repository are not copied. **The destination must not exist**,
even as an empty directory.

Run `setup` first. Preparation checks the pinned Firefox commit, patches with
the `l10n-reference` role, Mercury branding, and the required reference messages.
It applies the checked-in translation catalog without calling an online
translation service, validates the generated Fluent resources, and writes
`.mercury-l10n.json`. Export the printed `L10NBASEDIR` value for later commands.

The workspace must remain a Git work-tree root at the pinned localization
commit. Its marker records locale/review metadata and hashes of the catalog,
generator, English references, and controlled resources, including per-message
review states and upstream fallbacks in adapted resources. Marker validation
checks those inputs again; editing marker metadata cannot promote a draft to
reviewed. Changes to these inputs require a newly prepared workspace.

## Translation ownership and review

Mercury uses the pinned upstream translations plus a small, checked-in delta.
Unchanged messages stay upstream-owned. Preparation does not translate the whole
Firefox catalog, contact translation services, or alter the source repository.
The generated workspace is a build input, not another translation repository to
maintain. All merging happens during preparation and packaging; there is no new
runtime translation layer.

[`l10n/translations.json`](../l10n/translations.json) contains exactly four
Mercury-owned messages for each of the 103 external locales:

| Message | Purpose |
| --- | --- |
| `mercury-about-project` | Independent-project statement and upstream credit |
| `mercury-logo-copyright` | Copyright notice specifically for Mercury logos |
| `desktop-action-open-temp-profile` | Mercury's Linux desktop action |
| `mercury-langpack-description` | Localized description of the Mercury language pack |

Each entry targets its own locale. There are no substitute-language targets or
English-fallback entries for these messages. All four must be present, and Fluent
syntax, required project links, brand references and metadata constraints must
validate. These checks cannot establish natural-language accuracy.

Review is recorded per message in the `reviewedMessages` object, with a named
reviewer, date, and SHA-256 digests of the exact English reference and translation.
A changed text invalidates its review. A locale has `reviewed` status only when
all four Mercury messages have valid records; otherwise its status is
`machine-draft`. These statuses describe the Mercury delta, not Mozilla's upstream
translations. `draftSources` records translation-generation provenance.
Use `mercury l10n locales review-status --translations l10n/translations.json`
for current counts, and retain its TSV with the release records. See the
[review workflow](#maintaining-translations-and-upgrading-firefox).

The catalog also records each Mercury message's exact English reference in
`sourceMessages`, keyed by resource path and message ID. Preparation fails when
those references change without a catalog update. Update only the affected
translations and clear their review records until reviewed again. Use new
`mercury-*` Fluent IDs when changing upstream meaning; the existing desktop-action
ID remains for compatibility. Do not copy unrelated upstream messages into the
delta catalog.

For the 12 legacy network-error messages with hard-coded product names, preparation
reuses the upstream translation and replaces the browser name only within that
explicit message list. Missing entries use the Mercury-branded English reference
and are reported separately. There are no stored network-error drafts to shadow
future upstream translations. Other missing upstream messages retain Firefox's
normal merge/runtime fallback behavior. This workflow does not promise an
entirely translated browser.

The current catalog schema is 6 and workspace marker schema is 11. Workspaces
with older schemas are rejected. Prepare a new workspace and use a new output
directory after a schema change; do not relabel old XPIs as newly generated ones.

### Mozilla product attribution

`about:preferences#moreFromMozilla` retains Mozilla's products, links, icons,
and translated descriptions. Page-scoped terms preserve each locale's official
Firefox names and grammatical attributes without changing Mercury's global
branding. Missing upstream terms fall back to the English reference and are
recorded in `upstreamFallbacks`.

The About dialog copies the locale's upstream `trademarkInfo` into a separate
`mercury-upstream-trademark` message, preserving the owner and wording. All 103
pinned locales provide that notice. Mercury's logo copyright is shown separately
in a Mercury-owned localized message explicitly limited to the logos. It does not
reassign Mozilla's marks or the entire browser's copyright to Mercury's maintainers. The independent-project statement remains a Mercury-owned translation.

Terms of Use and Privacy labels retain the names of their Mozilla destinations
where those external-service links are shown. Mercury's About dialog omits
Firefox's browser terms/privacy links and Mozilla fundraising/referral prompts.
It links to Mercury's [privacy notice](PRIVACY.md), reusing the unchanged upstream
translation of the generic “Privacy Notice” label. The notice itself is currently
English; this is separate from the four translated Mercury UI messages.
Keep upstream license notices and contributor credits; do not globally replace
Mozilla or Firefox, or imply endorsement. See [BRANDING.md](BRANDING.md).

## Choose the output mode

Use `--platform linux`, `windows`, or `macos` for the **target browser**, not the
host. The active `setup` profile must match it. Select exactly one of
`--all-locales`, `--locales LOCALE...`, or `--locales-file FILE`; a locale file
contains one identifier per line and allows `#` comments.

| Mode | Base package | Result |
| --- | --- | --- |
| `--langpacks-only` | Not required | One XPI per selected external locale |
| Full repack, without `--langpacks-only` | Matching recorded en-US package required | Localized application packages plus XPIs |
| Either mode with `--dry-run` | Not inspected | Validated locale plan; no generated packages |

Both real modes need a target selected with `setup` and its prepared tools.
The wrapper runs configure if the object directory has no `config.status`.
Language-pack-only mode runs `mach build langpack-<locale>` targets; it does not
rebuild the full browser or retrain PGO. The Python packaging action creates XPI
output directories, so a fresh object directory does not need the compiled
`config/nsinstall` host helper. Full repacks reuse the base's native
binaries, so each CPU/architecture variant needs its own matching base and
output directory.

Windows MSVC and macOS cross repacks use their selected locked environments
automatically. The wrapper supplies `MERCURY_L10N_REPACK=1` only to children,
disabling another PGO pass and automatic clobbering. Do not export it for base
builds. See [Windows](WINDOWS_CROSS.md) and [macOS](MACOS_CROSS.md)
cross-build requirements.

Before generation, the wrapper checks the configured target, object directory,
`MOZ_UI_LOCALE`, and `L10NBASEDIR`. It may rerun configure in localization mode
to select en-US and the validated workspace. After a full repack, it attempts
to restore en-US even if generation failed; restoration or final input-check
failures prevent a successful result.

Dry-run validates source preparation, locale selection, and the workspace
marker. Cross profiles still need their prepared environment. It neither
configures nor inspects the object directory, base package, or existing
artifacts, and does not certify readiness for a real repack.

## Full-repack base requirements

Produce the en-US base through `mercury build` followed by `mercury package`.
Pass its path with `--package`, or set `MERCURY_PACKAGE`. The archive and its
`.mercury.json` sidecar must match the selected source inputs, target, and CPU
profile. **Both remain required on `--resume`, even if every locale is already
complete.** Renaming an old package or copying another package's record cannot
satisfy these checks.

Windows requires the en-US ZIP; its EXE installer is an output, not an accepted
localization base. The wrapper passes the local base through `MOZ_ARTIFACT_FILE`;
it does not fetch a Mozilla CI browser artifact as a substitute.

Keep the base outside localization output and staging directories. A base that
overlaps fixed `dist/target.*` outputs, `dist/l10n-stage/`, `dist/xpi-stage/`, or
`--dest` is rejected, including path/link aliases. Copy the base **and its
sidecar** elsewhere before retrying. A nonconflicting `mercury-*` archive in
`dist/` remains usable; conflicting inputs are never moved automatically.

## Language packs and published artifacts

A new output directory may be absent or empty. The defaults are
`/tmp/mercury-langpacks-<platform>` and `/tmp/mercury-localized-<platform>` on
POSIX systems, or the corresponding system temporary directory on Windows.
Use an explicit `--dest` for release files and separate targets or variants.

XPIs are collected from Firefox's configured `PKG_LANGPACK_PATH`, not assumed
to be directly under `dist/`. For example, Windows can generate
`dist/win64/xpi/target.langpack.xpi`. The wrapper preserves a configured simple
package basename or uses `target`, then validates and names the published XPI:

```text
<dest>/
├── zh-CN/mercury-<version>.zh-CN.langpack.xpi
├── zh-TW/mercury-<version>.zh-TW.langpack.xpi
├── ...
├── SHA256SUMS
├── localization-manifest.tsv
├── mercury-inputs.json
└── .mercury-repackage.json
```

Full repacks additionally require these native outputs before publication:

| Target | Application outputs per locale |
| --- | --- |
| Linux | `target.tar.xz` |
| Windows | `target.zip` and `target.installer.exe` |
| macOS | `target.tar` or `target.dmg` |

The published application basename is
`mercury-<version>.<locale>.<platform-architecture-profile>` followed by the
archive suffix or `.installer.exe`. Both macOS cross profiles explicitly
select DMG; never rename a TAR file to DMG.

Language packs use `langpack-<locale>@mercury.alex313031.github.io`. Their names
use `Mercury — <native language name>` from Firefox's locale-name table, and their
descriptions use the Mercury delta translation. The manifest identifies
`Alex313031, gz83` as the publisher. Upstream translation-author and contributor
credits, including the original metadata license header, are retained separately
in `browser/mercury-langpack-metadata.ftl` inside the XPI. Those credits do not
identify Mozilla as the publisher of the modified package. Language packs contain
no CPU-specific native code and can be shared
among SSE3/SSE4/AVX/AVX2 builds of the same release and platform. Platform or
architecture resource conditions can differ; compare hashes and test the
relevant targets before deduplicating those outputs. Publish and update XPIs
with Mercury releases; Mercury does not use Firefox AMO langpack discovery.
The batch excludes `en-US`; a separate English XPI is an advanced manual build,
not an output of `--all-locales`.

Validation checks XPI structure/CRCs, extension identity, locale, resource
mappings, version, and application compatibility. It also checks the localized
description, translation credits, and the packaged project, logo copyright and
trademark notices against the prepared workspace, rejecting missing or stale
attribution. Both application packages and XPIs must contain the current Mercury
privacy notice, source instructions and MPL text. Applications carry them under
`distribution/`; XPIs carry them under `browser/`. Full packages also require
matching source stamp, BuildID, architecture, UI locale, and native browser/XUL
hashes from the en-US base. EXE and DMG inspection requires `7zz` or `7z` and
reads payloads without running installers. These checks do not certify signing,
notarization, installation, or target-OS behavior.

`[manifest N/102]` is inventory progress, not proof that XPIs were generated.
Check the exit status, the final summary, and `# overall=success` in the TSV.
An unsuccessful run can leave a manifest with incomplete entries and an empty
`SHA256SUMS`. Keep the TSV, checksums, input record, and hidden run-state file
with the artifacts. Publishing here means validating and naming local files;
it does not upload them.

The manifest separates Mercury review from upstream completeness:

| Column | Meaning |
| --- | --- |
| `mercury_messages` | `reviewed` only when all four Mercury messages are reviewed; otherwise `machine-draft` |
| `reviewed_mercury_messages` | Individually reviewed Mercury message IDs |
| `adapted_upstream_fallbacks` | Missing upstream messages/terms in the limited resources Mercury adapts |
| `upstream_reference_entries`, `upstream_missing_entries` | Counts from the generated XPI's upstream `coverage.json`, when present |

The upstream coverage index describes merge resources, not the number of English
strings users will see; it may include platform-inactive resources. Missing index
data, dry runs and incomplete artifacts say `not-recorded`, never zero. Preparation
fills the separately listed adapted-resource gaps before upstream merge runs, so
those entries are not counted again as missing in the merge index. Brand
substitutions and upstream missing translations are not translation review.
English remains the final runtime fallback for unavailable translations or packs.

## Resume and changed inputs

Repeat the interrupted command with `--resume` and the same destination.
The wrapper first requires a matching `.mercury-repackage.json`, then validates
artifact contents and recorded completion hashes. A valid-looking `target.*`
file without a matching completion record is not adopted. Known outputs for
incomplete locales are removed before regeneration.

Run identity includes source/profile inputs, base-package identity, workspace
marker, actual l10n Git HEAD and working-tree digest, normalized workspace and
object-directory paths, and packaging tools/templates. Changing these inputs
requires a new output directory; directories without the current provenance
records cannot be migrated by editing JSON or reusing old artifacts.

| Change | Required action |
| --- | --- |
| Catalog, generator, English references, or controlled resources | Prepare a new workspace and use a new output directory |
| Other localization workspace edits | Keep the pinned HEAD; use a new output directory |
| Workspace path, object-directory path, target/profile, or packaging tools | Use a new output directory; reconfigure/rebuild the matching target as needed |
| Browser source, compilation settings, or base package | Rebuild/repackage the base when its inputs changed; use a new output directory |
| Distributed notices only (`docs/PRIVACY.md`, `docs/SOURCE_CODE.md`, `LICENSE.md`) | Rerun `setup` and use a new output directory. Full repacks need a refreshed base build/package; `--langpacks-only` can regenerate XPIs without a browser build or base package. |

When only the distributed notices change, the existing localization workspace
can be reused if its marker remains valid; these notices are not translation
catalog or reference-message inputs. Both modes must start a new output batch,
because the source-input digest changes. Generating XPIs alone does not update
an application's build record or packages.

Uncommitted edits outside controlled resources can be recorded, but cannot
change during a run or between resumes. Do not commit the generated workspace:
its HEAD must remain at the pin. For full repacks, a missing or incompatible
base build record must be regenerated through the build/package wrappers; see
[BUILDING.md](BUILDING.md#build-records-and-input-changes).

## Debian, RPM, and portable outputs

`mercury deb` wraps an en-US Linux archive and requires a valid `L10NBASEDIR`
for translated desktop entries. For a separate language-pack DEB, use the
patched Firefox repackager with an already validated XPI and its matching
Linux base. This example runs from the Mercury root on a prepared native Linux
build; replace the input/output paths and use the same build number as the
base Debian package:

```bash
(
  set -eu
  mercury_root="$PWD"
  mercury_version="$(./mercury --version)"
  cd "$MOZ_SRC_DIR"
  ./mach repackage deb-l10n \
    --input-xpi-file /path/to/locale.langpack.xpi \
    --input-tar-file /path/to/mercury-en-US.tar.xz \
    --output /path/to/mercury-browser-l10n-LOCALE.deb \
    --version "$mercury_version" --build-number 1 \
    --templates "$mercury_root/packaging/debian-langpack" \
    --product mercury --package-name mercury-browser \
    --install-path usr/lib/mercury \
    --extensions-dir mercury/distribution/extensions
)
```

The XPI supplies the lower-case locale suffix. The result is
`mercury-browser-l10n-<locale>` with a dependency on the matching
`mercury-browser` Debian version. This direct mach command does not add the
DEB to the batch's manifest or create Mercury's package provenance records.
Debian host dependencies are listed in [BUILDING.md](BUILDING.md#prerequisites).

`mercury rpm` also requires a prepared `L10NBASEDIR` for localized desktop
entries, and reuses the same Mercury launcher and desktop-entry generator.
It accepts a recorded en-US Linux release archive and creates one base RPM;
language-pack RPM subpackages are not generated. Distribute matching standalone
XPIs separately. See the [RPM commands](CLI.md#find-packages-and-create-additional-formats).

Published localized Linux TAR.XZ and Windows ZIP archives can be passed to
`mercury portable`. Keep each archive in its locale subdirectory with the
parent input/run records. Conversion checks the selected Mercury source,
profile, sealed archive hash, BuildID, and native binaries. It does not need
the old l10n workspace, original base archive, or other locale files. A valid
published archive remains convertible after packaging-tool changes, although
resuming its localization run still requires matching tools. Portable output
receives its own sidecar; unpublished or unrecorded archives are rejected.

## Optional multi-locale packages

Firefox's `mach package-multi-locale --locales ...` can combine locales in one
larger application package. Use a separate prepared build tree with the correct
configured `L10NBASEDIR`; this command changes its staging files and packages
directly. Select locales using `mercury l10n locales list --platform TARGET`
with `--changesets` pointing to the pinned Firefox locale manifest, and inspect
`mach package-multi-locale --help` for the upstream options.

This manual route does not supply Mercury's batch validation, checksums,
completion records, or cross-tool environment automatically. It needs separate
validation and must not be treated as a recorded en-US base. Separate localized
packages and shared XPIs are the supported batch workflow; see
[RELEASING.md](RELEASING.md) for release assembly and target acceptance.

## Maintaining translations and upgrading Firefox

Before freezing release inputs or preparing a release localization workspace,
export a review sheet without preparing or compiling Firefox:

```bash
./mercury l10n locales review-status --translations l10n/translations.json \
  --output /path/to/mercury-review.tsv
```

A fluent speaker must check meaning, grammar, negation of affiliation/sponsorship/
endorsement, placeholders, overlay names and attribution. After that review, add
an entry under the locale's `reviewedMessages`, keyed by the message ID, with
`reviewer`, `reviewedAt` (YYYY-MM-DD), `sourceSha256` and `translationSha256`.
Use the exact digests in the sheet; never invent a reviewer or mark a draft
reviewed merely because a parser accepts it. The command rejects stale digests
and invalid/future dates. Existing translated text stays in `messages`.

After recording the reviews, check the selected release languages before
freezing the catalog and running `l10n prepare`:

```bash
./mercury l10n locales review-status --translations l10n/translations.json \
  --locales zh-CN zh-TW --require-reviewed
```

Omit `--locales` to check all 103 languages. `--require-reviewed` exits nonzero
until every selected message has a valid review record. Draft preparation and
local packaging remain available. This check verifies records, not the reviewer's
identity or language proficiency. Prepare a fresh workspace and output directory
after updating the catalog; editing marker metadata alone cannot promote a draft.
Review-record edits also change the catalog hash, even when translated text is
unchanged. Recheck the frozen catalog before publication without modifying it;
if a correction is needed, regenerate the affected localization outputs.

For a Firefox upgrade, use the new source's `l10n-changesets.json` to update
`release.json` with matching Firefox and localization pins. Recheck locale/platform
membership, reference patch roles, the narrowly scoped brand substitutions and
upstream trademark/product terms. Unchanged upstream messages automatically use
the new pinned translations. Update `sourceMessages` and the affected delta
translations only when Mercury's English wording changes; remove obsolete delta
messages and clear review records for changed translations. Never update the
English snapshot alone merely to bypass the preparation check.

Prepare fresh workspaces and outputs, then verify language-pack installation,
locale switching and restart, About and network-error text, desktop actions,
and Mozilla product attribution on the target systems. Artifact validation
alone does not establish translation quality or runtime compatibility.
