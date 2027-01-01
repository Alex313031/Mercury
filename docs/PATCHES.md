# Mercury patches and source overlays <img src="assets/patches.png" width="32">

Mercury applies focused patches and product-owned files to the Firefox commit
pinned in [`release.json`](../release.json). This guide documents their ownership
and maintenance. For preparation commands and profile selection, see
[CLI.md](CLI.md#choose-a-build-profile).

## Patch manifest and roles

[`patches/manifest.json`](../patches/manifest.json) defines application order for
[`patches/firefox/`](../patches/firefox/). Every `.patch` file must appear exactly
once; missing, duplicate, or unlisted files are rejected. Keep the stable path
when upgrading Firefox and use Git history for older patch sets.

`mercury setup` checks the pinned HEAD, required inputs, and patch applicability
before making changes. It applies pending patches in manifest order and skips
patches whose reverse-apply check shows they are already installed. Every patch
is applied, including entries with an empty `roles` list.

`setup --check` performs the preparation checks without applying patches,
copying overlays, or installing a mozconfig. It can succeed with pending
patches; it does not certify an already prepared checkout or run configure.

Changing a patch that is already applied does not migrate the checkout to the
new version. If `setup --check` reports a conflict, save changes and artifacts,
restore the pinned Firefox baseline, and apply the new patch set. See
[source restoration](CLI.md#restore-or-update-firefox-sources) for cleanup scope.

Roles identify related changes and support specialized consumers:

| Role | Current use |
| --- | --- |
| `l10n-reference` | `l10n prepare` selects these patches and requires them to be applied before reading English reference messages |
| `localized-repackage` | Groups changes needed by localized archives, installers, and XPIs; `l10n repack` currently requires the full patch manifest |
| `debian-repackage` | Identifies Debian repackager changes; `mercury deb` currently requires the full patch manifest |
| `windows-sfx` | The Windows SFX rebuild workflow selects exactly one patch for the self-extractor resources |

The full-manifest checks used by build and packaging wrappers are implemented
in [`configured_checkout`](../mercury_tools/firefox_build.py). Roles do not
limit what `setup` applies.

## Current patches

The following table follows manifest order:

| Patch | Purpose |
| --- | --- |
| [mercury-default-preferences.patch](../patches/firefox/mercury-default-preferences.patch) | Mercury preference defaults; see [PREFERENCES.md](PREFERENCES.md) |
| [mercury-customizable-ui.patch](../patches/firefox/mercury-customizable-ui.patch) | Toolbar defaults and UI migrations |
| [mercury-app-branding.patch](../patches/firefox/mercury-app-branding.patch) | Launcher title, About identity/links, settings icons/support, and removal of Firefox's alternate Windows icon collection |
| [mercury-onboarding-branding.patch](../patches/firefox/mercury-onboarding-branding.patch) | Mercury loading logo and reduced-motion-aware pulse; updates SCSS and both packaged CSS copies |
| [mercury-distribution-policy.patch](../patches/firefox/mercury-distribution-policy.patch) | Package policies, privacy notice, source instructions and MPL text in `distribution/` |
| [mercury-build-configuration.patch](../patches/firefox/mercury-build-configuration.patch) | Branding, product options, Firefox-compatible UA name, and Mercury profile directory |
| [mercury-default-bookmarks.patch](../patches/firefox/mercury-default-bookmarks.patch) | Default toolbar bookmarks |
| [mercury-windows-installer.patch](../patches/firefox/mercury-windows-installer.patch) | Installer branding, reinstall/reset identity, MSIX color, and removal of the Mozilla uninstall-survey UI |
| [mercury-localization.patch](../patches/firefox/mercury-localization.patch) | English Mercury delta messages, separate upstream trademark notice, and scoped network-error branding |
| [mercury-mozilla-products-branding.patch](../patches/firefox/mercury-mozilla-products-branding.patch) | Scoped Mozilla/Firefox terms for the More from Mozilla settings page |
| [mercury-lto-tuning.patch](../patches/firefox/mercury-lto-tuning.patch) | Raise the Clang ThinLTO import instruction limit |
| [mercury-avx-runtime-detection.patch](../patches/firefox/mercury-avx-runtime-detection.patch) | Retain the AVX helper when BMI/BMI2 still need runtime detection |
| [mercury-skia-avx2-compatibility.patch](../patches/firefox/mercury-skia-avx2-compatibility.patch) | Require FMA, F16C, BMI, and BMI2 before selecting Skia's stronger AVX2 baseline at compile time |
| [mercury-snappy-avx2-compatibility.patch](../patches/firefox/mercury-snappy-avx2-compatibility.patch) | Use Clang's BMI2 feature macro for clang-cl instead of inferring BMI2 from AVX2; retain Snappy's generic fallback when BMI2 is disabled |
| [mercury-git-source-provenance.patch](../patches/firefox/mercury-git-source-provenance.patch) | Generate source metadata from normalized Git origin and exact HEAD |
| [mercury-devtools-branding.patch](../patches/firefox/mercury-devtools-branding.patch) | Mercury icon for the local `about:debugging` runtime; retain remote browser/channel icons |
| [debian-package-identity.patch](../patches/firefox/debian-package-identity.patch) | Debian application/langpack identities, installation paths, and localized desktop entries |
| [mercury-plugin-container-branding.patch](../patches/firefox/mercury-plugin-container-branding.patch) | Windows `plugin-container.exe` company metadata |
| [mercury-langpack-identity.patch](../patches/firefox/mercury-langpack-identity.patch) | Mercury XPI names/IDs, localized descriptions, runtime constants, and language fallback lookup |
| [mercury-langpack-standalone.patch](../patches/firefox/mercury-langpack-standalone.patch) | Let the Python langpack action create its output directory without a redundant call to the compiled `nsinstall` host helper |
| [mercury-profileserver-software-rendering.patch](../patches/firefox/mercury-profileserver-software-rendering.patch) | Force software WebRender during local PGO training |
| [mercury-windows-sfx-branding.patch](../patches/firefox/mercury-windows-sfx-branding.patch) | Windows self-extractor branding and minimum-OS message |

Some patches keep optional upstream paths consistent with Mercury's identity,
including MSIX and crash-reporter language-pack lookup. Their presence does not
enable those release formats or features: current profiles disable the crash
reporter, and the primary Windows release workflow produces ZIPs and full EXE
installers. Supported outputs are described in [RELEASING.md](RELEASING.md).

See [BRANDING.md](BRANDING.md) before changing names or logos. Upstream copyright
notices and real Mozilla service names are separate from Mercury's product
identity; a global Firefox/Mozilla replacement is inappropriate.

## Firefox source overlays

[`mercury_tools/setup.py`](../mercury_tools/setup.py) owns the `FILE_OVERLAYS`
and `DIRECTORY_OVERLAYS` allowlists. These are the complete source mappings:

| Mercury source | Firefox destination |
| --- | --- |
| `docs/PRIVACY.md` | `browser/app/distribution/mercury-privacy.md` |
| `docs/SOURCE_CODE.md` | `browser/app/distribution/mercury-source.txt` |
| `LICENSE.md` | `browser/app/distribution/mercury-license.txt` |
| `app/mercury.exe.manifest` | `browser/app/mercury.exe.manifest` |
| `app/module.ver` | `browser/app/module.ver` |
| `app/distribution/policies.json` | `browser/app/distribution/policies.json` |
| `other-licenses/7zstub/firefox/7zSD.Win32.sfx` | `other-licenses/7zstub/firefox/7zSD.Win32.sfx` |
| `other-licenses/7zstub/firefox/7zSD.ARM64.sfx` | `other-licenses/7zstub/firefox/7zSD.ARM64.sfx` |
| `other-licenses/7zstub/firefox/setup.ico` | `other-licenses/7zstub/firefox/setup.ico` |
| `browser/branding/mercury/` | `browser/branding/mercury/` (whole directory) |

`setup` replaces the branding directory as a unit, removing stale destination
files. Other overlays are copied individually. Keep edits in the Mercury
sources because rerunning setup overwrites their Firefox destinations.
There is no recursive overlay of the parent `app/`, `browser/`, or
`other-licenses/` trees.

`app/module.ver` supplies product-owned Windows version metadata; preserve its
ASCII branding fields and compatible encoding. Firefox's build rules consume
the Mercury executable manifest and generate the remaining application metadata
from upstream templates. Product changes to other upstream files belong in
focused patches rather than copied source files.

## Policy, configuration, and release inputs

The extension dependency record
[`app/distribution/extensions-lock.json`](../app/distribution/extensions-lock.json)
accompanies `policies.json`. During setup, Mercury checks its schema and hash
formats and requires the policy's installation URL list to match the lock in
order. Setup does not download XPIs or verify their bytes against these hashes.
The lock itself is not copied into Firefox; update it together with extension
policy changes.

After patches and overlays, setup copies the selected `mozconfigs/` file to
Firefox's root `mozconfig`, and `mozconfigs/ga` to the root `ga`. These are
separate configuration inputs. CPU tuning and optimization policy belong in
mozconfigs; cross-toolchain inputs belong in `build-config/`. See
[BUILDING.md](BUILDING.md) for their build-record requirements.

[`packaging/`](../packaging/) templates and portable launchers are consumed
when assembling packages and are not source overlays. The external translation
catalog [`l10n/translations.json`](../l10n/translations.json) is applied to a
separate localization workspace. Locale sets come from the pinned Firefox
changesets file; review states and Mozilla product attribution are documented
in [LOCALIZATION.md](LOCALIZATION.md).

## Generated branding and installer inputs

Normal builds consume the checked-in artwork, macOS catalogs/icons, and
Windows SFX binaries. Changing an editable design or resource patch does not
regenerate those files automatically.

| Inputs and outputs | Rebuild workflow |
| --- | --- |
| `macos/AppIcon.icon` to `Assets.car` within the Mercury branding tree | [rebuild-macos-assets-car.yml](../.github/workflows/rebuild-macos-assets-car.yml) |
| `macos/{LegacyAppIcon,DocumentIcon,DiskIcon}.iconset` to the three ICNS files | [rebuild-macos-legacy-icons.yml](../.github/workflows/rebuild-macos-legacy-icons.yml) |
| Pinned Firefox 7zstub source, `windows-sfx` patch, and `setup.ico` to both SFX binaries | [rebuild-windows-sfx.yml](../.github/workflows/rebuild-windows-sfx.yml) |

These workflows are manually dispatched. They validate and upload generated
artifacts with provenance; they do not commit replacements to the repository.
Review the output, update the checked-in inputs and their provenance together,
and verify their appearance or installer behavior on the target platform.

Source mapping, formats, and regeneration details are maintained beside the
assets in the [branding source notes](../browser/branding/mercury/source/README.md),
[macOS icon notes](../browser/branding/mercury/macos/README.md), and
[Windows SFX notes](../other-licenses/7zstub/firefox/README.mercury).
Rebuild SFX inputs when the underlying 7zstub source or Mercury resource inputs
change, and preserve the upstream `LegalCopyright=Mozilla` field. The SFX notes
record any resource-only corrections and the exact hashes covered by each build
attestation. The self-extractor used by the full EXE installer is separate from
Firefox's optional downloading stub installer, which Mercury does not enable.

## Maintaining the patch set

1. Start from the Firefox commit selected by `release.json`. For an upgrade,
   rebase or replace product changes against the new upstream files and remove
   changes now supplied upstream.
2. Keep the patch directory and manifest in sync, including application order
   and roles. Choose a patch for an upstream code change and an explicit overlay
   for an independently maintained product file.
3. Preserve patch bytes and line endings. Existing Windows resource patches
   include Git binary deltas; the repository's
   [`.gitattributes`](../.gitattributes) keeps patch files at LF. Preserve those
   deltas and the target resources' encoding when rebasing.
4. Run `setup --check` with the intended profile to check preparation inputs.
   Apply setup and perform compilation, packaging, and target-runtime checks
   separately; a clean patch check is only one stage of validation.
5. Regenerate affected derived assets, update their provenance, and review
   configuration, packaging, and localization inputs affected by the change.
   Changes to localization references require a fresh workspace; build and
   artifact reuse rules are in [BUILDING.md](BUILDING.md#build-records-and-input-changes).

Source restoration commands can discard local changes and build output; see
[GIT_SETUP.md](GIT_SETUP.md#cleanup-scope) before restoring a prepared tree.
