#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""GitHub Actions orchestration; browser work stays in the Mercury CLI."""

import argparse
import datetime
import errno
import importlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import REPOSITORY_ROOT
from .firefox_build import sha256_file, write_json
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION, L10N_COMMIT


# id: (setup option, object directory, target architecture)
VARIANTS = {
    "linux-sse3": ("--sse3", "obj-mercury-linux-sse3", "x64"),
    "linux-sse4": ("--sse4", "obj-mercury-linux-sse4", "x64"),
    "linux-avx": ("--linux", "obj-mercury-linux-avx", "x64"),
    "linux-avx2": ("--avx2", "obj-mercury-linux-avx2", "x64"),
    "linux-arm64": ("--arm64", "obj-mercury-linux-arm64", "arm64"),
    "windows-sse3": ("--win-msvc-cross-sse3", "obj-mercury-win-msvc-sse3", "x64"),
    "windows-sse4": ("--win-msvc-cross-sse4", "obj-mercury-win-msvc-sse4", "x64"),
    "windows-avx": ("--win-msvc-cross", "obj-mercury-win-msvc-avx", "x64"),
    "windows-avx2": ("--win-msvc-cross-avx2", "obj-mercury-win-msvc-avx2", "x64"),
    "macos-x64": ("--mac-cross", "obj-mercury-macos-x64", "x64"),
    "macos-arm64": ("--mac-arm-cross", "obj-mercury-macos-arm64", "arm64"),
}
LOCKS = {"linux": "linux.json", "windows": "windows-cross.json", "macos": "macos-cross.json"}
LANGPACK_VARIANTS = {"linux": "linux-sse3", "windows": "windows-sse3", "macos": "macos-x64"}
GIB = 1024 ** 3
PACKAGING_DOCKERFILE = REPOSITORY_ROOT / "packaging/ci/Dockerfile"
PACKAGING_COMMANDS = {"dh", "dpkg-buildpackage", "dpkg-deb", "rpm", "rpmbuild",
                      "rpmdeps", "desktop-file-validate"}


def append_values(variable, values):
    with Path(os.environ[variable]).open("a", encoding="utf-8") as stream:
        for key, value in values.items():
            value = str(value)
            if "\n" in value or "\r" in value:
                raise ValueError(f"Invalid multiline Actions value: {key}")
            stream.write(f"{key}={value}\n")


def plan():
    target = os.environ.get("CI_TARGET", "all")
    if target not in {"all", *LOCKS, *VARIANTS}:
        raise ValueError(f"Unknown target: {target}")
    selected = [name for name in VARIANTS if target in {"all", name, name.split("-")[0]}]
    packages = os.environ.get("CI_LINUX_PACKAGES", "true") == "true"
    languages = os.environ.get("CI_LANGPACKS", "true") == "true"
    rows = []
    for name in selected:
        system = name.split("-")[0]
        rows.append({"id": name, "variant": name, "platform": system, "kind": "browser",
                     "lock": LOCKS[system], "l10n": system == "linux" and packages,
                     "packages": system == "linux" and packages})
    if languages:
        for system, variant in LANGPACK_VARIANTS.items():
            if any(name.startswith(system + "-") for name in selected):
                rows.append({"id": f"langpacks-{system}", "variant": variant,
                             "platform": system, "kind": "langpacks", "lock": LOCKS[system],
                             "l10n": True, "packages": False})
    systems = {row["platform"] for row in rows}
    locks = {system: importlib.import_module(f"mercury_tools.{system}").load_lock()
             for system in systems}
    values = {
        "matrix": json.dumps({"include": rows}, separators=(",", ":")),
        "firefox": FIREFOX_COMMIT, "l10n": L10N_COMMIT, "version": FIREFOX_VERSION,
        "build_id": datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S"),
        "sdk": str(any(row["platform"] == "macos" for row in rows)).lower(),
        # Keep a valid label when the SDK job is skipped for non-macOS targets.
        "sdk_runner": locks["macos"]["sdk"]["runner"] if "macos" in locks else "ubuntu-26.04",
    }
    append_values("GITHUB_OUTPUT", values)
    print(json.dumps(rows, indent=2))


def require_runner():
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or sys.platform != "linux" or platform.machine() != "x86_64"):
        raise ValueError("This operation is restricted to disposable GitHub-hosted Linux x64 runners.")


