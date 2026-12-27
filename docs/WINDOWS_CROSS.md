# Cross-compiling Mercury for Windows

Mercury builds Windows x86-64 on a Linux x86-64 host using clang-cl, the MSVC
ABI, a Microsoft SDK, and locked official Firefox PGO. Compilation and ZIP/EXE
packaging do not require a Windows runner; runtime validation requires Windows.

This guide covers the Windows toolchain and packaging requirements. General
commands are in [CLI.md](CLI.md#build-windows-releases-on-linux), and shared
build rules are in [BUILDING.md](BUILDING.md). Examples use Bash from the Mercury
repository root.

## Host and target requirements

Prepare a full Firefox checkout at the commit in
[release.json](../release.json), using Linux bootstrap and its host build
dependencies. Set `MOZ_SRC_DIR` to the checkout root. Additional host tools are
Git, Python 3 with `tarfile.data_filter`, `zstd`, `cabextract`, and `msiextract`
(provided by `msitools` on Debian).

All five profiles target `x86_64-pc-windows-msvc`:

| Variant | Setup profile | Object directory under Firefox | Optimization |
| --- | --- | --- | --- |
| SSE3 | `--win-msvc-cross-sse3` | `obj-mercury-win-msvc-sse3` | Official PGO + full cross-language LTO |
| SSE4 | `--win-msvc-cross-sse4` | `obj-mercury-win-msvc-sse4` | Official PGO + full cross-language LTO |
| AVX | `--win-msvc-cross` | `obj-mercury-win-msvc-avx` | Official PGO + full cross-language LTO |
| AVX2 | `--win-msvc-cross-avx2` | `obj-mercury-win-msvc-avx2` | Official PGO + full cross-language LTO |
| AVX Debug | `--win-msvc-cross-debug` | `obj-mercury-win-msvc-debug` | No PGO or LTO |

Debug is for development. No Windows ARM64 browser target is configured.
The four release profiles retain WebRTC and geckodriver, with the CPU baselines
used by their native Windows counterparts. See
[SYSTEM_REQUIREMENTS.md](SYSTEM_REQUIREMENTS.md#windows) for runtime requirements
and the full instruction-set lists. The Linux host must support its host tools;
emitting AVX/AVX2 code does not itself require that target CPU baseline.

## Locked SDK, tools, and PGO

[build-config/windows-cross.json](../build-config/windows-cross.json) is the
authoritative input list. It records public artifact URLs, task/run identities,
sizes, SHA-256 hashes, expiration metadata, SDK preparation inputs, and PGO
identity. Keep it aligned with `release.json` and the five cross mozconfigs.

The deployment includes Clang, Rust with Windows target libraries, Python,
Node, Wine, NSIS, 7zz, and other build dependencies. The four release profiles
share the locked Windows `merged.profdata` and `en-US.log`. They use
`--enable-profile-use=cross` and `--enable-lto=full,cross`, without setting
`MOZ_PGO=1` or running a local training pass. The current lock identifies
ordinary PGO; do not substitute CS-PGO or another operating system's profile.
Profile readability does not establish Mercury coverage or performance gains.

Microsoft SDK/MSVC files are prepared by the pinned Firefox
`taskcluster/scripts/misc/get_vs.py` and the manifest identified by the lock's
`sdk` entry. Mercury checks the script and manifest hashes before invoking
them. The manifest supplies Microsoft's component URLs and checksums.

The lock's `sdk.upstreamArtifact` describes Mozilla's access-controlled VS
archive for reference. `prepare` does not download that archive: it assembles
the SDK from Microsoft components. The resulting installation is not claimed
to be byte-for-byte identical to Mozilla's archive.

## Prepare and check the deployment

After bootstrapping the pinned Firefox checkout:

```bash
export MOZ_SRC_DIR=/path/to/firefox
# Optional: keep this setting for subsequent build and packaging commands.
# export MERCURY_WINDOWS_ROOT=/path/to/mercury-windows
./mercury windows prepare
./mercury windows check
```

The default root is `$HOME/.mozbuild/mercury-windows`. `--root DIRECTORY`
overrides it for an individual `windows` command only; export
`MERCURY_WINDOWS_ROOT` when using a custom root across `setup`, `build`,
`package`, and `l10n repack`.

`prepare` obtains one shared deployment for all five variants, including PGO
inputs even when only Debug will be built. It downloads public archives with
four workers, verifies their sizes and hashes, then extracts tools and prepares
the SDK in a temporary directory. It writes the installation receipt and moves
the completed directory into place before running tool checks. An existing
installation with a receipt is checked and reused. System compilers are not
replaced.

Install host dependencies separately. If provisioned manually beneath the
deployment root, `host/usr/bin` and `host/usr/lib/x86_64-linux-gnu` are added to
the tool and library search paths. The deployment command does not install
these host packages itself.

| Command | What it validates or changes |
| --- | --- |
| `windows prepare` | Obtains locked tools and Microsoft components, writes the installation receipt, then checks the deployment |
| `windows check` | Checks receipt/file identities, Clang, Rust Windows libraries, NSIS, Wine, and LLVM's ability to read the PGO profile |
| `windows configure --variant avx` | Applies Mercury source preparation, installs the profile, and runs Firefox configuration and compiler probes |

Only `configure` uses `--variant`; accepted values are `sse3`, `sse4`, `avx`,
`avx2`, `debug`, and `all`. The default is `all`. To check all five configurations:

```bash
./mercury windows configure --variant all
```

The sequence is SSE3, SSE4, AVX2, Debug, then AVX, so normal completion leaves
AVX selected. Configuration changes the checkout's patches, branding, and
active mozconfig. If an original mozconfig exists, the first run saves it as
`original-mozconfig` under the deployment root; it is not restored automatically.
Select the intended profile again before building. Separate object directories
allow sequential builds; use separate worktrees for concurrent variants.

Deployment records and logs are stored beneath the selected root:

| Path | Contents |
| --- | --- |
| `toolchains/<lock-hash-prefix>/` | Installed tools, SDK, and PGO; the prefix is the first 16 characters of the lock's SHA-256 |
| `toolchains/<lock-hash-prefix>/.mercury-windows.json` | Lock identity and selected SDK/PGO/JAR-log checksums |
| `configure-results.json` | Results for the variants requested by the latest configure run |
| `logs/sdk-install.log` | Microsoft component download and extraction output |
| `logs/configure-<variant>.log` | Output from the corresponding configure run |
| `downloads/` | Verified public archives reusable for another installation |
| `wine-prefix/` | Dedicated Wine environment for build helpers |

The receipt is an installation record, not a digital signature or a complete
rescan of every extracted file. Tool checks and configure success do not prove
that the full browser builds, packages, or runs. If a host dependency fails,
resolve the reported executable or library issue and rerun preparation;
do not edit receipts to bypass checks.

## Build and package

For the AVX release:

```bash
export MOZ_MAKE_FLAGS="-j8"
./mercury setup --win-msvc-cross
./mercury build
./mercury package
```

Choose the job count for available memory and load. Repeat with the other
release profiles from the table for SSE3, SSE4, or AVX2. The wrappers supply
the locked compiler, SDK, Rust, PGO, and packaging environment automatically.
Build provenance records the lock, installation receipt, and PGO/JAR-log
identities. A completed `mercury build` is required before packaging.

Firefox's Windows packager produces an application ZIP and a full NSIS EXE
installer. Mercury requires both, verifies their embedded identity and BuildID,
and creates `.mercury.json` sidecars. The deployment supplies `7zz` for payload
inspection. Preserve each package with its sidecar; see
[build records](BUILDING.md#build-records-and-input-changes).

For localized applications, use `l10n repack --platform windows` with the
matching variant's recorded en-US **ZIP**, not the EXE. Localization reuses
the native binaries without another PGO pass. Workspace and resume rules are
in [LOCALIZATION.md](LOCALIZATION.md).

The workflow does not perform Windows certificate signing. Validate the final
ZIP and installer on Windows, including installation, startup, profile
migration, localization, and CPU compatibility. Wine helper execution and
Linux-side package inspection do not replace target-system acceptance; see
[RELEASING.md](RELEASING.md#validate-and-publish).

## Run mach directly

Normal wrapper commands do not need permanently exported compiler or SDK
variables. For manual mach work, first select the intended `setup` profile,
then load the environment in a subshell:

```bash
(
  set -eu
  mercury_windows_env="$(./mercury windows env)"
  eval "$mercury_windows_env"
  cd "$MOZ_SRC_DIR"
  ./mach environment --format json
)
```

`windows env` prints shell exports but does not select a variant or install a
mozconfig. Direct mach commands do not create Mercury's successful build or
package records. The environment uses a dedicated Wine prefix and disables
installation of optional native Python acceleration packages.

The locked environment rejects nonempty `VC_PATH`, `WINDOWSSDKDIR`,
`MOZ_FETCHES_DIR`, `MOZ_AUTOMATION`, `MOZ_PGO`, `MOZ_PROFILE_GENERATE`,
`MOZ_PROFILE_USE`, and `MOZ_LTO`. Leave `MOZCONFIG` unset or pointing to the
Firefox root mozconfig, and reserve `MERCURY_L10N_REPACK` for localization
children. Change SDK or optimization policy through the locked inputs and
configurations rather than shell overrides.

## Manual downloads and offline reuse

You can download public tools and PGO yourself using the lock's `artifacts`
entries. Save each archive under the selected deployment root as:

```text
downloads/<sha256>-<artifact-basename>
```

List the URLs, sizes, and cache filenames without downloading:

```bash
python3 - <<'PY'
import json
from pathlib import Path, PurePosixPath

lock = json.loads(Path('build-config/windows-cross.json').read_text())
for item in lock['artifacts']:
    name = f"{item['sha256']}-{PurePosixPath(item['artifact']).name}"
    print(item['url'], item['size'], name, sep='\t')
PY
```

Run `windows prepare` after populating the cache; it verifies every archive
before reuse. Do not manually extract archives or manufacture receipts.

**A complete public-archive cache is not enough for a fresh offline SDK
installation.** The pinned `get_vs.py` downloads Microsoft components into a
temporary cache that is removed when it exits. The wrapper provides no option
to preload a persistent Microsoft component cache. Failed SDK preparation may
therefore download those components again, while retaining the public tool
archives.

For offline reuse, preserve the complete successful deployment, its receipt,
and matching input lock, and run `windows check` with all host dependencies
available. The existing-deployment path does not redownload SDK components.
Firefox source and build-time Python/tool dependencies are separate offline
requirements; preserving the tool deployment alone does not certify an
offline browser build.

Back up the public cache with its lock: Taskcluster artifacts have expiration
metadata, and download URLs are not permanent storage. For a Firefox upgrade,
review matching tools, Microsoft manifest/script inputs, and Windows PGO.
The new lock hash selects a different tool directory. Repeat preparation,
configuration, full builds, packaging, and Windows acceptance; changing only
the version field or selecting `latest` is not a toolchain migration.
