#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""Prepare and configure pinned Linux-to-macOS builds for both architectures."""

import argparse
import concurrent.futures
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from . import REPOSITORY_ROOT
from .firefox_build import sha256_file, write_json
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION
from .windows import TASK_API, archive_path, download, unpack


LOCK_PATH = REPOSITORY_ROOT / "build-config/macos-cross.json"
VARIANTS = {"arm64": "mozconfig-macos-arm64-cross", "x64": "mozconfig-macos-x64-cross"}
RECEIPT = ".mercury-macos.json"
SDK_ARCHIVE = "macos-sdk.tar.xz"
SDK_MANIFEST = "macos-sdk.json"


def load_lock() -> dict:
    lock = json.loads(LOCK_PATH.read_text())
    if (lock.get("schemaVersion") != 2 or lock.get("firefoxCommit") != FIREFOX_COMMIT
            or lock.get("firefoxVersion") != FIREFOX_VERSION
            or set(lock.get("architectures", {})) != set(VARIANTS)):
        raise ValueError("macOS input lock differs from the selected Firefox release.")
    seen = set()
    for item in lock["artifacts"]:
        expected = f"{TASK_API}{item['task']}/runs/{item['runId']}/artifacts/{item['artifact']}"
        key = (item["task"], item["artifact"], item.get("destination", ""))
        if (not item["artifact"].startswith("public/") or item["url"] != expected
                or item.get("destination", "") not in {"", "pgo/x64", "pgo/arm64"}
                or key in seen):
            raise ValueError("Invalid or duplicate macOS toolchain artifact.")
        seen.add(key)
    sdk = lock["sdk"]
    if (sdk.get("method") != "xcode-runner"
            or not isinstance(sdk.get("runner"), str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", sdk["runner"]) is None
            or re.fullmatch(r"\d+\.\d+", sdk["version"]) is None
            or sdk["directory"] != f"MacOSX{sdk['version']}.sdk"
            or re.fullmatch(r"\d+\.\d+(?:\.\d+)?", sdk["xcodeVersion"]) is None
            or re.fullmatch(r"[A-Za-z0-9]+", sdk["xcodeBuild"]) is None
            or sdk["developerDirectory"] != (
                f"/Applications/Xcode_{sdk['xcodeVersion']}.app/Contents/Developer")):
        raise ValueError("Invalid Apple SDK lock.")
    for item in lock["artifacts"]:
        if (re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is None
                or not isinstance(item["size"], int) or item["size"] <= 0):
            raise ValueError("Missing macOS artifact checksum or size.")
    for arch, profile in VARIANTS.items():
        item = lock["architectures"][arch]
        cpu = "aarch64" if arch == "arm64" else "x86_64"
        if (item["profile"] != profile or item["target"] != f"{cpu}-apple-darwin"
                or item["pgo"]["profile"] != f"pgo/{arch}/merged.profdata"
                or item["pgo"]["jarlog"] != f"pgo/{arch}/en-US.log"):
            raise ValueError(f"Invalid macOS architecture or profile mapping: {arch}")
    return lock


def deployment_root(parent=None) -> Path:
    parent = os.environ if parent is None else parent
    return Path(parent.get("MERCURY_MACOS_ROOT") or
                Path.home() / ".mozbuild/mercury-macos").expanduser().resolve()


def tools_directory(parent=None) -> Path:
    return deployment_root(parent) / "toolchains" / sha256_file(LOCK_PATH)[:16]


def require_host() -> None:
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("macOS cross builds require a Linux x86_64 host.")


def read_receipt(parent=None) -> tuple[Path, dict]:
    require_host()
    tools = tools_directory(parent)
    path = tools / RECEIPT
    if not path.is_file() or path.is_symlink():
        raise ValueError("macOS toolchains are not prepared; run ./mercury macos prepare.")
    receipt = json.loads(path.read_text())
    if receipt.get("schemaVersion") != 2 or receipt.get("lockSha256") != sha256_file(LOCK_PATH):
        raise ValueError("macOS toolchain receipt differs from the current input lock.")
    validate_sdk_manifest(receipt.get("sdk"), load_lock())
    return tools, receipt


def architecture(profile: str) -> str:
    for arch, name in VARIANTS.items():
        if name == profile:
            return arch
    raise ValueError(f"Not a macOS cross profile: {profile}")


def environment(profile: str, parent=None) -> dict:
    lock = load_lock()
    arch = architecture(profile)
    parent = dict(os.environ if parent is None else parent)
    tools, _receipt = read_receipt(parent)
    for variable in ("MOZ_FETCHES_DIR", "MOZ_AUTOMATION", "MOZ_PGO", "MOZ_PROFILE_GENERATE",
                     "MOZ_PROFILE_USE", "MOZ_LTO", "MACH_USE_SYSTEM_PYTHON"):
        if parent.get(variable):
            raise ValueError(f"Unset {variable} before using the locked macOS environment.")
    sdk = tools / lock["sdk"]["directory"]
    for variable in ("MOZ_MACOS_SDK", "MACOS_SDK_DIR", "SDKROOT"):
        if parent.get(variable) and Path(parent[variable]).resolve() != sdk:
            raise ValueError(f"{variable} conflicts with the locked macOS SDK; unset it.")
    prefixes = [tools / path for path in ("python/bin", "cctools/bin", "clang/bin", "rustc/bin",
                "7zz", "nasm", "cbindgen", "node/bin", "dump_syms", "dmg", "hfsplus", "uv")]
    paths = [str(p) for p in prefixes] + parent.get("PATH", "").split(os.pathsep)
    libraries = [str(tools / "clang/lib"), *parent.get("LD_LIBRARY_PATH", "").split(os.pathsep)]
    target = lock["architectures"][arch]
    return {
        **parent, "MERCURY_MACOS_ROOT": str(deployment_root(parent)),
        "MERCURY_MACOS_TOOLS": str(tools), "MOZBUILD_STATE_PATH": str(tools),
        "MOZ_MACOS_SDK": str(sdk), "MACOSX_DEPLOYMENT_TARGET": target["minimumOS"],
        "CC": str(tools / "clang/bin/clang"), "CXX": str(tools / "clang/bin/clang++"),
        "HOST_CC": str(tools / "clang/bin/clang"), "HOST_CXX": str(tools / "clang/bin/clang++"),
        "RUSTC": str(tools / "rustc/bin/rustc"), "CARGO": str(tools / "rustc/bin/cargo"),
        "LLVM_PROFDATA": str(tools / "clang/bin/llvm-profdata"),
        "MOZ_PGO_PROFILE_PATH": str(tools / target["pgo"]["profile"]),
        "MOZ_LD64_KNOWN_GOOD": "1", "MOZ_PKG_FORMAT": "DMG",
        "MKFSHFS": str(tools / "hfsplus/newfs_hfs"), "HFS_TOOL": str(tools / "dmg/hfsplus"),
        "DMG_TOOL": str(tools / "dmg/dmg"), "MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE": "none",
        "PATH": os.pathsep.join(dict.fromkeys(paths)),
        "LD_LIBRARY_PATH": os.pathsep.join(dict.fromkeys(filter(None, libraries))),
    }


def input_record(profile: str) -> dict:
    lock = load_lock()
    arch = architecture(profile)
    tools, receipt = read_receipt()
    files = receipt["checkedFiles"]
    names = [name for name in files if not name.startswith("pgo/") or name.startswith(f"pgo/{arch}/")]
    digests = {name: sha256_file(tools / name) for name in names}
    for name, digest in digests.items():
        if digest != files[name]:
            raise ValueError(f"Prepared macOS input changed: {name}")
    pgo = lock["architectures"][arch]["pgo"]
    return {"lockSha256": sha256_file(LOCK_PATH), "installationSha256": sha256_file(tools / RECEIPT),
            "directory": str(tools), "sdkVersion": lock["sdk"]["version"],
            "sdkArchiveSha256": receipt["sdk"]["archive"]["sha256"],
            "pgoSha256": digests[pgo["profile"]], "jarlogSha256": digests[pgo["jarlog"]]}


def validate_sdk_manifest(record: dict, lock: dict) -> None:
    if (not isinstance(record, dict) or record.get("schemaVersion") != 1
            or record.get("kind") != "mercury-xcode-sdk"
            or record.get("lockSha256") != sha256_file(LOCK_PATH)
            or record.get("sdk") != lock["sdk"]):
        raise ValueError("SDK manifest differs from the locked Xcode/SDK inputs.")
    archive = record.get("archive", {})
    if (not isinstance(archive, dict) or archive.get("name") != SDK_ARCHIVE
            or not isinstance(archive.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", archive["sha256"]) is None
            or type(archive.get("size")) is not int or archive["size"] <= 0):
        raise ValueError("Invalid SDK archive identity.")


def export_sdk(output: Path) -> None:
    if sys.platform != "darwin":
        raise ValueError("SDK export requires macOS with the locked Xcode installed.")
    lock = load_lock()
    sdk = lock["sdk"]
    env = {**os.environ, "DEVELOPER_DIR": sdk["developerDirectory"]}
    xcode = subprocess.check_output(["xcodebuild", "-version"], env=env, text=True).splitlines()
    if xcode != [f"Xcode {sdk['xcodeVersion']}", f"Build version {sdk['xcodeBuild']}"]:
        raise ValueError(f"Xcode differs from the lock: {xcode}")
    root = Path(subprocess.check_output(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"], env=env, text=True,
    ).strip()).resolve()
    if not root.is_relative_to(Path(sdk["developerDirectory"]).resolve()):
        raise ValueError("xcrun selected an SDK outside the locked Xcode.")
    if json.loads((root / "SDKSettings.json").read_text()).get("Version") != sdk["version"]:
        raise ValueError("The installed SDK version differs from the lock.")
    output = output.expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise ValueError(f"SDK export destination already exists: {output}")
    if output.resolve().is_relative_to(root):
        raise ValueError("SDK export destination must be outside the SDK being archived.")
    output.parent.mkdir(parents=True, exist_ok=True)

    def normalize(member):
        if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
            raise ValueError(f"Unsupported SDK member: {member.name}")
        relative = PurePosixPath(member.name).relative_to(sdk["directory"])
        if member.issym():
            target = root / relative.parent / member.linkname
            if Path(member.linkname).is_absolute() or not target.resolve().is_relative_to(root):
                raise ValueError(f"SDK link escapes its root: {member.name}")
        if member.islnk():
            target = PurePosixPath(member.linkname)
            if target.is_absolute() or ".." in target.parts or target.parts[0] != sdk["directory"]:
                raise ValueError(f"SDK hard link escapes its root: {member.name}")
        member.uid = member.gid = 0
        member.uname = member.gname = ""
        member.mtime = 0
        member.pax_headers = {}
        return member

    with tempfile.TemporaryDirectory(prefix=".sdk-export-", dir=output.parent) as directory:
        staging = Path(directory) / "bundle"
        staging.mkdir()
        archive = staging / SDK_ARCHIVE
        with tarfile.open(archive, "w:xz", preset=3) as bundle:
            bundle.add(root, arcname=sdk["directory"], filter=normalize)
        record = {
            "schemaVersion": 1, "kind": "mercury-xcode-sdk", "sdk": sdk,
            "lockSha256": sha256_file(LOCK_PATH),
            "archive": {"name": SDK_ARCHIVE, "sha256": sha256_file(archive),
                        "size": archive.stat().st_size},
            "source": {key: os.environ.get(key, "") for key in (
                "GITHUB_REPOSITORY", "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT",
                "ImageOS", "ImageVersion", "RUNNER_ENVIRONMENT",
            )},
        }
        write_json(staging / SDK_MANIFEST, record)
        (staging / "SHA256SUMS").write_text(
            f"{record['archive']['sha256']}  {SDK_ARCHIVE}\n"
            f"{sha256_file(staging / SDK_MANIFEST)}  {SDK_MANIFEST}\n", encoding="utf-8",
        )
        staging.rename(output)
    print(f"Exported SDK {sdk['version']}: {output}")
    print(f"SDK archive SHA-256: {record['archive']['sha256']}")


def import_sdk(bundle: Path, expected_sha256: str, staging: Path, lock: dict) -> dict:
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("SDK import needs Python with tarfile.data_filter support.")
    if re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or "") is None:
        raise ValueError("--sdk-sha256 must be the archive hash from the trusted SDK export job.")
    archive, manifest = bundle / SDK_ARCHIVE, bundle / SDK_MANIFEST
    if (archive.is_symlink() or manifest.is_symlink() or not archive.is_file()
            or not manifest.is_file() or manifest.stat().st_size > 64 * 1024):
        raise ValueError("SDK bundle must contain regular archive and manifest files.")
    record = json.loads(manifest.read_text())
    validate_sdk_manifest(record, lock)
    if (record["archive"]["sha256"] != expected_sha256
            or archive.stat().st_size != record["archive"]["size"]
            or sha256_file(archive) != expected_sha256):
        raise ValueError("SDK archive checksum/size differs from the trusted export.")
    sdk = lock["sdk"]

    def sdk_filter(member, destination):
        path = PurePosixPath(member.name)
        if (path.is_absolute() or ".." in path.parts or not path.parts
                or path.parts[0] != sdk["directory"]
                or not (member.isfile() or member.isdir() or member.issym() or member.islnk())
                or (len(path.parts) == 1 and not member.isdir())):
            raise ValueError(f"Unsafe SDK archive member: {member.name}")
        if member.issym() or member.islnk():
            base = staging / path.parent if member.issym() else staging
            if not (base / member.linkname).resolve().is_relative_to(staging / sdk["directory"]):
                raise ValueError(f"SDK archive link escapes its root: {member.name}")
        return tarfile.data_filter(member, destination)

    with tarfile.open(archive) as packed:
        packed.extractall(staging, filter=sdk_filter)
    settings = staging / sdk["directory"] / "SDKSettings.json"
    if json.loads(settings.read_text()).get("Version") != sdk["version"]:
        raise ValueError("Imported SDK version differs from the lock.")
    return record


def prepare(sdk_bundle: Path = None, sdk_sha256: str = None) -> None:
    from .setup import resolve_firefox_checkout

    require_host()
    resolve_firefox_checkout()
    lock = load_lock()
    digest = sha256_file(LOCK_PATH)
    root = deployment_root()
    destination = tools_directory()
    if (destination / RECEIPT).is_file():
        if sdk_sha256 and read_receipt()[1]["sdk"]["archive"]["sha256"] != sdk_sha256:
            raise ValueError("Installed SDK differs from the requested export; use a new --root.")
        check("all")
        return
    if destination.exists():
        raise ValueError(f"Incomplete macOS toolchain directory exists: {destination}")
    if sdk_bundle is None or sdk_sha256 is None:
        raise ValueError("First preparation requires --sdk-bundle DIRECTORY --sdk-sha256 HASH "
                         "from mercury macos export-sdk on a macOS runner.")
    for command in ("zstd", "rsync"):
        if not shutil.which(command):
            raise ValueError(f"Missing macOS preparation/packaging dependency: {command}")
        subprocess.run([command, "--version"], check=True, stdout=subprocess.DEVNULL)
    destination.parent.mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=destination.parent) as directory:
        staging = Path(directory) / "tools"
        staging.mkdir()
        print(f"Importing Xcode SDK {lock['sdk']['version']}...", flush=True)
        sdk_record = import_sdk(sdk_bundle.expanduser().resolve(), sdk_sha256, staging, lock)
        items = lock["artifacts"]
        old = Path(os.environ.get("MERCURY_WINDOWS_ROOT") or Path.home() / ".mozbuild/mercury-windows")
        (root / "downloads").mkdir(parents=True, exist_ok=True)
        for item in items:
            cached, shared = archive_path(root, item), archive_path(old, item)
            if not cached.exists() and shared.is_file():
                shutil.copy2(shared, cached)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            archives = list(pool.map(lambda item: download(root, item), items))
        for item, archive in zip(lock["artifacts"], archives):
            output = staging / item.get("destination", "")
            output.mkdir(parents=True, exist_ok=True)
            print(f"Extracting {item['artifact']}...", flush=True)
            unpack(archive, output)
        sdk = lock["sdk"]["directory"]
        checked = [f"{sdk}/{name}" for name in (
            "SDKSettings.json", "SDKSettings.plist", "usr/include/stdio.h", "usr/lib/libSystem.tbd")]
        checked.extend(lock["architectures"][arch]["pgo"][key]
                       for arch in VARIANTS for key in ("profile", "jarlog"))
        if sha256_file(LOCK_PATH) != digest:
            raise ValueError("macOS input lock changed during preparation.")
        write_json(staging / RECEIPT, {"schemaVersion": 2, "lockSha256": digest, "sdk": sdk_record,
                   "checkedFiles": {name: sha256_file(staging / name) for name in checked}})
        staging.rename(destination)
    check("all")