def variant():
    name = os.environ["CI_VARIANT"]
    return name, VARIANTS[name], name.split("-")[0]


def environment():
    require_runner()
    name, (_flag, obj, _arch), system = variant()
    workspace, temporary = Path(os.environ["GITHUB_WORKSPACE"]), Path(os.environ["RUNNER_TEMP"])
    requested = os.environ.get("CI_JOBS", "auto")
    jobs = (2 if system == "windows" else min(3, os.cpu_count() or 1)) if requested == "auto" else int(requested)
    if not 1 <= jobs <= 4:
        raise ValueError("CI jobs must be auto or an integer from 1 to 4.")
    if re.fullmatch(r"\d{14}", os.environ["MOZ_BUILD_DATE"]) is None:
        raise ValueError("Missing shared workflow BuildID.")
    source = workspace / "firefox"
    values = {
        "MOZ_SRC_DIR": source,
        "MERCURY_PGO_MODE": "official", "MOZ_MAKE_FLAGS": f"-j{jobs}",
        "MOZ_SIMPLE_PACKAGE_NAME": f"mercury-{FIREFOX_VERSION}.en-US.{name}",
        "MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE": "none",
        "PYTHONPATH": source / "testing/mozbase/mozshellutil",
        "CI_OBJDIR": source / obj, "CI_ARTIFACTS": workspace / "artifacts",
        "CI_DIAGNOSTICS": temporary / "mercury-diagnostics",
        "CI_LANGPACK_DIR": temporary / "mercury-langpacks",
    }
    if os.environ.get("CI_L10N") == "true":
        values["L10NBASEDIR"] = workspace / "l10n"
    values.update({f"MERCURY_{system.upper()}_ROOT": temporary / "mercury-tools" / system
                   for system in LOCKS})
    append_values("GITHUB_ENV", values)
    print(f"Selected {name}, {jobs} make jobs, official PGO; object directory: {source / obj}")


def call(command, **kwargs):
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def host():
    """Provision only the disposable runner; never touch a developer's host."""
    require_runner()
    release = platform.freedesktop_os_release()
    if release.get("ID") != "ubuntu" or release.get("VERSION_ID") != "26.04":
        raise ValueError("CI host provisioning requires the ubuntu-26.04 runner image.")
    _name, (_flag, _obj, arch), system = variant()
    for path in ("/usr/share/dotnet", "/usr/local/lib/android", "/opt/ghc",
                 "/opt/hostedtoolcache/CodeQL", "/usr/local/share/boost",
                 "/usr/share/swift", "/usr/local/.ghcup"):
        call(["sudo", "rm", "-rf", "--", path])
    if shutil.which("docker"):
        call(["sudo", "docker", "system", "prune", "--all", "--force"])
    packages = ["ca-certificates", "git", "curl", "build-essential", "autoconf2.13",
                "automake", "libtool", "m4", "patch", "file", "unzip", "zip", "xz-utils",
                "zstd", "bzip2", "rsync", "pkg-config", "python3-venv", "python3-dev",
                "libxml2-dev", "zlib1g-dev", "libtinfo6", "time"]
    if system == "windows":
        packages += ["cabextract", "msitools", "libfreetype6", "libfontconfig1", "libx11-6",
                     "libxext6", "libxrender1", "libxrandr2", "libxcursor1", "libxfixes3",
                     "libxi6", "libgl1", "libasound2t64", "libpulse0", "libdbus-1-3",
                     "libgphoto2-6t64", "libv4l-0t64", "libudev1", "libgnutls30t64"]
    apt = ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get"]
    arm_packages = (system == "linux" and arch == "arm64"
                    and os.environ.get("CI_LINUX_PACKAGES") == "true")
    if arm_packages:
        packages += ["qemu-user", "qemu-user-binfmt"]
    call([*apt, "update"])
    call([*apt, "install", "--no-install-recommends", "-y", *packages])
    if arm_packages:
        call(["sudo", "systemctl", "restart", "systemd-binfmt.service"])
        registration = Path("/proc/sys/fs/binfmt_misc/qemu-aarch64").read_text()
        flags = next((line for line in registration.splitlines() if line.startswith("flags:")), "")
        if not registration.startswith("enabled\n") or "F" not in flags:
            raise ValueError("ARM64 packaging requires enabled QEMU binfmt with the fix-binary flag.")
    call([*apt, "clean"])
    # Leave room for checkouts, extracted toolchains, objects, and final packages.
    free = shutil.disk_usage(os.environ["GITHUB_WORKSPACE"]).free // GIB
    reserve = 25 if os.environ["CI_KIND"] == "langpacks" else (55 if system == "windows" else 45)
    swap_gib = min(16, max(0, free - reserve))
    if free < reserve or (os.environ["CI_KIND"] == "browser" and swap_gib < 4):
        raise ValueError(f"Only {free} GiB free after cleanup; need {reserve} GiB plus swap. "
                         "Use a runner with more disk space or revise the resource budget.")
    if swap_gib:
        swap = Path(os.environ["RUNNER_TEMP"]) / "mercury.swap"
        call(["sudo", "fallocate", "-l", f"{swap_gib}G", swap])
        call(["sudo", "chmod", "600", swap])
        call(["sudo", "mkswap", swap])
        call(["sudo", "swapon", swap])
    print(f"Disk before source/tool downloads: {free} GiB; added swap: {swap_gib} GiB", flush=True)
    diagnostics = Path(os.environ["CI_DIAGNOSTICS"])
    diagnostics.mkdir(parents=True, exist_ok=True)
    with (diagnostics / "host-packages.tsv").open("w") as stream:
        call(["dpkg-query", "-W", "-f=${binary:Package}\t${Version}\n"], stdout=stream)


