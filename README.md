# Mercury Browser

<img src="browser/branding/mercury/default256.png" alt="Mercury logo" width="128">

Mercury is an independent fork of the [Firefox browser](https://www.mozilla.org/en-US/firefox/), with
CPU-specific build profiles, compiler optimizations, and customized defaults.
It is maintained by Alex313031, gz83 and contributors, and is not affiliated
with, sponsored or endorsed by Mozilla.

It aims to be a Firefox counterpart to [Thorium](https://github.com/Alex313031/Thorium),
a [Chromium](https://www.chromium.org/) fork.

This repository contains Mercury's patches, branding, and build tools. Firefox
sources are prepared in a separate checkout. [release.json](release.json) pins
the Firefox version, source commit, and localization commit used by the tools.

Build profiles cover Linux and Windows x86-64, Linux ARM64, and Intel and Apple
silicon macOS. Check the [system requirements](docs/SYSTEM_REQUIREMENTS.md) when
choosing a package and CPU variant.

## Building <img src="docs/assets/build_light.svg#gh-dark-mode-only" alt=""> <img src="docs/assets/build_dark.svg#gh-light-mode-only" alt="">

Run from the Mercury repository root:

```bash
./mercury --help
./mercury --version
```

On native Windows, use `py -3 mercury` in PowerShell. `--version` prints the
pinned Firefox version; it does not identify the latest published Mercury
release.

Follow the [command guide](docs/CLI.md) for environment setup, Firefox bootstrap,
profile selection, building, packaging, and language packs. Host dependencies
and optimization policy are in the [build reference](docs/BUILDING.md).

The [GitHub Actions guide](docs/GITHUB_ACTIONS.md) covers hosted builds for all
11 release variants, Linux DEB/RPM, and multilingual XPI bundles. Windows and
macOS are cross-compiled on Linux; a macOS runner supplies the locked SDK.

For a fresh build using existing toolchains, see
[full source cleanup](docs/GIT_SETUP.md#full-cleanup-with-existing-toolchains).
`./mercury source clean --dry-run` previews the files to remove.

Linux releases default to official Firefox PGO. Run `./mercury linux prepare`
to deploy the matching tools and training data, then select a profile and build.
See the [Linux tutorial](docs/CLI.md#build-linux-releases-with-official-pgo)
for x86-64/ARM64 targets and optional local training.

Native Windows and macOS releases also use official PGO by default. Follow
the [native build tutorial](docs/CLI.md#build-native-windows-and-macos-releases)
to prepare the matching profile and check the native compiler environment.

Linux x86-64 hosts can also cross-compile
[Windows](docs/WINDOWS_CROSS.md) and [macOS](docs/MACOS_CROSS.md) packages using
locked toolchains and official PGO inputs. Validate the resulting packages on
their target operating systems before release.

Linux archives can also be wrapped as DEB or RPM packages, or portable ZIPs,
without recompiling. See [additional package formats](docs/CLI.md#find-packages-and-create-additional-formats).

## Patches <img src="docs/assets/patches.png" alt="" width="28">

The [patch manifest](patches/manifest.json) lists the Firefox patches in
application order. The [patch guide](docs/PATCHES.md) explains patch roles,
source overlays, and generated assets; [preferences and policies](docs/PREFERENCES.md)
describes the product defaults and their limits.

The [documentation index](docs/README.md) links the full set of guides,
including source management, localization, release assembly, and debugging.

## Credits and license

Mercury draws on work from [LibreWolf](https://gitlab.com/librewolf-community),
[Waterfox](https://github.com/WaterfoxCo/Waterfox),
[Ghostery](https://github.com/ghostery/user-agent-desktop), and
[Betterfox](https://github.com/yokoffing/Betterfox).

See [LICENSE.md](LICENSE.md) for the Mozilla Public License 2.0. Third-party
files retain their own license and attribution notices.
The [documentation build icons](docs/assets/README.md) are derived from Google's
Material Icons and use the Apache License 2.0.

Mozilla, Firefox and the Firefox logo are trademarks of Mozilla.org in the U.S.
and other countries. See the [branding guide](docs/BRANDING.md) for the distinction
between Mercury branding, upstream credits, and references to external services.
See the [privacy notice](docs/PRIVACY.md) for data handling and contact, and
[source code and licences](docs/SOURCE_CODE.md) for release source access.
