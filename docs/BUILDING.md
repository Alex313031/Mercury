# Building Mercury <img src="assets/build_light.svg#gh-dark-mode-only"> <img src="assets/build_dark.svg#gh-light-mode-only">

This document covers build requirements, optimization policy, parallelism,
and the checks used to reuse compiled binaries and publish packages. For
commands and profile selection, start with the [command guide](CLI.md).
Runtime OS and CPU requirements are in [SYSTEM_REQUIREMENTS.md](SYSTEM_REQUIREMENTS.md).
For the hosted release matrix, see [GitHub Actions](GITHUB_ACTIONS.md).
That workflow compiles on Ubuntu 26.04 and runs DEB/RPM generators in a pinned
Ubuntu 22.04 container to retain the package dependency baseline.

## Prerequisites

Install Git and Python 3. `mercury bootstrap` obtains the pinned Firefox source
and runs Firefox's full Desktop bootstrap for the host. Mercury builds its own
C++ and Rust code; Firefox artifact-build mode is disabled in every profile.
See [GIT_SETUP.md](GIT_SETUP.md) for checkout management.

| Build route | Host and additional preparation |
| --- | --- |
| Native Linux, Windows, or macOS | Run bootstrap on that host and satisfy its platform dependencies. |
| Linux releases with official PGO (default) | Linux x86-64; `linux prepare` deploys locked tools, x86-64/ARM64 sysroots, and PGO. Requires `zstd`; native ARM64 hosts use local PGO instead. |
| Native Windows/macOS with official PGO (default) | Native Firefox bootstrap and SDK prerequisites, Clang/LLVM 22, Rust 1.95.0, and `native prepare --target windows`, `macos-x64`, or `macos-arm64`. Run `native check` on the matching host. |
| Linux to Windows | Linux x86-64; `windows prepare` deploys locked tools, Microsoft SDK, and official PGO. Host tools include `zstd`, `cabextract`, and `msiextract` (from `msitools` on Debian). |
| Linux to macOS | Linux x86-64; first export the locked SDK on macOS, then import it with `macos prepare --sdk-bundle ... --sdk-sha256 ...`. Preparation deploys tools, both PGO profiles, and DMG tools. Requires `zstd` and `rsync`. Actions handles SDK transfer automatically. |

All PGO/tool preparation commands need a Python installation with
`tarfile.data_filter` support. Firefox bootstrap does not replace these extra
host dependencies. Tool versions, SDK differences, caches, and deployment
checks are documented in [Windows cross-builds](WINDOWS_CROSS.md) and
[macOS cross-builds](MACOS_CROSS.md).

Debian packaging additionally requires `dpkg-dev` and a `debhelper-compat (= 13)`
build dependency. `lintian` and `desktop-file-utils` can be used for package
validation. The Debian rules preserve compiled browser binaries by skipping
`dh_dwz` and `dh_strip`; Debian packaging also requires a prepared
`L10NBASEDIR` for localized desktop entries.