def prepare_packaging():
    """Prepare the older package-generator userland before compiling anything."""
    require_runner()
    name, (_flag, _obj, arch), system = variant()
    if system != "linux" or os.environ.get("CI_LINUX_PACKAGES") != "true":
        raise ValueError("Packaging containers are only needed for Linux DEB/RPM jobs.")
    if os.getuid() == 0 or not shutil.which("docker"):
        raise ValueError("Packaging preparation needs a non-root runner user with Docker access.")
    base = re.search(r"^FROM (ubuntu:22\.04@sha256:[0-9a-f]{64})$",
                     PACKAGING_DOCKERFILE.read_text(), re.MULTILINE)
    if base is None:
        raise ValueError("The packaging Dockerfile must pin its Ubuntu 22.04 image digest.")
    target_arch = "arm64" if arch == "arm64" else "amd64"
    tag = f"mercury-packaging:{name}"
    call(["docker", "build", "--platform", "linux/amd64", "--pull", "--tag", tag,
          "--build-arg", f"TARGET_ARCH={target_arch}",
          "--build-arg", f"BUILDER_UID={os.getuid()}", "--build-arg", f"BUILDER_GID={os.getgid()}",
          str(PACKAGING_DOCKERFILE.parent)])
    identity = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                                       text=True).strip()
    if re.fullmatch(r"sha256:[0-9a-f]{64}", identity) is None:
        raise ValueError("Docker did not return a packaging image identity.")
    diagnostics = Path(os.environ["CI_DIAGNOSTICS"])
    diagnostics.mkdir(parents=True, exist_ok=True)
    package_list = diagnostics / "packaging-packages.tsv"
    with package_list.open("w") as stream:
        call(["docker", "run", "--rm", "--platform", "linux/amd64", identity,
              "dpkg-query", "-W", "-f=${binary:Package}\t${Version}\n"], stdout=stream)
    write_json(diagnostics / "packaging-environment.json", {
        "schemaVersion": 1, "baseImage": base[1], "imageID": identity,
        "dockerfileSha256": sha256_file(PACKAGING_DOCKERFILE), "targetArchitecture": target_arch,
        "packagesSha256": sha256_file(package_list), "uid": os.getuid(), "gid": os.getgid(),
    })
    append_values("GITHUB_ENV", {"CI_PACKAGING_IMAGE": identity})


