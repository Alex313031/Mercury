# Cross-compiling Mercury for macOS

Mercury builds separate Intel and Apple silicon releases on a Linux x86-64
host, using locked tools, an Apple SDK, and architecture-specific official
Firefox PGO. SDK export uses macOS with the locked Xcode; subsequent compilation
and DMG creation run on Linux. Runtime validation requires the target system.

This guide covers the macOS toolchain and packaging requirements. General
commands are in [CLI.md](CLI.md#build-macos-releases-on-linux), and shared build
rules are in [BUILDING.md](BUILDING.md). Examples use Bash from the Mercury root.

## Host and target requirements

Prepare a full Firefox checkout at the commit in
[`release.json`](../release.json), using Linux bootstrap and its host build
dependencies. Set `MOZ_SRC_DIR` to the checkout root. Additional host tools are
Git, Python 3 with `tarfile.data_filter`, `zstd`, and `rsync`.

| Target | Setup profile | Object directory under Firefox | Configured minimum OS | CPU baseline/tuning |
| --- | --- | --- | --- | --- |
| Intel x64 | `--mac-cross` | `obj-mercury-macos-x64` | macOS 10.15 | AVX2 / Skylake tuning |
| Apple silicon | `--mac-arm-cross` | `obj-mercury-macos-arm64` | macOS 11.0 | Apple M1 |

These are two independent builds, not a universal binary. The minimum deployment
target differs from the SDK version and still needs runtime validation. See
[SYSTEM_REQUIREMENTS.md](SYSTEM_REQUIREMENTS.md#macos) for target requirements.
The Linux host must support its host tools; emitting Intel AVX2 code does not
by itself require the host to support the target instruction set.

## Locked SDK, tools, and PGO

[`build-config/macos-cross.json`](../build-config/macos-cross.json) is the
authoritative input list. It records artifact URLs, task/run identities, sizes,
SHA-256 hashes, SDK metadata, and each architecture's profile and deployment
target. Keep it aligned with `release.json` and the two cross mozconfigs.

The deployment includes Clang, Rust and its target libraries, cctools/ld64,
the Apple SDK, and HFS+/DMG creation and inspection tools. SDK preparation
imports a checked archive exported from the selected Xcode installation.

The current lock uses SDK **27.2**, matching the upstream SDK version, from
Xcode **27.2** build **27B52**. SDK export runs on macOS; compilation and DMG
creation run on Linux. Export requires the exact locked Xcode at
`/Applications/Xcode_27.2.app/Contents/Developer`. See
[GITHUB_ACTIONS.md](GITHUB_ACTIONS.md#sdk-transfer-and-tool-caches) for SDK transfer.
Each export records the archive hash and runner identity. Changing the lock
selects a new installation directory and requires a matching SDK bundle.
Older deployments are left untouched. Revalidate full builds and minimum-OS
behavior when changing the SDK version.

Both release profiles use `--enable-profile-use=cross`,
`--enable-lto=thin,cross`, and `--enable-linker=ld64`. Each consumes its own
`pgo/<arch>/merged.profdata` and `pgo/<arch>/en-US.log`; do not mix architectures
or operating systems. The current lock identifies ordinary PGO. No local
training pass is run, and a readable profile alone does not establish Mercury
coverage or performance gains. Native macOS profiles consume the same
architecture-specific data through [native preparation](CLI.md#build-native-windows-and-macos-releases),
using native tools and LLVM's linker instead of this Linux cross deployment.

## Prepare and check the deployment

The [Actions workflow](GITHUB_ACTIONS.md) exports and transfers the SDK
automatically. For a local Linux build, download its `macos-sdk-<run>-<attempt>`
artifact, extract the bundle, and copy the archive SHA-256 from the SDK job's
summary. Keep `macos-sdk.tar.xz`, `macos-sdk.json`, and `SHA256SUMS` together.
After preparing the pinned Firefox checkout:

```bash
export MOZ_SRC_DIR=/path/to/firefox
# Optional: keep this setting for subsequent build and packaging commands.
# export MERCURY_MACOS_ROOT=/path/to/mercury-macos
./mercury macos prepare --sdk-bundle /path/to/macos-sdk \
  --sdk-sha256 HASH_FROM_THE_SDK_JOB_SUMMARY
./mercury macos check
```

Alternatively, export from a Mac with the exact locked Xcode installed, using
the same Mercury revision as the Linux checkout:

```bash
./mercury macos export-sdk --output /path/to/new-sdk-bundle
```

Transfer that bundle and the printed SHA-256 to Linux and use the import command
above. The hash is for `macos-sdk.tar.xz`, not the outer Actions artifact ZIP.
Export does not compile anything. It checks Xcode/SDK versions, normalizes the
archive metadata, and rejects links outside the SDK. Import checks the lock,
archive size/hash, and safe extraction paths before recording the installation.

The default root is `$HOME/.mozbuild/mercury-macos`. `--root DIRECTORY` overrides
it for an individual `macos` command only; export `MERCURY_MACOS_ROOT` when
using a custom root across `setup`, `build`, `package`, and `l10n repack`.

`prepare` installs both architectures regardless of `--arch`. It downloads
missing archives with four workers, verifies their sizes and hashes, and
extracts into a temporary directory before publishing the installation. An
existing deployment is checked and reused; once installed under the current
lock, plain `macos prepare` needs no bundle arguments. Matching archives can also be
copied from the local Windows cross-tool cache; a Windows deployment is not
required. System compilers are not replaced.

| Command | What it validates or changes |
| --- | --- |
| `macos export-sdk --output DIRECTORY` | Exports the locked SDK on macOS; refuses an existing output directory |
| `macos prepare --sdk-bundle DIRECTORY --sdk-sha256 HASH` | Imports the SDK, deploys locked tools, writes the receipt, then checks both targets |
| `macos prepare` | Checks and reuses an existing deployment under the current lock |
| `macos check --arch x64` | Checks receipt/file identities, compiler availability, PGO readability, Rust target libraries, and required packaging executables |
| `macos configure --arch x64` | Applies Mercury source preparation, installs the target mozconfig, and runs real Firefox configuration and compiler probes |

`check` and `configure` accept `x64`, `arm64`, or `all`; the default is `all`.
They do not establish that a complete browser builds or runs successfully.

To check both target configurations:

```bash
./mercury macos configure --arch all
```

This processes ARM64 before x64 and normally leaves x64 selected. It changes
the Firefox checkout's patches, branding, and active mozconfig. If an original
mozconfig exists, the first run saves it as `original-mozconfig` under the
deployment root; it is not restored automatically. Select the intended profile
again before building. Use separate worktrees for concurrent targets, since
one checkout shares its source files and mozconfig.

Deployment records and logs are stored beneath the selected root:

| Path | Contents |
| --- | --- |
| `toolchains/<lock-hash-prefix>/` | Installed tools, SDK, and PGO; the prefix is the first 16 characters of the lock's SHA-256 |
| `toolchains/<lock-hash-prefix>/.mercury-macos.json` | Lock identity, SDK export manifest, and selected SDK/PGO/JAR-log checksums |
| `configure-results.json` | Target configuration results for the recorded source and lock |
| `logs/configure-{arm64,x64}.log` | Output from the corresponding configure run |
| `downloads/` | Verified archives reusable for another installation |

The receipt is an installation record, not a digital signature or a complete
rescan of every extracted file. These diagnostics are separate from the
successful browser build record described in [BUILDING.md](BUILDING.md#build-records-and-input-changes).

## Build and package

For Intel AVX2:

```bash
export MOZ_MAKE_FLAGS="-j8"
./mercury setup --mac-cross
./mercury build
./mercury package
```

Choose the job count for available memory and load. For Apple silicon, use
`setup --mac-arm-cross` and repeat `build` and `package`. The profiles use
separate object directories and retain WebRTC and geckodriver.

The wrappers supply the locked compiler, SDK, Rust, PGO, and packaging
environment automatically. Build provenance records the lock, installation
receipt, and selected PGO/JAR-log identities. A completed `mercury build` is
required before `mercury package` can validate and record its output.

Both cross profiles explicitly select DMG. The Linux deployment supplies
`newfs_hfs`, `hfsplus`, `dmg`, and `7zz`; no macOS host is needed for that
packaging step. For localized output, use `l10n repack --platform macos` with
the matching architecture's recorded en-US base. Localization children reuse
the binaries without consuming PGO again; workspace and resume requirements
are in [LOCALIZATION.md](LOCALIZATION.md).

The workflow does not perform Developer ID signing, notarization, or stapling.
Check any required ad-hoc signatures after stripping, resource changes,
localization, and packaging. Inspect the final app/DMG and verify installation,
startup, and JIT behavior on the target Macs, including the intended minimum
OS. Tool checks, compiler probes, and small DMG experiments do not replace
these full-artifact checks.

## Run mach directly

Normal wrapper commands do not need permanently exported compiler or SDK
variables. For manual mach work, first select the matching `setup` profile,
then use a subshell so its environment does not leak into other builds:

```bash
(
  set -eu
  mercury_macos_env="$(./mercury macos env --arch x64)"
  eval "$mercury_macos_env"
  cd "$MOZ_SRC_DIR"
  ./mach environment --format json
)
```

`macos env` requires an explicit `--arch x64` or `--arch arm64`; it prints
exports but does not select the mozconfig. Direct mach commands do not create
Mercury's successful build or package records.

The locked environment rejects nonempty `MOZ_FETCHES_DIR`, `MOZ_AUTOMATION`,
`MOZ_PGO`, `MOZ_PROFILE_GENERATE`, `MOZ_PROFILE_USE`, `MOZ_LTO`, and
`MACH_USE_SYSTEM_PYTHON`. Existing `MOZ_MACOS_SDK`, `MACOS_SDK_DIR`, or `SDKROOT`
must not select a different SDK. Leave `MOZCONFIG` unset or pointing to the
Firefox root mozconfig, and reserve `MERCURY_L10N_REPACK` for localization
children. Changing SDK or optimization policy requires updating the locked
inputs and configurations rather than overriding them in the shell.

## Manual downloads and offline reuse

You can fetch the URLs in the input lock yourself. Store each archive under
the selected deployment root using this exact naming rule:

```text
downloads/<sha256>-<artifact-basename>
```

Both PGO archives are named `profdata.tar.xz`; their distinct SHA-256 prefixes
keep them separate. List the URLs, sizes, and cache filenames without downloading:

```bash
python3 - <<'PY'
import json
from pathlib import Path, PurePosixPath

lock = json.loads(Path('build-config/macos-cross.json').read_text())
for item in lock['artifacts']:
    name = f"{item['sha256']}-{PurePosixPath(item['artifact']).name}"
    print(item['url'], item['size'], name, sep='\t')
PY
```

For a fresh deployment, also retain the separately exported SDK bundle and its
trusted SHA-256. Pass them to `macos prepare` after populating the cache. When extraction is needed, it
rechecks archive sizes and hashes; do not manually extract files or manufacture
installation receipts. With all archives, source, and host dependencies
available, tool preparation can reuse the cache and SDK bundle offline. Build-time dependency
availability is a separate requirement.

Back up the cache with its input lock: Taskcluster artifacts have expiration
metadata, and download URLs are not permanent storage. For a Firefox upgrade,
review and lock matching tools, SDK inputs, and both PGO profiles. Rerun
preparation, target configuration, full builds, packaging, and target-system
acceptance; changing only the version field or selecting `latest` is not a
toolchain migration.