`dpkg-shlibdeps` needs target-architecture system libraries and their Debian
`symbols`/`shlibs` package metadata in the packaging environment. For an ARM64
DEB built on amd64, install the ARM64 multiarch runtime packages or use a
properly provisioned packaging chroot. The locked compiler sysroot alone is
insufficient: it contains libraries but no dpkg package database. The rules
search the staged Mercury directory for bundled libraries and disable tests
for this precompiled payload. See the [ARM64 dependency commands](CLI.md#find-packages-and-create-additional-formats).
Dependency versions come from the packaging environment; use an appropriate
distribution baseline when targeting older systems.

RPM packaging requires a Linux host with `rpmbuild`, `rpm`, its `rpmdeps`
dependency generator, and `desktop-file-validate` (from `desktop-file-utils`).
`rpmdeps` is resolved from PATH first, then RPM's configuration directory; CI
uses this to keep dependency scanning in the same container as `rpmbuild`.
On Debian, the `rpm` and `desktop-file-utils` packages supply the RPM and desktop
tools. A prepared `L10NBASEDIR` supplies the same desktop translations used by
DEB packaging. Firefox's `repackage-desktop-file` Python environment supplies
Fluent at first use. Python must support `tarfile.data_filter`.

EXE and DMG payload inspection requires `7zz` or `7z` with support for the
actual container format. Cross deployments supply `7zz` automatically;
native packaging environments must make a suitable tool available on PATH.

## Source and configuration inputs

Mercury and Firefox are separate Git repositories. `MOZ_SRC_DIR` selects the
Firefox work-tree root. Keep product changes in Mercury's patches and overlays
so `setup` can reapply them after restoring the Firefox checkout.

| Input | Responsibility |
| --- | --- |
| [`release.json`](../release.json) | Firefox version, exact source commit, and localization commit. |
| [`patches/manifest.json`](../patches/manifest.json) | Ordered Firefox patches and their feature roles. |
| [`mozconfigs/`](../mozconfigs/) | Target, CPU baseline, optimization, branding, and packaging options. |
| [`build-config/linux.json`](../build-config/linux.json) | Locked Linux compilers, sysroots, and official PGO. |
| [`build-config/windows-cross.json`](../build-config/windows-cross.json) | Locked Windows cross tools, SDK inputs, and official PGO. |
| [`build-config/macos-cross.json`](../build-config/macos-cross.json) | Locked macOS cross tools, SDK, and architecture-specific PGO. |

`setup` checks the pinned Firefox commit, applies the patch manifest, copies
explicit product-owned files, and installs the selected mozconfig. It does
not recursively overlay `app/` or `browser/`. Overlay ownership and extension
policy locks are described in [PATCHES.md](PATCHES.md).

`setup --check` validates source preparation inputs without modifying the
checkout. It does not prove that compilers, SDKs, or PGO files are usable.
Cross-tool `check` commands inspect the deployed environment; `configure`
commands run the target's configuration and compiler probes. Full compilation,
packaging, and target-system execution remain separate validation steps.

The build wrappers require the mozconfig installed by `setup`. Leave
`MOZCONFIG` unset or pointing to that file. After updating a repository
mozconfig, rerun `setup` with the intended profile rather than editing the
copied configuration. Use separate Firefox worktrees for concurrent targets;
sequential profile switching and object-directory rules are in
[CLI.md](CLI.md#choose-a-build-profile).

## Optimization and CPU profiles

All release profiles enable LTO. Linux x86-64 and ARM64 releases default to
locked official PGO and Thin cross-language LTO. Their compilers run on a Linux
x86-64 host; Firefox's pinned release uses the same ordinary instrumentation
profile for both targets. Set `MERCURY_PGO_MODE=local` to train C/C++ PGO with
the host's bootstrapped tools and the existing LTO defaults; the host must run
the target browser. This also supports native ARM64 hosts. See the
[Linux command tutorial](CLI.md#build-linux-releases-with-official-pgo).
Native Windows and macOS releases also default to official cross-language PGO,
using native Clang and a compatible Rust toolchain. Windows uses full
cross-language LTO; macOS uses Thin cross-language LTO with LLVM's linker.
They reuse the PGO pins from the existing cross locks, but obtain compilers and
SDKs on the native host. `MERCURY_PGO_MODE=local` enables C/C++ training on either
native platform. See the [native build tutorial](CLI.md#build-native-windows-and-macos-releases).
Debug profiles retain an AVX baseline and use neither PGO nor LTO.

Windows MSVC cross releases consume locked official Windows PGO with full
cross-language LTO. macOS cross releases consume separate x64/ARM64 profiles
with Thin cross-language LTO. They use `--enable-profile-use=cross`, without
running a local training pass. Keep the profile, compiler, SDK, and release
pins together; a profile that can be read is not proof of performance gains.
The release matrix and localization reuse policy are in
[RELEASING.md](RELEASING.md#release-model).

The x86 profiles use these C/C++ scheduling choices:

| Profile | Tuning |
| --- | --- |
| SSE3 | No explicit CPU tuning override |
| SSE4 | Core 2 |
| AVX | Sandy Bridge |
| AVX2 | Skylake |

C/C++ and Rust receive matching explicit x86 instruction-set baselines, with
floating-point contraction disabled. Tuning is distinct from the required
instruction set; the full feature lists are in
[SYSTEM_REQUIREMENTS.md](SYSTEM_REQUIREMENTS.md#x86-release-variants).
Linux ARM64 uses ARMv8-A with Cortex-A72 tuning; macOS ARM64 uses Apple M1.

`check-simd` checks the machine on which it runs. Run it on the intended x86
runtime machine; local PGO training also needs a machine that can run the
training browser. A cross-build host does not need the target's AVX/AVX2
baseline merely to emit that code, although it must support its host tools.

## Build parallelism

Set make parallelism in the shell used for the build:

```bash
export MOZ_MAKE_FLAGS="-j8"
```

`-j 8` is also supported. Choose a positive job count based on available memory
and load. An unset or empty value leaves Firefox's automatic parallelism in
effect. Every Mercury mozconfig imports these flags, including cross, debug,
PGO, and localization configurations.

Once the current mozconfig has been installed by `setup`, changing this
variable is enough; subsequent mach invocations read the new value. There is
no need to copy or edit the mozconfig for each job-count change.

The setting also reaches make steps used by `package` and `l10n repack`.
It does not set locale-level concurrency or cap every compiler/linker thread.
Reduce it if concurrent compilation exceeds available memory, especially when
building optimized profiles. See [CLI.md](CLI.md#set-directories-and-parallelism)
for the other user-facing environment variables.

## Build records and input changes

`build`, `package`, and `run` verify the pinned source, applied patches,
branding overlays, and active profile. Source edits outside required patch
hunks are allowed and are included in the build-input digest.

A successful `mercury build` writes `mercury-build.json` in its object directory
with the BuildID and input identity. `package` and `run` require a matching
record. Builds made only through direct `mach` commands do not create this
record; run `mercury build` before using the release wrappers.

The current build-record schema is 2. A missing, stale, or incompatible record
must be regenerated through the build wrapper, not repaired by editing its
contents. `mercury package` then creates a `.mercury.json` sidecar for each
verified package. Keep those records with the artifacts.

Compilation inputs include the release pins, patches, overlays, active
mozconfig, source changes, and relevant compiler environment. Linux and native
Windows/macOS record the PGO mode. Official native builds additionally record
the PGO specification, receipt, file hashes, and actual compiler identities.
Official Linux and Windows/macOS cross builds also record
toolchain locks, installation receipts, and
the selected PGO/JAR-log hashes. Packaging tools and templates have a separate
digest, so changing only a packaging helper does not by itself invalidate the
compiled browser. Documentation that is not a build input also leaves build
records valid.

The distributed notices are an exception: `docs/PRIVACY.md`, `docs/SOURCE_CODE.md`
and `LICENSE.md` are copied by setup and included in the build-input digest.
For application packages, changing them requires rerunning `setup`, `build`
and `package`. The build may be incremental, but the wrappers still require an
updated build record; full localized repacks need that refreshed base package.

If only these notices changed and you are generating XPIs with `--langpacks-only`,
rerun `setup` and `l10n repack` with a new output directory. No separate browser
`build` or `package` step is required for this mode. The configured target and
tools are still required; the existing localization workspace can be reused if
its catalog, generator and reference inputs remain valid. Regenerating XPIs
does not refresh the application build record. Use a new localization output
directory in either mode because the recorded inputs have changed.

If an edited patch was already applied, `setup` may report a conflict instead
of upgrading it. Save local changes and artifacts, restore the pinned Firefox
baseline, and apply the new patch set. See
[source restoration](CLI.md#restore-or-update-firefox-sources) before cleanup.

| What changed | Required next step |
| --- | --- |
| Firefox source, patches, branding, or mozconfig | Refresh preparation with the intended `setup` profile, then run `build` and `package`. |
| Toolchain, SDK/sysroot, PGO lock, or PGO mode | Prepare the matching tools/data, then rebuild and package the target. |
| Packaging tools or templates only | Package the matching completed build again; use a new localization output directory. |
| Translation catalog, generator, or localization references | Prepare a new localization workspace and output directory. Rebuild the base too if browser source inputs changed. |
| Distributed notices only (`docs/PRIVACY.md`, `docs/SOURCE_CODE.md`, `LICENSE.md`) | Applications/full repacks: rerun `setup`, `build` and `package` to refresh the base. XPIs only: rerun `setup` and `l10n repack --langpacks-only`, without a browser build. Both localization modes need a new output directory. |
| Documentation not used as a build input | No browser rebuild or package regeneration. |

`MERCURY_L10N_REPACK` is reserved for localization child processes. A base
`build` rejects a nonempty value so it cannot silently skip the profile's PGO
policy. If it was exported manually, unset it before building. Full localized
packages reuse a matching recorded en-US base; language-pack-only mode does
not require a base archive. See [LOCALIZATION.md](LOCALIZATION.md).

## Packaging and validation

`mercury package` uses the selected target's packager: a Linux archive, Windows
ZIP plus full EXE installer, or macOS TAR/DMG. Both macOS cross profiles
explicitly select DMG. The wrapper reads a fresh `dist/package_name.txt` and
requires fresh output files; unrelated files such as `jsshell.zip` are not
accepted as browser packages.

`MOZ_SIMPLE_PACKAGE_NAME` can override the basename. Use letters, digits,
dots, underscores, plus signs, or hyphens, beginning with a letter or digit.
Windows additionally requires the matching `<basename>.installer.exe`.

Package validation checks the embedded Mercury identity, locale, version,
architecture, source stamp, and BuildID before writing provenance records.
EXE/DMG inspection reads the payload without launching the installer. These
checks do not certify installation, startup, signing, or notarization; perform
target-system acceptance before release.

Debian and RPM packages wrap recorded Linux archives; portable packages wrap recorded
Linux archives or Windows ZIPs. Portable output is a ZIP with a launcher and a
separate `USER_DATA` directory created on first run. Input provenance and
native-binary identity are checked; unrecorded
historical archives are not accepted. Commands are in
[CLI.md](CLI.md#find-packages-and-create-additional-formats).

RPM packaging uses Mercury's own spec and the host's `rpmbuild`; it does not
change Firefox patches, the active mozconfig, or the base archive. Adding RPM
support does not require recompiling or regenerating an otherwise valid base.
Staging adds Mercury RPM distribution metadata and the packaged-app marker,
plus the launcher, desktop entry, icons and documentation outside the app.
The spec fixes the container to RPM v4 with XZ compression, including on RPM 6
hosts, to avoid requiring the new RPM v6 format on target distributions.
The spec preserves the prebuilt payload by disabling automatic binary rewriting
and debug-package generation. Native ELF requirements are generated by RPM;
bundled library capabilities are excluded from public Provides and matching
internal Requires. GTK and other runtime dependencies remain required.
Final metadata validation rejects bundled capabilities leaking into Requires
or Provides, even when RPM file checksums pass. A package produced before this
check may need repackaging if `rpm -qp --requires` lists private libraries such
as `libmozgtk.so`; keep the old artifact and select a new output filename.
Payload file hashes, modes, links and root ownership are checked against the
staging inventory after RPM integrity checks. Dependency resolution and runtime
compatibility still need validation on the target RPM distribution.

For localized base-package restrictions, XPI generation, and resumable output,
see [LOCALIZATION.md](LOCALIZATION.md). For release assembly and acceptance,
see [RELEASING.md](RELEASING.md); for development launches and debugging, see
[DEBUGGING.md](DEBUGGING.md).