def packaging_exec(arguments):
    """Run only package utilities in the container; keep mach/Git checks on the host."""
    require_runner()
    if not arguments or arguments[0] not in PACKAGING_COMMANDS:
        raise ValueError("Unsupported container packaging command.")
    identity = os.environ.get("CI_PACKAGING_IMAGE", "")
    if re.fullmatch(r"sha256:[0-9a-f]{64}", identity) is None:
        raise ValueError("Prepare the packaging container before using package utilities.")
    roots = [Path(os.environ[key]).resolve() for key in ("GITHUB_WORKSPACE", "RUNNER_TEMP")]
    directory = Path.cwd().resolve()
    if not any(directory.is_relative_to(root) for root in roots):
        raise ValueError(f"Packaging working directory is outside the mounted workspace: {directory}")
    command = ["docker", "run", "--rm", "--interactive", "--platform", "linux/amd64",
               "--user", f"{os.getuid()}:{os.getgid()}", "--workdir", str(directory)]
    for root in roots:
        if "," in str(root) or root == Path("/"):
            raise ValueError(f"Unsupported packaging mount: {root}")
        command += ["--mount", f"type=bind,source={root},target={root}"]
    for key in ("TMPDIR", "SOURCE_DATE_EPOCH", "DEB_BUILD_OPTIONS", "DEB_BUILD_PROFILES"):
        if key in os.environ:
            command += ["--env", key]
    executable = "/usr/lib/rpm/rpmdeps" if arguments[0] == "rpmdeps" else arguments[0]
    # Deliberately retain the container's PATH and loader paths. The runner's
    # compiler/Python/Git and packaging proxies must not execute inside it.
    os.execvp("docker", [*command, identity, executable, *arguments[1:]])


def package_environment():
    """Create short-lived command adapters outside both source repositories."""
    require_runner()
    _name, (_flag, _obj, arch), system = variant()
    if system != "linux" or os.environ.get("CI_LINUX_PACKAGES") != "true":
        raise ValueError("Package adapters are restricted to Linux DEB/RPM jobs.")
    diagnostics = Path(os.environ["CI_DIAGNOSTICS"])
    record = json.loads((diagnostics / "packaging-environment.json").read_text())
    expected = {"schemaVersion": 1, "imageID": os.environ.get("CI_PACKAGING_IMAGE"),
                "dockerfileSha256": sha256_file(PACKAGING_DOCKERFILE),
                "targetArchitecture": "arm64" if arch == "arm64" else "amd64",
                "uid": os.getuid(), "gid": os.getgid(),
                "packagesSha256": sha256_file(diagnostics / "packaging-packages.tsv")}
    if any(record.get(key) != value for key, value in expected.items()):
        raise ValueError("Packaging container inputs changed; prepare the image again.")
    root = Path(os.environ["RUNNER_TEMP"]) / "mercury-packaging"
    binaries, temporary = root / "bin", root / "tmp"
    binaries.mkdir(parents=True, exist_ok=True)
    temporary.mkdir(parents=True, exist_ok=True)
    script = (f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
              f"sys.path.insert(0, {str(REPOSITORY_ROOT)!r})\n"
              "from mercury_tools.ci import packaging_exec\n"
              "packaging_exec([Path(sys.argv[0]).name, *sys.argv[1:]])\n")
    for command in PACKAGING_COMMANDS:
        path = binaries / command
        path.write_text(script)
        path.chmod(0o755)
    return {**os.environ, "PATH": str(binaries) + os.pathsep + os.environ["PATH"],
            "TMPDIR": str(temporary)}


def run(stage, arguments, *, env=None):
    """Stream CLI output and record only resource metrics in uploaded diagnostics."""
    require_runner()
    directory = Path(os.environ["CI_DIAGNOSTICS"])
    directory.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with (directory / f"{stage}-resources.tsv").open("w") as metrics:
        metrics.write("elapsed_seconds\tdisk_free_bytes\tmem_available_kib\tswap_free_kib\n")
        child = subprocess.Popen(["/usr/bin/time", "-v", "-o", str(directory / f"{stage}-time.txt"),
                                  sys.executable, str(REPOSITORY_ROOT / "mercury"), *arguments],
                                 cwd=REPOSITORY_ROOT, env=env)
        while True:
            memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            metrics.write(f"{time.monotonic() - start:.0f}\t"
                          f"{shutil.disk_usage(os.environ['GITHUB_WORKSPACE']).free}\t"
                          f"{memory['MemAvailable'].split()[0]}\t{memory['SwapFree'].split()[0]}\n")
            metrics.flush()
            try:
                status = child.wait(timeout=30)
                break
            except subprocess.TimeoutExpired:
                pass
    if status:
        raise subprocess.CalledProcessError(status, arguments)