def check(variant: str) -> None:
    lock = load_lock()
    for arch in VARIANTS if variant == "all" else (variant,):
        profile = VARIANTS[arch]
        env = environment(profile)
        tools = tools_directory()
        input_record(profile)
        target = lock["architectures"][arch]
        commands = [[env["CC"], "--version"], [env["RUSTC"], "--version"],
                    [env["LLVM_PROFDATA"], "show", str(tools / target["pgo"]["profile"])],
                    [env["RUSTC"], "--print", "target-libdir", "--target", target["target"]]]
        print(f"Checking macOS {arch} with SDK {lock['sdk']['version']}:")
        for command in commands:
            result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
            print(result.stdout.strip())
            if "target-libdir" in command and not any(Path(result.stdout.strip()).glob("libstd-*.rlib")):
                raise ValueError(f"The pinned Rust compiler is missing its {arch} macOS libraries.")
        for path in ("cctools/bin/ldid", f"cctools/bin/{target['target']}-ld",
                     "dmg/dmg", "dmg/hfsplus", "hfsplus/newfs_hfs", "7zz/7zz"):
            if not os.access(tools / path, os.X_OK):
                raise ValueError(f"Missing executable macOS tool: {path}")
    print(f"macOS inputs verified: {tools_directory()}")


def configure(variant: str) -> int:
    from .firefox_build import build_environment, configured_target
    from .setup import SetupOptions, prepare as prepare_source, resolve_firefox_checkout

    check(variant)
    _value, source = resolve_firefox_checkout()
    if os.environ.get("MERCURY_L10N_REPACK"):
        raise ValueError("Unset MERCURY_L10N_REPACK before configuring the base browser.")
    if os.environ.get("MOZCONFIG") and Path(os.environ["MOZCONFIG"]).resolve() != source / "mozconfig":
        raise ValueError("MOZCONFIG must refer to the mozconfig installed by mercury setup.")
    root = deployment_root()
    (root / "logs").mkdir(parents=True, exist_ok=True)
    backup = root / "original-mozconfig"
    if (source / "mozconfig").is_file() and not backup.exists():
        shutil.copy2(source / "mozconfig", backup)
    results = root / "configure-results.json"
    previous = json.loads(results.read_text()) if results.is_file() else {}
    records = (previous.get("variants", {}) if previous.get("firefoxCommit") == FIREFOX_COMMIT
               and previous.get("lockSha256") == sha256_file(LOCK_PATH) else {})
    status = 0
    lock = load_lock()
    for arch in VARIANTS if variant == "all" else (variant,):
        profile = VARIANTS[arch]
        env = environment(profile)
        prepare_source(SetupOptions(f"macOS cross {arch}", profile, False))
        log = root / "logs" / f"configure-{arch}.log"
        print(f"Configuring macOS {arch}; log: {log}", flush=True)
        with log.open("w") as output:
            child = subprocess.run([str(tools_directory() / "python/bin/python3"),
                                    str(source / "mach"), "configure"], cwd=source, env=env,
                                   stdout=output, stderr=subprocess.STDOUT)
        if child.returncode:
            records[arch] = {"configured": False, "exitCode": child.returncode, "log": str(log)}
            status = 1
            continue
        effective = build_environment(source, env=env)
        substs = effective.get("substs", {})
        expected_cpu = "aarch64" if arch == "arm64" else "x86_64"
        target = lock["architectures"][arch]
        pgo = str(tools_directory() / target["pgo"]["profile"])
        jarlog = str(tools_directory() / target["pgo"]["jarlog"])
        if (substs.get("OS_ARCH") != "Darwin" or substs.get("TARGET_CPU") != expected_cpu
                or substs.get("CC_TYPE") != "clang" or not substs.get("MOZ_PROFILE_USE")
                or substs.get("MOZ_PROFILE_GENERATE") or substs.get("MOZ_DEBUG")
                or "-flto=thin" not in substs.get("MOZ_LTO_CFLAGS", [])
                or substs.get("MOZ_LTO_RUST_CROSS") != "thin"
                or substs.get("MOZ_PKG_FORMAT") != "DMG"
                or "-fuse-ld=ld" not in substs.get("OS_LDFLAGS", [])
                or f"-mmacosx-version-min={target['minimumOS']}" not in substs.get("CC", [])
                or f"-fprofile-use={pgo}" not in substs.get("PROFILE_USE_CFLAGS", [])
                or substs.get("PGO_JARLOG_PATH") != [jarlog]
                or not substs.get("MOZ_WEBRTC") or not substs.get("ENABLE_WEBDRIVER")
                or Path(effective["topobjdir"]) != source / f"obj-mercury-macos-{arch}"
                or substs.get("MACOS_SDK_DIR") != env["MOZ_MACOS_SDK"]):
            records[arch] = {"configured": False, "log": str(log),
                             "error": "Configured target or optimization policy differs"}
            status = 1
            continue
        records[arch] = {"configured": True, "profile": profile,
                         "artifactTag": configured_target(source)[1],
                         "objectDirectory": effective["topobjdir"], "log": str(log),
                         "configuration": {key: substs.get(key) for key in (
                             "TARGET_CPU", "CC_TYPE", "MOZ_PROFILE_USE", "MOZ_LTO_CFLAGS",
                             "MOZ_LTO_RUST_CROSS", "MOZ_OPTIMIZE_FLAGS", "MOZ_PKG_FORMAT",
                             "MACOS_SDK_DIR", "CC", "CXX", "OS_LDFLAGS", "PROFILE_USE_CFLAGS",
                             "PGO_JARLOG_PATH", "MOZ_WEBRTC", "ENABLE_WEBDRIVER",
                             "DMG_TOOL", "HFS_TOOL", "MKFSHFS")},
                         "inputs": input_record(profile)}
    write_json(results, {"firefoxCommit": FIREFOX_COMMIT,
               "lockSha256": sha256_file(LOCK_PATH), "sdkVersion": lock["sdk"]["version"],
               "variants": records})
    for arch, record in records.items():
        if variant in {"all", arch}:
            print(f"{arch}: {'configured' if record['configured'] else 'FAILED'}")
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mercury macos", description=__doc__)
    parser.add_argument("action", choices=("export-sdk", "prepare", "check", "env", "configure"))
    parser.add_argument("--arch", choices=("all", *VARIANTS), default="all")
    parser.add_argument("--root", type=Path, help="Deployment directory (or MERCURY_MACOS_ROOT)")
    parser.add_argument("--output", type=Path, help="New SDK bundle directory for export-sdk")
    parser.add_argument("--sdk-bundle", type=Path, help="SDK bundle downloaded from the macOS export job")
    parser.add_argument("--sdk-sha256", help="Trusted SDK archive SHA-256 printed by the export job")
    args = parser.parse_args(argv)
    if args.action == "export-sdk" and (not args.output or args.root or args.sdk_bundle or args.sdk_sha256):
        parser.error("export-sdk requires --output DIRECTORY and accepts no import/root options")
    if args.action != "export-sdk" and args.output:
        parser.error("--output is only valid for export-sdk")
    if (args.sdk_bundle or args.sdk_sha256) and args.action != "prepare":
        parser.error("SDK import options are only valid for prepare")
    if bool(args.sdk_bundle) != bool(args.sdk_sha256):
        parser.error("--sdk-bundle and --sdk-sha256 must be supplied together")
    if args.root:
        os.environ["MERCURY_MACOS_ROOT"] = str(args.root.expanduser().resolve())
    try:
        if args.action == "export-sdk":
            export_sdk(args.output)
        elif args.action == "prepare":
            prepare(args.sdk_bundle, args.sdk_sha256)
        elif args.action == "check":
            check(args.arch)
        elif args.action == "configure":
            return configure(args.arch)
        else:
            if args.arch == "all":
                parser.error("env requires --arch x64 or --arch arm64")
            for name, value in environment(VARIANTS[args.arch]).items():
                if value != os.environ.get(name):
                    print(f"export {name}={shlex.quote(value)}")
    except subprocess.CalledProcessError as error:
        print(f"macOS preparation command failed: {error}", file=sys.stderr)
        return error.returncode or 1
    return 0
