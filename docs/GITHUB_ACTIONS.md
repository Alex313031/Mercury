# Building Mercury with GitHub Actions

[`Build Mercury`](../.github/workflows/build-browser.yml) builds the release
profiles on GitHub-hosted Linux runners. Source preparation, compilation, native
packaging, and XPI generation use `ubuntu-26.04` x86-64. DEB/RPM generators run
in a pinned Ubuntu 22.04 container on that runner to preserve their packaging
baseline. Windows uses the existing Linux/MSVC cross toolchain;
macOS uses the existing Linux cross toolchain. A separate macOS job exports
the locked SDK before the macOS cross-build jobs start.

The workflow calls Mercury's existing preparation, build, packaging, and
localization commands. It retains the pinned Firefox/l10n revisions, official
PGO profiles, CPU options, and LTO policies. It does not run a local PGO training
pass or enable artifact-build mode.

The explicit Ubuntu runner label follows the current supported LTS image
without allowing an automatic switch to another OS major version. See the
[GitHub runner inventory](https://github.com/actions/runner-images#available-images).
Updating the runner does not update Mercury's locked compilers, sysroots, SDKs,
or PGO inputs.

## Start a build

Commit and push the reviewed changes. The workflow must be present on the
repository's default branch before GitHub displays its manual dispatch button.
Open **Actions → Build Mercury → Run workflow**, select the branch, and choose:

| Input | Effect |
| --- | --- |
| `target` | `all`, one platform (`linux`, `windows`, `macos`), or one variant from the table below |
| `langpacks` | Generate all supported external language packs once per selected platform; defaults to enabled |
| `linux_packages` | Add DEB and RPM to every selected Linux browser variant; defaults to enabled |
| `jobs` | Make parallelism per runner; `auto` uses up to 3 jobs, or 2 for Windows; explicit choices are 1–4 |

The workflow has read-only repository permissions and does not publish
releases, push commits, sign installers, or notarize macOS applications.
Existing ad-hoc signing performed by the upstream build remains part of the
macOS build.

An optional repository secret, `MERCURY_GOOGLE_API_KEY`, overrides the tracked
build key for these jobs. Without it, the checkout's existing `mozconfigs/ga`
is used. The override is supplied only to its installation step and is not
included in source exports or uploaded diagnostics. Do not put keys in workflow
inputs or command-line arguments.

Start with one variant to measure the runner's resources. For example, select
`linux-avx2`, keep DEB/RPM and language packs enabled, and inspect the resulting
browser and language-pack jobs. Then try Windows and macOS before dispatching
the full matrix.

## Targets and outputs

| Target ID | Existing setup option | Browser outputs |
| --- | --- | --- |
| `linux-sse3` | `--sse3` | TAR.XZ, optional DEB/RPM |
| `linux-sse4` | `--sse4` | TAR.XZ, optional DEB/RPM |
| `linux-avx` | `--linux` | TAR.XZ, optional DEB/RPM |
| `linux-avx2` | `--avx2` | TAR.XZ, optional DEB/RPM |
| `linux-arm64` | `--arm64` | TAR.XZ, optional DEB/RPM |
| `windows-sse3` | `--win-msvc-cross-sse3` | ZIP and full installer EXE |
| `windows-sse4` | `--win-msvc-cross-sse4` | ZIP and full installer EXE |
| `windows-avx` | `--win-msvc-cross` | ZIP and full installer EXE |
| `windows-avx2` | `--win-msvc-cross-avx2` | ZIP and full installer EXE |
| `macos-x64` | `--mac-cross` | Intel AVX2 DMG |
| `macos-arm64` | `--mac-arm-cross` | Apple silicon DMG |

Published browser filenames follow the existing Mercury release style:

| Format | Filename example |
| --- | --- |
| Linux archive | `mercury_162.0.2_linux_AVX2.tar.xz` |
| Linux DEB | `mercury-browser_162.0.2_AVX2.deb` |
| Linux RPM | `mercury-browser_162.0.2_AVX2.rpm` |
| Windows archive | `mercury_162.0.2_win64_AVX2.zip` |
| Windows installer | `mercury_162.0.2_win64_AVX2_installer.exe` |
| macOS Intel | `mercury-162.0.2_mac_x64.dmg` |
| macOS Apple silicon | `mercury-162.0.2_mac_ARM64.dmg` |

The version comes from `release.json`. Linux/Windows CPU labels are `SSE3`,
`SSE4`, `AVX`, and `AVX2`; Linux also supports `ARM64`. Linux archives remain
TAR.XZ. The Intel macOS `x64` label still identifies the AVX2 build.
Native archives retain their build filenames in the object directory; staging
assigns the release filenames and matching `.mercury.json` sidecar names without
changing package bytes. `SHA256SUMS` uses the staged filenames. DEB/RPM filenames
do not change their internal package metadata. The outer Actions artifact names
still include the variant, run ID, and attempt to distinguish separate runs.

`all` with language packs enabled creates 11 browser jobs and 3 language-pack
jobs, in addition to the planning and SDK-export jobs. At most four matrix jobs
run concurrently. Each job has its own Firefox checkout, mozconfig, and object
directory. Only language-pack jobs and Linux jobs that create DEB/RPM prepare
a localization workspace and set `L10NBASEDIR`. Other browser jobs
leave it unset so Firefox does not require an unused translation directory.

The planning job freezes the Mercury commit, reads Firefox and localization
commits from `release.json`, and creates one UTC BuildID for the entire run.
Fresh checkouts use these exact commits. The jobs install host dependencies,
deploy the locked toolchains, apply Mercury patches and overlays with `setup`,
and run `l10n prepare` where needed. They do not run interactive `mach bootstrap`
or synchronize an existing developer checkout.

Linux DEB/RPM jobs prepare the container from
[`packaging/ci/Dockerfile`](../packaging/ci/Dockerfile) before compilation. Its
Ubuntu 22.04 amd64 base image is pinned by digest. `dpkg-buildpackage`,
`dpkg-deb`, RPM build/query/dependency tools, and desktop-file validation use
that image; Mercury's source/provenance checks and mach Python environments
continue running on the host. Containers use the runner's UID/GID and bind the
workspace and temporary directory at their original paths. They do not need
privileged mode or access to the host Docker socket.

ARM64 package jobs register Ubuntu 26.04's `qemu-user`/`qemu-user-binfmt` on the
runner and require the binfmt fix-binary flag before building the container.
ARM64 runtime libraries and dpkg metadata are installed only inside that
container. Its Jammy sources are separate from the runner's software sources.
The browser compiler continues using the existing locked sysroot.

DEB dependency names/versions and RPM generators therefore use the older
packaging baseline. Jammy package updates are still installed when preparing
the image; this is not a frozen APT snapshot. `packaging-environment.json`
records the base digest, resulting image ID, Dockerfile hash, target architecture,
and package-list hash; `packaging-packages.tsv` lists the installed versions.
Both files accompany the Linux packages. Verify installation on the intended
distributions; successful packaging does not establish compatibility with every
Linux release. Jobs with DEB/RPM disabled do not prepare this container.

## Language packs

Each selected platform gets one `langpacks-<platform>` job. It prepares a target
and runs `l10n repack --all-locales --langpacks-only`. The repack command runs
configure on the fresh object directory before reading configuration values or
building XPIs. The Python langpack action creates its output directory without
requiring a compiled `nsinstall` helper or another browser build. The
representative profiles are Linux SSE3, Windows cross SSE3, and macOS x64. XPIs contain localization
resources and are independent of CPU ISA;
they are reused across the selected platform's CPU variants.

At the current pin, each platform produces 102 XPIs. Linux/Windows use `ja`;
macOS uses `ja-JP-mac`. Platform sets remain separate. The workflow verifies
completion for every locale and bundles the published XPIs into a single flat
`mercury-<version>-<platform>-langpacks.zip` without locale subdirectories.
`XPI-SHA256SUMS` describes the extracted XPIs. The localization manifest, input
record, and completion record accompany the ZIP.

This builds English browser packages plus XPIs. It does not additionally create
102 localized browser installers for every CPU variant. For those outputs,
use the recorded base packages with the full repack workflow in
[LOCALIZATION.md](LOCALIZATION.md). Translation review requirements are
unchanged; a successful CI build does not mark draft translations as reviewed.

## SDK transfer and tool caches

The [SDK lock](../build-config/macos-cross.json) selects Xcode **27.2**, build
**27B52**, and macOS SDK **27.2**.
The selected image must provide
`/Applications/Xcode_27.2.app/Contents/Developer`; the export command sets
`DEVELOPER_DIR` explicitly and checks the Xcode build and SDK version.
`macos export-sdk` checks the installed Xcode and SDK, then creates a normalized
archive and manifest on the macOS runner. The Linux jobs download that run's
SDK artifact by immutable artifact ID, verify its SHA-256 against the export
job output, and import it using `macos prepare --sdk-bundle ... --sdk-sha256 ...`.
The installation receipt and CI output record retain the SDK identity.

SDK export fails if the runner no longer provides the locked Xcode; it never
silently selects the default or a newer version. Update and review the SDK lock
when migrating.
An SDK-export failure blocks the macOS targets; Linux and Windows jobs can still
finish independently.

After changing the SDK lock, export a fresh bundle from that Mercury revision.
Bundles and deployment receipts must match the current lock. Existing local
deployments are left intact.

Only downloaded Mozilla tool archives are cached. Cache keys include
the platform and complete input-lock hash; preparation revalidates downloads.
Object directories and installed SDK trees are not cached. Cache save runs
after successful tool preparation, so a later compiler failure does not discard
the downloads. Missing/evicted caches affect speed, not the chosen inputs.
The Microsoft SDK installer uses its own temporary downloads and is rerun for
each Windows job from the pinned manifest.

The SDK artifact is a short-lived build intermediate, retained for three days.
It is separate from browser/source artifacts. To reuse an export for local
Linux builds, download it and follow [MACOS_CROSS.md](MACOS_CROSS.md#prepare-and-check-the-deployment).
If that artifact has expired, rerun the entire workflow to create a new SDK
export before retrying macOS jobs.

## Retrieve artifacts and diagnose failures

Download artifacts from the completed run's summary:

- `mercury-<version>-<variant>-<run>-<attempt>`: browser packages, native package
  receipts, successful build record, CI metadata, and `SHA256SUMS`. Linux DEB/RPM
  outputs also include their packaging image and installed-package records.
- `mercury-<version>-langpacks-<platform>-<run>-<attempt>`: flat XPI ZIP and
  localization records/checksums.
- `mercury-source-<version>-<run>-<attempt>`: Mercury source recipe and exact
  upstream revision records. It excludes private build-key material and does
  not embed the Firefox repository or SDKs.
- `diagnostics-<job>-<run>-<attempt>`: host package versions, command timing,
  peak RSS, sampled memory/swap/disk availability, and the prepared packaging
  environment records where applicable. Build output remains in
  the Actions log. A failed Windows SDK installation also includes its acquisition
  log. Diagnostics are attempted after failed steps as well.

Browser/source artifacts expire after 14 days; diagnostics after 7 days. Save
the packages, source recipe, and records before expiry when preparing a release.
Only successful packaging and inventory steps upload release-candidate outputs.
Partial build directories are not published. DEB packaging currently has no
separate native `.mercury.json` receipt; its checksum and CI record accompany the
validated base archive and build record. RPM and native archives have receipts.

Linux build jobs reclaim unused hosted-runner software and allocate up to
16 GiB of additional swap while reserving disk for sources, tools, and outputs.
This provisioning helper refuses to run on ordinary developer machines or
self-hosted runners; the macOS SDK-export job does not call it.
Compiler parallelism is deliberately limited; optimization flags are unchanged.
The reported process peak RSS does not include processes started by Docker's
daemon; sampled host memory/swap and the Actions log help diagnose container
resource failures.

GitHub's hosted-job limit is six hours, including provisioning and packaging;
the compilation step is capped at four hours to leave time for later work.
The workflow has not yet established that every variant fits a standard runner.
Use the first completed runs and resource artifacts to assess it. If a variant
exceeds memory, try fewer jobs; if disk or wall time is insufficient, increase
runner capacity or build that variant locally. Swap cannot remove a time limit.
See [GitHub runner limits](https://docs.github.com/en/actions/reference/limits).

After successful builds, verify installation, startup, language selection,
graphics/video, and the intended CPU/OS baseline on actual target systems.
The workflow validates package identity and provenance; it does not execute
the cross-compiled browsers or replace the acceptance checks in
[RELEASING.md](RELEASING.md).
