# Mercury command guide

Use `mercury` to prepare Firefox sources, select a build profile, build Mercury,
and create packages or language packs. Firefox and localization revisions are
pinned in [`release.json`](../release.json).

Examples use Bash and run from the Mercury repository root. Replace example
paths with your own. Install Git and Python 3 first; see
[BUILDING.md](BUILDING.md) for host and packaging dependencies.

## Run commands and get help

```bash
cd /path/to/Mercury
./mercury --help
./mercury --version
./mercury setup --help
./mercury l10n repack --help
```

`--version` only prints the pinned Firefox version. It does not update sources.
Running `mercury`, `mercury source`, or `mercury l10n` without a subcommand
prints help.

From another directory, use the absolute entry-point path:

```bash
python3 /path/to/Mercury/mercury setup --linux --check
```

No Python package installation or `PYTHONPATH` setting is needed. Relative
file arguments are relative to your current working directory.

On native Windows, use `py -3 mercury` from PowerShell in the repository root:

```powershell
$env:MOZ_SRC_DIR = 'C:\mozilla-source\firefox'
$env:MOZ_MAKE_FLAGS = '-j8'
py -3 mercury --help
```

## Set directories and parallelism

Set these variables in the shell where you run Mercury:

```bash
export MOZ_SRC_DIR=/path/to/firefox
export MOZ_MAKE_FLAGS="-j8"
```

`MOZ_SRC_DIR` is the Firefox Git checkout root, separate from Mercury. Eight
jobs is an example: choose a limit suitable for your memory and workload.
Leave `MOZ_MAKE_FLAGS` unset for automatic parallelism.

| Variable | Purpose and default |
| --- | --- |
| `MOZ_SRC_DIR` | Firefox checkout; defaults to `$HOME/firefox` on Linux/macOS or `C:\mozilla-source\firefox` on Windows. |
| `MOZ_MAKE_FLAGS` | Make parallelism, for example `-j8`. |
| `MERCURY_WINDOWS_ROOT` | Windows cross-tool deployment; defaults to `$HOME/.mozbuild/mercury-windows`. |
| `MERCURY_MACOS_ROOT` | macOS cross-tool deployment; defaults to `$HOME/.mozbuild/mercury-macos`. |
| `L10NBASEDIR` | Workspace created by `mercury l10n prepare`; required for localization and Debian packaging. |
| `MERCURY_PACKAGE` | en-US base archive used when a full `l10n repack` omits `--package`. |
| `FIREFOX_REVISION` | Source revision override for porting work; leave unset for normal release builds. |

Keep custom deployment-root settings consistent between shells. Cross-build
commands supply their locked compiler, SDK, and PGO environment automatically;
normal use does not require exporting `CC`, `CXX`, SDK paths, or
`MERCURY_L10N_REPACK`. Let `setup` select the active mozconfig.

## Prepare and build a native release

For the first Linux build, obtain the pinned Firefox checkout and install its
build prerequisites:

```bash
./mercury bootstrap --linux
```

Bootstrap can download tools and ask configuration questions. On native macOS
or Windows, use `--mac` or `--win` instead. These options describe the host;
Linux-to-Windows builds still start with `--linux`.

Check the inputs, install the Linux AVX profile, then build and package:

```bash
./mercury setup --linux --check
./mercury setup --linux
./mercury build
./mercury package
```

`setup --check` checks the pinned checkout, patches, and required inputs without
changing the checkout. It does not install a profile or run configure. `setup`
applies patches, copies branding, and installs the selected mozconfig. `build`
performs the browser build and records its inputs; `package` requires that
completed build record and creates the platform output.

For later builds from the same prepared checkout, repeat `build` and `package`.
After changing patches or configuration, rerun `setup` with the intended
profile before building. On native macOS, select `--mac` or `--mac-arm`; on
native Windows, select `--win` or another native Windows profile below.

To launch a completed native development build:

```bash
./mercury run
```

This invokes `mach run`; it is not a cross-platform runtime test. The `build`,
`run`, and `package` wrappers accept no extra arguments other than `--help`.

## Choose a build profile

