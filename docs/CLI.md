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
| `MERCURY_LINUX_ROOT` | Linux tool/PGO deployment; defaults to `$HOME/.mozbuild/mercury-linux`. |
| `MERCURY_NATIVE_ROOT` | Native Windows/macOS PGO storage; defaults to `$HOME/.mozbuild/mercury-native`. |
| `MERCURY_PGO_MODE` | Linux and native Windows/macOS release PGO: `official` (default) or `local`; keep the same value for build, packaging, and localization. Linux-hosted Windows/macOS cross builds always use their locked official PGO. |
| `MERCURY_WINDOWS_ROOT` | Windows cross-tool deployment; defaults to `$HOME/.mozbuild/mercury-windows`. |
| `MERCURY_MACOS_ROOT` | macOS cross-tool deployment; defaults to `$HOME/.mozbuild/mercury-macos`. |
| `L10NBASEDIR` | Workspace created by `mercury l10n prepare`; required for localization and DEB/RPM desktop translations. |
| `RPM_BUILD_NUMBER` | Positive RPM release number; defaults to `1`. The selected CPU variant is appended to the RPM Release field. |
| `MERCURY_PACKAGE` | en-US base archive used when a full `l10n repack` omits `--package`. |
| `FIREFOX_REVISION` | Source revision override for porting work; leave unset for normal release builds. |

Keep custom deployment-root settings consistent between shells. Official Linux
and cross-build commands supply their locked compiler, SDK/sysroot, and PGO
environment automatically. Native Windows/macOS commands use checked host
compilers and official PGO; their SDKs come from native Firefox bootstrap/Xcode.
Normal use does not require exporting `CC`, `CXX`, SDK paths, or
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

On Linux x86-64, check the inputs, install the Linux AVX profile, then build
and package:

```bash
./mercury setup --linux --check
./mercury linux prepare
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
After changing a mozconfig or an overlay file, rerun `setup` with the intended
profile before building. If you change a patch that is already applied, `setup`
does not migrate the old patch automatically. Run `setup --check` with the
intended profile; if it reports a conflict, save your changes and artifacts,
restore the pinned Firefox baseline, then rerun `setup`. See
[source restoration](#restore-or-update-firefox-sources) for cleanup scope.

Native Windows/macOS also need the
[native PGO preparation](#build-native-windows-and-macos-releases) below before
selecting `--win`, `--mac`, or `--mac-arm`.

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
| Linux x86-64 | `--sse3`, `--sse4`, `--linux` (AVX), `--avx2` | `--debug` (AVX) |
| Linux ARM64 | `--arm64` (`--raspi` is an alias) | None |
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
`source sync`. All release profiles have separate object directories for their
route and variant. Debug profiles can share a default object directory; use separate
checkouts or worktrees when preserving their builds. Never build or switch
multiple profiles concurrently in one checkout: they share its mozconfig and
source files.

## Build Linux releases with official PGO

On a Linux x86-64 host, deploy the pinned compilers, Linux sysroots, and Firefox
profile before building. This supports both x86-64 and ARM64 targets:

```bash
./mercury linux prepare
./mercury linux check
./mercury setup --linux
./mercury build
./mercury package
```

Select `--sse3`, `--sse4`, `--avx2`, or `--arm64` instead of `--linux` for
another release variant. The default `MERCURY_PGO_MODE=official` consumes the
locked `merged.profdata` and `en-US.log`, with cross-language PGO and ThinLTO.
It skips the instrumented build and local training, but still compiles and
links each final variant. Firefox's pinned Linux x86-64 and ARM64 release
tasks use the same ordinary instrumentation profile; this is not CS-PGO.

`linux prepare` verifies download sizes and SHA-256 hashes, reuses matching
Windows/macOS download caches when possible, and installs inputs under
`$MERCURY_LINUX_ROOT/toolchains/<lock-hash>/`. Its default root is
`$HOME/.mozbuild/mercury-linux`. `linux check` checks installed PGO hashes,
profile readability, compiler versions, target Rust libraries, and sysroot
headers without configuring or compiling Firefox. Use `--arch x64` or
`--arch arm64` to limit target-library checks. A passed check is not a completed
browser build or a runtime/performance result.

Use `--root DIRECTORY` for a single `linux` command, or export
`MERCURY_LINUX_ROOT` for a persistent custom location outside the Firefox
checkout. `linux env` prints shell exports for direct tool use; the normal
build, package, run, and localization wrappers supply the environment for you.
After changing the Firefox release pin, update `build-config/linux.json` with
matching task/run IDs, hashes, and toolchains before preparing again. Cache
the artifacts: Taskcluster downloads have expiration dates.

For local training, use a fresh shell without manually exported locked-tool
settings and keep this selection for the whole build/package sequence:

```bash
export MERCURY_PGO_MODE=local
./mercury setup --linux
./mercury build
./mercury package
```

This uses the host's bootstrapped tools and `MOZ_PGO=1` to build an instrumented
browser, run training, and build the final browser. It retains the existing
C/C++ PGO and LTO policy; it does not enable Rust PGO. The host must run the
selected architecture and CPU instructions. Native ARM64 hosts use this mode
with `setup --arm64`; the locked official tools themselves run on x86-64.
Debug remains independent of this setting and uses neither PGO nor LTO.

Changing PGO modes requires a rebuild before packaging. Return to the default
with `unset MERCURY_PGO_MODE`. Mercury records the mode and, for official PGO,
the lock, installation receipt, and actual profile/JAR-log hashes. Localized
packages reuse the recorded base without another training pass.

## Build native Windows and macOS releases

Native release profiles also default to official cross-language PGO. The four
Windows variants share the locked Windows profile and use full cross-language
LTO. macOS x64 and ARM64 consume their own locked profiles and use Thin
cross-language LTO with LLVM's `ld64.lld`, selected by `--enable-linker=lld`.
These native object directories are separate from the Linux cross builds.

First bootstrap the pinned Firefox checkout **on the target host**, including
its native Clang and platform SDK prerequisites. Install the matching Rust
alongside any existing toolchains; do not change your global Rust default.
For the current release, native checks require Clang/LLVM **22** and
Rust **1.95.0** using LLVM 22. LLVM major-version compatibility is checked;
this does not assert byte-identical compilers to Mozilla's Linux cross tools.
Actual compiler versions and executable hashes are recorded with the build.

On Windows x86-64, from PowerShell after `py -3 mercury bootstrap --win`:

```powershell
rustup toolchain install 1.95.0 --profile minimal
py -3 mercury native prepare --target windows
py -3 mercury native check --target windows
py -3 mercury setup --win
py -3 mercury build
py -3 mercury package
```

Use `--win-sse3`, `--win-sse4`, or `--win-avx2` to select another Windows
release variant. On an Apple silicon Mac, after `./mercury bootstrap --mac`:

```bash
rustup toolchain install 1.95.0 --profile minimal
./mercury native prepare --target macos-arm64
./mercury native check --target macos-arm64
./mercury setup --mac-arm
./mercury build
./mercury package
```

On an Intel Mac, substitute `macos-x64` for the target and `--mac` for the
setup profile. Native checks require the matching operating system and CPU
architecture. Use the Linux cross commands for builds hosted on Linux.

`native prepare` downloads only the PGO archive, checks its size and SHA-256,
and installs `merged.profdata` and `en-US.log`. It reuses matching Windows/macOS
cross-download caches when available and works on any host. To prepare all
three data sets without running target tools:

```bash
./mercury native prepare --target all
```

The data lives under `$MERCURY_NATIVE_ROOT/<target>/<input-hash>/`, defaulting
to `$HOME/.mozbuild/mercury-native`. Use `--root DIRECTORY` for one command,
or export `MERCURY_NATIVE_ROOT` across build/package/localization commands.
The source and profile pins come from `build-config/windows-cross.json` and
`build-config/macos-cross.json`; there is no second PGO version list to update.
Preparation requires Python with `tarfile.data_filter` support.

`native check` validates the files, native Clang/Rust compatibility, target Rust
libraries, and profile readability. It does not compile, configure, or certify
the SDK or packaging environment. The wrappers select Clang from
`$MOZBUILD_STATE_PATH/clang/bin` (default `$HOME/.mozbuild/clang/bin`) and locate
Rust 1.95.0 through Rustup. An explicit `RUSTC` path must meet the same version
requirements. Other native tools and SDKs remain managed by Firefox bootstrap
and the platform's development tools; Linux cross binaries are not reused.

Optional local training uses the same `MERCURY_PGO_MODE=local` switch as Linux.
Use `$env:MERCURY_PGO_MODE = 'local'` in PowerShell or
`export MERCURY_PGO_MODE=local` in Bash, and keep it set for build, package,
and localization. This enables `MOZ_PGO=1` on native macOS as well as Windows,
with C/C++ training and the existing local LTO defaults, without Rust PGO.
The selected browser must run on the training machine. Debug profiles remain
without PGO or LTO. Changing modes requires rebuilding the base browser.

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

Use a Linux x86-64 host. Obtain an SDK bundle from the macOS runner as described
in [the SDK guide](MACOS_CROSS.md#prepare-and-check-the-deployment), then prepare
the locked tools, SDK, and both PGO profiles:

```bash
./mercury macos prepare --sdk-bundle /path/to/macos-sdk \
  --sdk-sha256 HASH_FROM_THE_SDK_JOB_SUMMARY