def tools():
    _name, _settings, system = variant()
    command = [system, "prepare"]
    if system == "macos":
        command += ["--sdk-bundle", str(Path(os.environ["RUNNER_TEMP"]) / "macos-sdk"),
                    "--sdk-sha256", os.environ["CI_SDK_SHA256"]]
    try:
        run("tools", command)
    except subprocess.CalledProcessError:
        # This log is created before the key override or source setup; it contains
        # Microsoft SDK acquisition diagnostics, not browser configuration output.
        if system == "windows":
            log = Path(os.environ["MERCURY_WINDOWS_ROOT"]) / "logs/sdk-install.log"
            if log.is_file():
                shutil.copy2(log, Path(os.environ["CI_DIAGNOSTICS"]) / log.name)
        raise


def configure():
    _name, (flag, _obj, _arch), _system = variant()
    run("setup", ["setup", flag])
    if os.environ.get("CI_L10N") == "true":
        run("l10n-prepare", ["l10n", "prepare", str(Path(os.environ["GITHUB_WORKSPACE"]) / "firefox-l10n"),
                             os.environ["L10NBASEDIR"]])


def release_filename(name, extension):
    """Name published browser packages without changing their payload or format."""
    if name not in VARIANTS:
        raise ValueError(f"Unknown release variant: {name}")
    system, cpu = name.split("-", 1)
    formats = {"linux": {".tar.xz", ".deb", ".rpm"},
               "windows": {".zip", ".installer.exe"}, "macos": {".dmg"}}
    if extension not in formats[system]:
        raise ValueError(f"Unsupported release format for {name}: {extension}")
    label = "x64" if cpu == "x64" else cpu.upper()
    if system == "macos":
        return f"mercury-{FIREFOX_VERSION}_mac_{label}{extension}"
    if extension in {".deb", ".rpm"}:
        return f"mercury-browser_{FIREFOX_VERSION}_{label}{extension}"
    platform_label = "win64" if system == "windows" else "linux"
    suffix = "_installer.exe" if extension == ".installer.exe" else extension
    return f"mercury_{FIREFOX_VERSION}_{platform_label}_{label}{suffix}"