Pass exactly one profile to `setup`. With no profile, it selects Linux AVX.
`--check` can be combined with any profile.

| Target | Release profiles | Debug profile |
| --- | --- | --- |
| Native Linux x86-64 | `--sse3`, `--sse4`, `--linux` (AVX), `--avx2` | `--debug` (AVX) |
| Native Linux ARM64 | `--arm64` (`--raspi` is an alias) | None |
| Native Windows x86-64 | `--win-sse3`, `--win-sse4`, `--win` (AVX), `--win-avx2` | `--win-debug` (AVX) |
| Windows x86-64 from Linux | `--win-msvc-cross-sse3`, `--win-msvc-cross-sse4`, `--win-msvc-cross` (AVX), `--win-msvc-cross-avx2` | `--win-msvc-cross-debug` (AVX) |
| Native macOS | `--mac` (Intel AVX2), `--mac-arm` (ARM64) | None |
| macOS from Linux | `--mac-cross` (Intel AVX2), `--mac-arm-cross` (ARM64) | None |

For example, select Windows AVX2 after deploying the cross tools:

```bash
./mercury setup --win-msvc-cross-avx2 --check
./mercury setup --win-msvc-cross-avx2
```

Switching profiles within the same Firefox version does not require
`source sync`. Windows MSVC and macOS cross profiles have separate object
directories. Other profiles can share a default object directory; use separate
checkouts or worktrees when preserving their builds. Never build or switch
multiple profiles concurrently in one checkout: they share its mozconfig and
source files.

## Build Windows releases on Linux

Use a Linux x86-64 host and a bootstrapped Firefox checkout. Deploy the locked
toolchain, Microsoft SDK, and official PGO inputs, then select a profile:

```bash
./mercury windows prepare
./mercury windows check
./mercury setup --win-msvc-cross
./mercury build
./mercury package
```

The default cross release is AVX. Substitute another `--win-msvc-cross*`
profile for SSE3, SSE4, AVX2, or Debug. Release profiles use official PGO and
full cross-language LTO; Debug uses neither.

To validate configure for all five variants before building:

```bash
./mercury windows configure --variant all
```

This applies source preparation and runs compiler probes, but does not build
the browser. It leaves AVX selected. Use `--variant sse3`, `sse4`, `avx`,
`avx2`, or `debug` to configure one variant.

`windows prepare` reuses verified cached downloads. `windows check` checks
installed inputs and tools; `windows env` prints shell exports for manual tool
use. `--root DIRECTORY` applies to that `windows` command only. Export
`MERCURY_WINDOWS_ROOT` to keep a custom root for subsequent build, package,
and localization commands. See [Windows cross-builds](WINDOWS_CROSS.md) for
prerequisites, download caches, and validation requirements.

## Build macOS releases on Linux

Use a Linux x86-64 host. Prepare the locked tools, SDK, and both PGO profiles:

```bash
./mercury macos prepare
./mercury macos check
./mercury setup --mac-cross
./mercury build
./mercury package
```

This builds Intel AVX2. Use `setup --mac-arm-cross` for ARM64. The profiles
consume architecture-specific official PGO, use Thin cross-language LTO, and
explicitly select DMG output.

To validate configure for both architectures:

```bash
./mercury macos configure --arch all
```

It leaves Intel x64 selected. Use `--arch x64` or `--arch arm64` to configure
one architecture. `macos env` requires an explicit architecture, for example
`./mercury macos env --arch arm64`. Use `--root DIRECTORY` or
`MERCURY_MACOS_ROOT` for a custom deployment root.

See [macOS cross-builds](MACOS_CROSS.md) for SDK selection, deployment targets,
DMG tools, and signing/target-system validation requirements.

## Find packages and create additional formats

`mercury package` prints the output path and writes a `.mercury.json` provenance
record beside each verified package. Keep that record with the package.

| Selected target | Package output |
| --- | --- |
| Linux | Compressed TAR archive |
| Windows | ZIP and full EXE installer |
| macOS cross profiles | DMG |
| Native macOS | TAR or DMG, according to the effective configuration |