./mercury macos check
./mercury setup --mac-cross
./mercury build
./mercury package
```

After the first import, `macos prepare` reuses the current deployment without
bundle arguments. [GitHub Actions](GITHUB_ACTIONS.md) handles the export/import
automatically. This builds Intel AVX2. Use `setup --mac-arm-cross` for ARM64. The profiles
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
names include `obj-mercury-linux-{sse3,sse4,avx,avx2,arm64}`,
`obj-mercury-win-msvc-{sse3,sse4,avx,avx2,debug}`, and
`obj-mercury-macos-{x64,arm64}` under the Firefox checkout.
Native Windows releases use `obj-mercury-native-win-{sse3,sse4,avx,avx2}`;
native macOS releases use `obj-mercury-native-macos-{x64,arm64}`.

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
Debian dependencies in [BUILDING.md](BUILDING.md). Architecture is detected from
the archive. Optional `DEB_ARCH` explicitly selects an architecture that must
match that detection; a conflicting value is rejected. `DEB_BUILD_NUMBER`
defaults to `1`.

When creating ARM64 DEBs on an amd64 Debian host, provision target runtime
libraries for dependency scanning. For Debian 13 or later:

```bash
sudo dpkg --add-architecture arm64
sudo apt update
sudo apt install --no-install-recommends \
  libc6:arm64 libgcc-s1:arm64 libstdc++6:arm64 \
  libgtk-3-0t64:arm64 libasound2t64:arm64 \
  libdbus-glib-1-2:arm64 libx11-xcb1:arm64
```

On Debian 12, use `libgtk-3-0:arm64` and `libasound2:arm64` instead of the two
`t64` package names. The configured APT repositories must offer ARM64 packages.
These packages provide the target libraries and their dpkg dependency metadata;
the Firefox compiler sysroot cannot replace that metadata. Reuse the existing
browser TAR and rerun `mercury deb` after provisioning. An ARM64-native Debian
packaging environment can also supply these libraries without adding a foreign
architecture. A packaging host newer than the intended runtime baseline may
produce stricter dependencies; validate on the distributions you support.

To create an unsigned RPM from a recorded Linux en-US archive, keep the matching
release profile selected and set `L10NBASEDIR` to a prepared translation
workspace. The command uses the host's RPM tools and reuses the browser binaries:

```bash
./mercury rpm /path/to/mercury-linux.tar.xz \
  --output "$HOME/mercury-linux-avx2.rpm" --dry-run
./mercury rpm /path/to/mercury-linux.tar.xz \
  --output "$HOME/mercury-linux-avx2.rpm"
