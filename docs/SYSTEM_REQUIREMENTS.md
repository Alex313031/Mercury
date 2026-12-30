# Mercury system requirements

Choose a package that matches the target operating system, architecture, and
CPU profile. All currently configured browser targets are **64-bit**. These
baselines apply to the Firefox revision pinned in [release.json](../release.json);
check each release's notes for the systems actually validated.

Build-host and toolchain requirements are in [BUILDING.md](BUILDING.md).

## Windows

Windows x86-64 builds target **64-bit Windows 10 or later** and provide SSE3,
SSE4, AVX, and AVX2 variants. Native and Linux-hosted MSVC builds use the same
CPU-profile requirements below.

The full installer checks the upstream SSE2 minimum, not Mercury's complete
CPU profile. Successful installation alone does not establish that the chosen
variant can run. No Windows ARM64 browser profile is configured; the ARM64
7-Zip installer stub does not constitute an ARM64 browser build.

## macOS

| Package | Runtime baseline | CPU requirement |
| --- | --- | --- |
| Intel x86-64 | macOS 10.15 or later | Full AVX2 profile below, including OS AVX state support |
| Apple silicon ARM64 | macOS 11.0 or later | Apple M1 baseline or compatible later Apple silicon |

The [macOS cross configuration](../build-config/macos-cross.json) explicitly
sets these deployment targets. Native builds inherit upstream defaults unless
overridden; verify the actual deployment target and runtime behavior when
publishing a custom build. The SDK version used to compile the browser is
separate from its minimum runtime OS version.

Mercury does not configure lower-ISA Intel macOS variants. Use the ARM64 package
for Apple silicon; the x86 CPU checker does not validate ARM64 compatibility.

## Linux

The GNU/Linux release profiles target a 64-bit glibc system with GTK 3 and an
X11 or Wayland desktop environment:

- **x86-64:** SSE3, SSE4, AVX, or AVX2.
- **ARM64:** ARMv8-A with Cortex-A72 tuning. A 64-bit OS and userland are required;
  the `--raspi` build-profile alias does not imply support for every Raspberry Pi.

Required glibc, C++ runtime, and desktop-library versions depend on the actual
build and its dependencies. Use the published package's requirements and
validation results rather than assuming that any 64-bit distribution works.
For Debian packages, inspect the `Depends` metadata; for RPMs, inspect
`rpm -qp --requires PACKAGE.rpm`. RPM's `x86_64` label does not enforce the
package's SSE3/SSE4/AVX/AVX2 requirement, so check its published CPU variant.
TAR and portable ZIP users
must supply compatible system libraries themselves; portable packaging does
not remove those requirements.

## x86 release variants

These features are additional to the x86-64 baseline and match the profile
requirements in [check_simd.py](../mercury_tools/check_simd.py):

| Variant | Configured targets | Required features |
| --- | --- | --- |
| SSE3 | Linux and Windows x86-64 | SSE3 |
| SSE4 | Linux and Windows x86-64 | SSE3, SSSE3, SSE4.1 |
| AVX | Linux and Windows x86-64 | SSE3, SSSE3, SSE4.1, SSE4.2, POPCNT, AVX, and OS AVX state support |
| AVX2 | Linux, Windows, and macOS x86-64 | SSE3, SSSE3, SSE4.1, SSE4.2, POPCNT, AVX, AVX2, and OS AVX state support |

The AVX rows include compiler-implied dependencies. CPU tuning for Core 2,
Sandy Bridge, or Skylake is distinct from the required instruction set; these
profile flags do not select the complete `x86-64-v3` baseline or require AES,
FMA, or F16C. Linux and Windows debug profiles retain the AVX CPU baseline.

## Check target compatibility

Run the checker from the Mercury repository on the intended x86-64 machine:

```bash
./mercury check-simd --list-profiles
./mercury check-simd --profile avx2
```

Choose `sse3`, `sse4`, `avx`, or `avx2` to match the package. Omitting `--profile`
checks AVX. In Windows PowerShell, use
`py -3 mercury check-simd --profile avx2`.

The checker needs Python 3.9 or newer and a 64-bit x86 Python interpreter;
Python is not required to run the packaged browser. It checks CPUID features
and, for AVX/AVX2, the operating system's XSAVE/XGETBV state support. In a
virtual machine, run it inside the guest, whose exposed features can differ
from the host's.

A pass covers only the listed CPU and AVX-state requirements. It does not
validate OS versions, shared libraries, graphics drivers, signing, or browser
startup. Detection errors are not compatibility passes. Cross-compiled
packages still need checks on their target systems, as described in
[release validation](RELEASING.md#validate-and-publish).