Outputs are in the active object directory's `dist/` directory;
`dist/package_name.txt` identifies the primary package. Cross-build object
names are `obj-mercury-win-msvc-{sse3,sse4,avx,avx2,debug}` and
`obj-mercury-macos-{x64,arm64}` under the Firefox checkout.

To make a portable ZIP, keep the matching checkout/profile selected and use
its recorded Linux TAR or Windows ZIP:

```bash
./mercury portable /path/to/mercury-windows.zip \
  --output "$HOME/mercury-windows-portable.zip"
```

A localized input must remain in its published locale directory with the
parent localization records. See [LOCALIZATION.md](LOCALIZATION.md).

For a Debian package, select the matching Linux profile, prepare the
localization workspace described below, and set `L10NBASEDIR`:

```bash
./mercury deb /path/to/mercury-linux.tar.xz \
  --output "$HOME/mercury-browser.deb"
```

This requires an en-US base archive and its `.mercury.json` record, plus the
Debian dependencies in [BUILDING.md](BUILDING.md). `DEB_ARCH` overrides
archive-based architecture detection; `DEB_BUILD_NUMBER` defaults to `1`.

## Prepare translations and generate language packs

First select the intended browser profile with `setup`. This example assumes
the Windows cross profile above is selected. `--platform` describes the target
browser, even when the host is Linux.