def stage_file(path, destination, filename=None):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing or unsafe output: {path}")
    destination.mkdir(parents=True, exist_ok=True)
    filename = path.name if filename is None else filename
    if not filename or Path(filename).name != filename or filename in {".", ".."}:
        raise ValueError(f"Invalid staged filename: {filename}")
    target = destination / filename
    if target.exists():
        raise ValueError(f"Duplicate staged output: {target}")
    # Same runner filesystem: no second copy of large browser archives.
    try:
        os.link(path, target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        shutil.copy2(path, target)


def package():
    from .package import SAFE_PACKAGE_NAME

    name, _settings, system = variant()
    run("package", ["package"])
    dist = Path(os.environ["CI_OBJDIR"]) / "dist"
    basename = (dist / "package_name.txt").read_text().strip()
    suffix = {"linux": ".tar.xz", "windows": ".zip", "macos": ".dmg"}[system]
    if SAFE_PACKAGE_NAME.fullmatch(basename) is None or not basename.endswith(suffix):
        raise ValueError(f"Unexpected packaged filename: {basename}")
    destination = Path(os.environ["CI_ARTIFACTS"])
    paths = [dist / basename]
    if system == "windows":
        paths.append(dist / f"{basename[:-4]}.installer.exe")
    for index, path in enumerate(paths):
        filename = release_filename(name, suffix if index == 0 else ".installer.exe")
        stage_file(path, destination, filename)
        stage_file(Path(str(path) + ".mercury.json"), destination, filename + ".mercury.json")
    stage_file(Path(os.environ["CI_OBJDIR"]) / "mercury-build.json", destination)
    if system == "linux" and os.environ.get("CI_LINUX_PACKAGES") == "true":
        environment = package_environment()
        for kind in ("deb", "rpm"):
            output = dist / release_filename(name, f".{kind}")
            run(kind, [kind, str(paths[0]), "--output", str(output)], env=environment)
            stage_file(output, destination)
            if kind == "rpm":
                stage_file(Path(str(output) + ".mercury.json"), destination)
        for filename in ("packaging-environment.json", "packaging-packages.tsv"):
            stage_file(Path(os.environ["CI_DIAGNOSTICS"]) / filename, destination)


def langpacks():
    from .l10n.artifact_manager import RUN_STATE, published_name
    from .l10n.locale_manager import load_changesets, locales_for_platform

    _name, _settings, system = variant()
    source = Path(os.environ["CI_LANGPACK_DIR"])
    run("langpacks", ["l10n", "repack", "--platform", system, "--all-locales",
                      "--langpacks-only", "--dest", str(source)])
    state = json.loads((source / RUN_STATE).read_text())
    locales = locales_for_platform(load_changesets(
        Path(os.environ["MOZ_SRC_DIR"]) / "browser/locales/l10n-changesets.json"), system)
    if set(state["completed"]) != set(locales):
        raise ValueError("Language-pack run did not finish every selected locale.")
    destination = Path(os.environ["CI_ARTIFACTS"])
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"mercury-{FIREFOX_VERSION}-{system}-langpacks.zip"
    checksums = []
    # XPIs are compressed already. ZIP_STORED saves CPU and keeps a flat bundle.
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED) as packed:
        for locale in sorted(locales):
            path = source / locale / published_name("target.langpack.xpi", locale, FIREFOX_VERSION, system)
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Missing language pack: {locale}")
            digest = sha256_file(path)
            if state["completed"][locale] != {"target.langpack.xpi": digest}:
                raise ValueError(f"Language-pack checksum changed: {locale}")
            packed.write(path, path.name)
            checksums.append(f"{digest}  {path.name}\n")
    (destination / "XPI-SHA256SUMS").write_text("".join(checksums), encoding="utf-8")
    for filename in ("localization-manifest.tsv", "mercury-inputs.json"):
        stage_file(source / filename, destination)
    # Keep the completion record visible to upload-artifact's default file selection.
    shutil.copyfile(source / RUN_STATE, destination / "localization-run.json")
    print(f"Bundled {len(locales)} language packs: {archive}")


def collect():
    name, _settings, system = variant()
    destination = Path(os.environ["CI_ARTIFACTS"])
    if not destination.is_dir() or not any(destination.iterdir()):
        raise ValueError("No completed outputs to inventory.")
    record = {"schemaVersion": 1, "kind": os.environ["CI_KIND"], "variant": name,
              "firefoxVersion": FIREFOX_VERSION, "firefoxCommit": FIREFOX_COMMIT,
              "l10nCommit": L10N_COMMIT, "buildID": os.environ["MOZ_BUILD_DATE"],
              "toolLockSha256": sha256_file(REPOSITORY_ROOT / "build-config" / LOCKS[system]),
              "makeFlags": os.environ["MOZ_MAKE_FLAGS"],
              "pgoMode": "official" if os.environ["CI_KIND"] == "browser" else "not-used",
              "runner": {key: os.environ.get(key, "") for key in (
                  "GITHUB_REPOSITORY", "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT",
                  "ImageOS", "ImageVersion", "RUNNER_ENVIRONMENT")}}
    if system == "macos":
        record["sdkArchiveSha256"] = os.environ["CI_SDK_SHA256"]
    write_json(destination / "ci-build.json", record)
    files = sorted(path for path in destination.iterdir() if path.name != "SHA256SUMS")
    (destination / "SHA256SUMS").write_text("".join(
        f"{sha256_file(path)}  {path.name}\n" for path in files), encoding="utf-8")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"### {os.environ['CI_KIND']}: {name}\n\n"
                      f"Firefox `{FIREFOX_COMMIT}`, BuildID `{os.environ['MOZ_BUILD_DATE']}`.\n\n")
        for path in files:
            summary.write(f"- `{path.name}` ({path.stat().st_size:,} bytes)\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {"plan": plan, "environment": environment, "host": host,
               "prepare-packaging": prepare_packaging, "tools": tools,
               "configure": configure, "build": lambda: run("build", ["build"]),
               "package": package, "langpacks": langpacks, "collect": collect}
    parser.add_argument("action", choices=actions)
    args = parser.parse_args()
    try:
        if args.action != "plan":
            require_runner()
        actions[args.action]()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"CI {args.action} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
