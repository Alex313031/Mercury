# Mercury documentation

For a first build, start with the command guide and check the build reference
for dependencies. For cross-compilation, also follow the target platform guide.
Firefox and localization revisions are pinned in [release.json](../release.json).

## Getting started

- [Command guide](CLI.md): environment setup, source preparation, build profiles,
  compilation, packaging, and language-pack commands.
- [Build reference](BUILDING.md): host dependencies, PGO/LTO, parallelism,
  build records, and package validation.
- [System requirements](SYSTEM_REQUIREMENTS.md): runtime platform baselines,
  CPU profiles, and compatibility checks for choosing a release variant.
- [Firefox Git setup](GIT_SETUP.md): checkout requirements, revision selection,
  source cleanup, and build-tree isolation.

## Cross-compilation and releases

- [GitHub Actions](GITHUB_ACTIONS.md): hosted builds for all release variants,
  SDK transfer, Linux DEB/RPM, XPI bundles, caches, and build artifacts.
- [Windows cross-compilation](WINDOWS_CROSS.md): Linux-hosted MSVC toolchain,
  official PGO, CPU profiles, packaging, and download caches.
- [macOS cross-compilation](MACOS_CROSS.md): Linux-hosted Intel and Apple silicon
  builds, SDK/PGO inputs, DMG packaging, and offline caches.
- [Localization](LOCALIZATION.md): translation ownership, language packs,
  localized packages, and resuming interrupted repackaging.
- [Releasing](RELEASING.md): release variants, artifact assembly, validation,
  and provenance.

## Development and maintenance

- [Patches and source overlays](PATCHES.md): patch roles, application,
  product-owned files, extension policy checks, and generated assets.
- [Branding and attribution](BRANDING.md): independent project identity,
  upstream notices, third-party service names, and release review.
- [Privacy notice](PRIVACY.md): local data, third-party connections and contact.
- [Source code and licences](SOURCE_CODE.md): corresponding source access,
  release source records, and retained component notices.
- [Preferences and policies](PREFERENCES.md): configuration sources, effective
  values, feature constraints, and upgrade maintenance.
- [Debugging](DEBUGGING.md): development profiles, native and browser UI
  debugging, logging, and existing tests.