Obtain the separate [Firefox localization repository](https://github.com/mozilla-l10n/firefox-l10n)
at the commit pinned by Mercury. For a new local source repository, run this
from the Mercury root; the subshell stops if reading or fetching the revision
fails:

```bash
(
  set -eu
  l10n_revision="$(python3 -c 'import json; print(json.load(open("release.json"))["l10n"]["commit"])')"
  git init "$HOME/firefox-l10n"
  git -C "$HOME/firefox-l10n" fetch --depth=1 \
    https://github.com/mozilla-l10n/firefox-l10n.git "$l10n_revision"
  git -C "$HOME/firefox-l10n" checkout --detach "$l10n_revision"
)
```

Skip the download if you already have a localization Git repository containing
the pinned commit. Create a separate Mercury translation workspace:

```bash
./mercury l10n prepare "$HOME/firefox-l10n" "$HOME/mercury-l10n"
export L10NBASEDIR="$HOME/mercury-l10n"
```

The destination must not already exist; choose a new directory when preparing
again. Preparation preserves the source repository and validates the generated
resources. Keep the workspace separate from the XPI output directory.

Preview the locale selection without generating packages:

```bash
./mercury l10n repack --platform windows \
  --all-locales --langpacks-only --dry-run
```

Generate one XPI per supported external locale:

```bash
./mercury l10n repack --platform windows \
  --all-locales --langpacks-only \
  --dest "$HOME/mercury-langpacks-windows"
```

This needs a configured target and its tools, but no base ZIP or `--package`.
It runs language-pack build targets, may update configure, and does not rebuild
the full browser or retrain PGO. XPIs appear in locale subdirectories;
`SHA256SUMS` and `localization-manifest.tsv` describe the results. Check the
exit code and `# overall=success`: manifest progress alone does not mean that
language packs were generated.

Replace `--all-locales` with `--locales zh-CN zh-TW ja de fr` for a subset, or
use `--locales-file FILE` with one locale per line. Exactly one selection method
is required. Linux and macOS targets use `--platform linux` and
`--platform macos` with matching active profiles. XPIs can be shared by CPU
tuning variants of the same release, platform, and architecture. Compare hashes
and validate targets before deduplicating across platforms or architectures.

To produce localized application packages as well as XPIs, omit
`--langpacks-only` and supply the matching recorded en-US base:

```bash
./mercury l10n repack --platform windows \
  --locales zh-CN zh-TW \
  --package /path/to/release/mercury-windows.zip \
  --dest "$HOME/mercury-localized-windows"
```

Windows full repacks require a ZIP, not an EXE. Keep the base and its
`.mercury.json` record outside localization output and staging directories;
copy a base named `dist/target.*` elsewhere before repacking.

For a new run, the destination directory must not exist or must be empty. For
an interrupted run, repeat the same command with `--resume` and the same
destination. Resume requires unchanged inputs and tooling. After changes to
translation generation or reference resources, prepare a new workspace and
choose a new output directory. Packaging tool changes also require a new
output directory. See [LOCALIZATION.md](LOCALIZATION.md) for integrity checks,
translation review states, and release details.

## Inspect CPU and localization support

Run the CPU check on the machine that will run the browser:

```bash
./mercury check-simd --list-profiles
./mercury check-simd --profile avx2
```

This checks x86-64 CPU/OS instruction-set support. A cross-build host's result
does not establish compatibility on the target machine.

List a target's locales directly from the pinned Firefox source:

```bash
./mercury l10n locales list \
  --changesets "$MOZ_SRC_DIR/browser/locales/l10n-changesets.json" \
  --platform windows --include-en-us
```

`l10n locales` also provides workspace validation and translation preparation
helpers. `l10n artifacts` provides inventory, publication, and resume helpers.
Normal release workflows use `l10n prepare` and `l10n repack`, which supply the
required inputs to those helpers. Use their `--help` output for direct use.

## Restore or update Firefox sources

**Source restoration discards Firefox checkout changes. Stop builds and save
changes and artifacts first.** These commands do not clean the Mercury repository.

| Command | Result |
| --- | --- |
| `./mercury source sync` | Fetch and restore the pinned stable base, then bootstrap. |
| `./mercury source reset` | Restore the current revision without fetching or bootstrapping. |
| `./mercury source clean` | Restore the exact pinned commit and remove all untracked/ignored source-tree outputs, without fetching or running mach. |
| `./mercury source tip` | Fetch and restore the development branch, normally `origin/main`, then bootstrap. |

For a completely fresh build with the existing toolchains, preview and then
clean the checkout:

```bash
export MOZ_SRC_DIR=/path/to/firefox
./mercury source clean --dry-run
./mercury source clean
```

`clean` removes all source-tree object directories, packages, build records,
and the installed mozconfig. It uses the local commit pinned in `release.json`,
ignores `FIREFOX_REVISION`, and detaches HEAD without moving existing branches.
External toolchains, SDKs, PGO, caches, object directories, and exported packages
are retained; `git clean` does not force-delete nested repositories. Overlapping
toolchain or localization paths are rejected before cleanup. See
[full cleanup](GIT_SETUP.md#full-cleanup-with-existing-toolchains) for details.

`reset`, `sync`, and `tip` instead remove non-ignored untracked files and clobber
only the active object directory; other object directories and mozconfig can
remain.

After restoration, rerun `setup` with the intended profile. Do not use these
commands just to change CPU variants. A development revision or
`FIREFOX_REVISION` override still needs matching release pins and migrated
patches before Mercury can build it. See [GIT_SETUP.md](GIT_SETUP.md).

## Command reference

Run `./mercury <command> --help` for accepted arguments.

| Command | Purpose |
| --- | --- |
| `bootstrap` | Obtain Firefox sources and install host build prerequisites. |
| `setup` | Validate/apply patches and branding, and select a build profile. |
| `windows` | Prepare, check, configure, or print the Windows cross environment. |
| `macos` | Prepare, check, configure, or print the macOS cross environment. |
| `build` | Build the selected profile and record its inputs. |
| `run` | Launch the recorded development build through `mach run`. |
| `package` | Create and validate the target platform's native packages. |
| `deb` | Wrap a recorded Linux base archive as a Debian package. |
| `portable` | Create a portable ZIP from a recorded Linux or Windows package. |
| `check-simd` | Check x86 CPU and OS support for a Mercury profile. |
| `source sync` | Restore the stable Firefox base. |
| `source reset` | Discard changes and restore the current Firefox revision. |
| `source clean` | Restore pinned Firefox and remove all source-tree outputs; supports `--dry-run`. |
| `source tip` | Restore a Firefox development branch. |
| `l10n prepare` | Create a validated Mercury translation workspace. |
| `l10n repack` | Generate localized packages or language-pack XPIs. |
| `l10n locales` | Inspect locales and manage translation workspaces. |
| `l10n artifacts` | Inspect, publish, and record localization artifacts. |