```

`--dry-run` validates the input package, build inputs and localization workspace
without creating an RPM. The real command refuses to overwrite either the output
or its `.mercury.json` record. It builds in a temporary directory, verifies the
RPM's digests, metadata, ownership and complete staged file inventory, then
publishes the RPM and its record. Keep both files together. It does not run a
browser build, install the package, or sign it.

SSE3, SSE4, AVX, AVX2 and ARM64 release profiles are supported. Architecture is
detected from the recorded binaries. The package name is `mercury-browser` and
the Release field is `<RPM_BUILD_NUMBER>.<variant>`, such as `1.avx2`. Without
`--output`, the filename in the current directory is
`mercury-browser-<version>-<release>.<arch>.rpm`. Variants are alternative
installations; keep separate distribution channels so package managers do not
upgrade an SSE3 installation to AVX2. An `x86_64` package label alone does not
express the CPU requirement.

This command produces the base browser RPM with localized desktop entries;
it does not produce language-pack RPM subpackages or accept localized base
archives. Generate matching XPIs through the localization workflow below.
First use may prepare Firefox's `repackage-desktop-file` Python environment
for desktop translations. Requirements and target-system checks are described
in [BUILDING.md](BUILDING.md#prerequisites) and
[RELEASING.md](RELEASING.md#optional-debian-rpm-and-portable-formats).

## Prepare translations and generate language packs

First select the intended browser profile with `setup`. This example assumes
the Windows cross profile above is selected. `--platform` describes the target
browser, even when the host is Linux.

For release candidates, complete the selected languages' translation review
before preparing the workspace. Follow the
[review workflow](LOCALIZATION.md#maintaining-translations-and-upgrading-firefox)
and freeze the catalog, including its review records. Draft generation remains
available for development; later catalog edits require a new workspace and output.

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

This needs a target selected with `setup` and its prepared tools, but no base
ZIP or `--package`. It configures a fresh object directory automatically,
then runs language-pack build targets. It does not rebuild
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

## Export release sources

After committing the reviewed release inputs, export to a new directory outside
Mercury. This command reads Mercury's Git commit; it does not clean Firefox,
compile, download or upload anything.

```bash
./mercury source export /path/to/staging/sources-162.0.2
```

The result contains a Mercury source TAR, `SOURCE-RECORD.json` with exact
Mercury/Firefox/l10n revisions, and `SHA256SUMS`. Dirty public files are rejected
so uncommitted changes are not silently lost from the release source snapshot.
Known private paths, including `mozconfigs/ga`, are excluded. Audit tracked files
before committing; exclusions are not a general secret scanner. Publish the
source archive and record with matching binaries and accessible pinned upstream
sources. Include any further changes made outside Mercury. See
[RELEASING.md](RELEASING.md#source-availability-and-notices).

## Command reference

Run `./mercury <command> --help` for accepted arguments.

| Command | Purpose |
| --- | --- |
| `bootstrap` | Obtain Firefox sources and install host build prerequisites. |
| `setup` | Validate/apply patches and branding, and select a build profile. |
| `linux` | Prepare/check locked Linux compilers, sysroots, and official PGO, or print their environment. |
| `native` | Prepare official Windows/macOS PGO on any host, or check it with matching native compilers. |
| `windows` | Prepare, check, configure, or print the Windows cross environment. |
| `macos` | Prepare, check, configure, or print the macOS cross environment. |
| `build` | Build the selected profile and record its inputs. |
| `run` | Launch the recorded development build through `mach run`. |
| `package` | Create and validate the target platform's native packages. |
| `deb` | Wrap a recorded Linux base archive as a Debian package. |
| `rpm` | Wrap a recorded Linux release base archive as an unsigned RPM and write provenance; supports `--dry-run`. |
| `portable` | Create a portable ZIP from a recorded Linux or Windows package. |
| `check-simd` | Check x86 CPU and OS support for a Mercury profile. |
| `source sync` | Restore the stable Firefox base. |
| `source reset` | Discard changes and restore the current Firefox revision. |
| `source clean` | Restore pinned Firefox and remove all source-tree outputs; supports `--dry-run`. |
| `source tip` | Restore a Firefox development branch. |
| `source export` | Export committed Mercury sources and pinned release source records. |
| `l10n prepare` | Create a validated Mercury translation workspace. |
| `l10n repack` | Generate localized packages or language-pack XPIs. |
| `l10n locales` | Inspect locales and manage translation workspaces. |
| `l10n artifacts` | Inspect, publish, and record localization artifacts. |
