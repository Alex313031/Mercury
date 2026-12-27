#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""Prepare and configure pinned Linux-to-Windows MSVC builds."""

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
import urllib.request
from pathlib import Path

from . import REPOSITORY_ROOT
from .firefox_build import sha256_file, write_json
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION


LOCK_PATH = REPOSITORY_ROOT / "build-config/windows-cross.json"
TASK_API = "https://firefox-ci-tc.services.mozilla.com/api/queue/v1/task/"
PROFILE_PREFIX = "mozconfig-win-msvc-cross"
VARIANTS = {
    "sse3": PROFILE_PREFIX + "-sse3",
    "sse4": PROFILE_PREFIX + "-sse4",
    "avx2": PROFILE_PREFIX + "-avx2",
    "debug": PROFILE_PREFIX + "-debug",
    "avx": PROFILE_PREFIX,
}
RECEIPT = ".mercury-windows.json"


def load_lock() -> dict:
    value = json.loads(LOCK_PATH.read_text())
    if (value.get("schemaVersion") != 1
            or value.get("firefoxCommit") != FIREFOX_COMMIT
            or value.get("firefoxVersion") != FIREFOX_VERSION
            or value.get("target") != "x86_64-pc-windows-msvc"):
        raise ValueError("Windows input lock differs from the selected Firefox release.")
    seen = set()
    for item in value["artifacts"]:
        expected = f"{TASK_API}{item['task']}/runs/{item['runId']}/artifacts/{item['artifact']}"
        if (not item["artifact"].startswith("public/")
                or item["url"] != expected
                or re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is None
                or not isinstance(item["size"], int) or item["size"] <= 0
                or item["artifact"] in seen):
            raise ValueError("Invalid or duplicate Windows toolchain artifact.")
        seen.add(item["artifact"])
    return value


def deployment_root(parent=None) -> Path:
    parent = os.environ if parent is None else parent
    return Path(parent.get("MERCURY_WINDOWS_ROOT") or
                Path.home() / ".mozbuild/mercury-windows").expanduser().resolve()


def tools_directory(parent=None) -> Path:
    return deployment_root(parent) / "toolchains" / sha256_file(LOCK_PATH)[:16]


def require_host() -> None:
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("Windows MSVC cross builds require a Linux x86_64 host.")


def read_receipt(parent=None) -> tuple[Path, dict]:
    require_host()
    tools = tools_directory(parent)
    path = tools / RECEIPT
    if not path.is_file() or path.is_symlink():
        raise ValueError("Windows toolchains are not prepared; run ./mercury windows prepare.")
    receipt = json.loads(path.read_text())
    if receipt.get("schemaVersion") != 1 or receipt.get("lockSha256") != sha256_file(LOCK_PATH):
        raise ValueError("Windows toolchain receipt differs from the current input lock.")
    return tools, receipt


def environment(parent=None) -> dict:
    require_host()
    load_lock()
    parent = dict(os.environ if parent is None else parent)
    tools, _receipt = read_receipt(parent)
    root = deployment_root(parent)
    prefixes = [root / "host/usr/bin", tools / "python/bin", tools / "clang/bin",
                tools / "rustc/bin", tools / "7zz", tools / "nasm", tools / "cbindgen",
                tools / "node/bin", tools / "nsis/bin", tools / "wine/bin",
                tools / "dump_syms", tools / "upx/bin", tools / "uv"]
    for variable in ("VC_PATH", "WINDOWSSDKDIR", "MOZ_FETCHES_DIR", "MOZ_AUTOMATION",
                     "MOZ_PGO", "MOZ_PROFILE_GENERATE", "MOZ_PROFILE_USE", "MOZ_LTO"):
        if parent.get(variable):
            raise ValueError(f"Unset {variable} before using the locked Windows environment.")
    path_parts = [str(p) for p in prefixes] + parent.get("PATH", "").split(os.pathsep)
    result = {
        **parent,
        "MERCURY_WINDOWS_ROOT": str(root),
        "MERCURY_WINDOWS_TOOLS": str(tools),
        "MOZBUILD_STATE_PATH": str(tools),
        "WINSYSROOT": str(tools / "vs"),
        "CC": str(tools / "clang/bin/clang-cl"),
        "CXX": str(tools / "clang/bin/clang-cl"),
        "HOST_CC": str(tools / "clang/bin/clang"),
        "HOST_CXX": str(tools / "clang/bin/clang++"),
        "RUSTC": str(tools / "rustc/bin/rustc"),
        "CARGO": str(tools / "rustc/bin/cargo"),
        "LLVM_PROFDATA": str(tools / "clang/bin/llvm-profdata"),
        "MOZ_PGO_PROFILE_PATH": str(tools / "merged.profdata"),
        "WINEPREFIX": str(root / "wine-prefix"),
        "MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE": "none",
        "PATH": os.pathsep.join(dict.fromkeys(path_parts)),
    }
    library = root / "host/usr/lib/x86_64-linux-gnu"
    if library.is_dir():
        result["LD_LIBRARY_PATH"] = os.pathsep.join(dict.fromkeys(
            filter(None, [str(library), *parent.get("LD_LIBRARY_PATH", "").split(os.pathsep)])))
    return result


def input_record(profile: str) -> dict:
    load_lock()
    tools, receipt = read_receipt()
    files = receipt["checkedFiles"]
    digests = {name: sha256_file(tools / name) for name in files}
    for name, expected in files.items():
        if digests[name] != expected:
            raise ValueError(f"Prepared Windows input changed: {name}")
    result = {
        "lockSha256": sha256_file(LOCK_PATH),
        "installationSha256": sha256_file(tools / RECEIPT),
        "directory": str(tools),
    }
    if profile != VARIANTS["debug"]:
        result["pgoSha256"] = digests["merged.profdata"]
        result["jarlogSha256"] = digests["en-US.log"]
    return result


def archive_path(root: Path, item: dict) -> Path:
    return root / "downloads" / (item["sha256"] + "-" + Path(item["artifact"]).name)


def download(root: Path, item: dict) -> Path:
    archive = archive_path(root, item)
    if archive.is_file() and archive.stat().st_size == item["size"]:
        if sha256_file(archive) == item["sha256"]:
            return archive
    archive.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=archive.name + ".", dir=archive.parent)
    os.close(descriptor)
    staging = Path(name)
    try:
        print(f"Downloading {item['artifact']}...", flush=True)
        with urllib.request.urlopen(item["url"], timeout=120) as response, staging.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        if staging.stat().st_size != item["size"] or sha256_file(staging) != item["sha256"]:
            raise ValueError(f"Downloaded artifact checksum differs: {item['artifact']}")
        staging.replace(archive)
    finally:
        staging.unlink(missing_ok=True)
    return archive


def unpack(archive: Path, destination: Path) -> None:
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("This command needs Python with tarfile.data_filter support.")
    if archive.name.endswith(".zst"):
        process = subprocess.Popen(["zstd", "-q", "-d", "-c", str(archive)], stdout=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=process.stdout, mode="r|") as bundle:
                bundle.extractall(destination, filter="data")
        finally:
            process.stdout.close()
            status = process.wait()
        if status:
            raise subprocess.CalledProcessError(status, process.args)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(destination, filter="data")


def prepare() -> None:
    from .setup import resolve_firefox_checkout

    require_host()
    lock = load_lock()
    lock_digest = sha256_file(LOCK_PATH)
    root = deployment_root()
    destination = tools_directory()
    if (destination / RECEIPT).is_file():
        check()
        return
    if destination.exists():
        raise ValueError(f"Incomplete toolchain directory exists: {destination}")
    _source_value, source = resolve_firefox_checkout()
    sdk = lock["sdk"]
    for name, digest in (("manifest", "manifestSha256"), ("script", "scriptSha256")):
        if sha256_file(source / sdk[name]) != sdk[digest]:
            raise ValueError(f"SDK {name} differs from the locked Firefox source.")
    host_env = dict(os.environ)
    host_env["PATH"] = str(root / "host/usr/bin") + os.pathsep + host_env.get("PATH", "")
    host_library = root / "host/usr/lib/x86_64-linux-gnu"
    if host_library.is_dir():
        host_env["LD_LIBRARY_PATH"] = os.pathsep.join(
            filter(None, (str(host_library), host_env.get("LD_LIBRARY_PATH", ""))))
    for command in ("zstd", "msiextract", "cabextract"):
        if not shutil.which(command, path=host_env["PATH"]):
            raise ValueError(f"Missing SDK preparation dependency: {command}")
        subprocess.run([command, "--version"], env=host_env, check=True,
                       stdout=subprocess.DEVNULL)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        archives = list(pool.map(lambda item: download(root, item), lock["artifacts"]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=destination.parent) as directory:
        staging = Path(directory) / "tools"
        staging.mkdir()
        for archive in archives:
            print(f"Extracting {archive.name.split('-', 1)[1]}...", flush=True)
            unpack(archive, staging)
        host_env["MOZBUILD_STATE_PATH"] = str(root / "sdk-mach-state")
        host_env.pop("MOZCONFIG", None)
        sdk_log = logs / "sdk-install.log"
        print(f"Preparing the Microsoft SDK from the pinned Mozilla manifest; log: {sdk_log}", flush=True)
        with sdk_log.open("w") as output:
            subprocess.run([sys.executable, str(source / "mach"), "python", "--virtualenv", "build",
                            str(source / sdk["script"]), sdk["manifest"], str(staging / "vs")],
                           cwd=staging, env=host_env, stdout=output, stderr=subprocess.STDOUT, check=True)
        checked = ["merged.profdata", "en-US.log", "vs/overlay.yaml"]
        checked.extend(str(p.relative_to(staging)) for pattern in (
            "vs/VC/Tools/MSVC/*/include/vcruntime.h",
            "vs/Windows Kits/10/Include/*/um/winsdkver.h",
        ) for p in staging.glob(pattern))
        if len(checked) < 5:
            raise ValueError("The prepared SDK is missing its compiler/runtime headers.")
        if sha256_file(LOCK_PATH) != lock_digest:
            raise ValueError("Windows input lock changed during preparation.")
        write_json(staging / RECEIPT, {
            "schemaVersion": 1, "lockSha256": lock_digest,
            "checkedFiles": {name: sha256_file(staging / name) for name in checked},
        })
        staging.rename(destination)
    check()


def check() -> None:
    lock = load_lock()
    env = environment()
    tools = tools_directory()
    input_record(VARIANTS["avx"])
    commands = [
        [env["CC"], "--version"], [env["RUSTC"], "--version"],
        [str(tools / "nsis/bin/makensis"), "-VERSION"],
        [str(tools / "wine/bin/wine"), "--version"],
        [env["LLVM_PROFDATA"], "show", str(tools / lock["pgo"]["profile"])],
        [env["RUSTC"], "--print", "target-libdir", "--target", lock["target"]],
    ]
    for command in commands:
        result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
        print(result.stdout.strip())
        if "target-libdir" in command:
            directory = Path(result.stdout.strip())
            if not directory.is_dir() or not any(directory.glob("libstd-*.rlib")):
                raise ValueError("The pinned Rust compiler is missing its Windows target libraries.")
    print(f"Windows inputs verified: {tools}")


def configure(variant: str) -> int:
    from .firefox_build import build_environment, configured_target
    from .setup import PROFILE_CONFIGS, SetupOptions, prepare as prepare_source, resolve_firefox_checkout

    check()
    env = environment()
    _value, source = resolve_firefox_checkout()
    if env.get("MERCURY_L10N_REPACK"):
        raise ValueError("Unset MERCURY_L10N_REPACK before configuring the base browser.")
    if env.get("MOZCONFIG") and Path(env["MOZCONFIG"]).resolve() != source / "mozconfig":
        raise ValueError("MOZCONFIG must refer to the mozconfig installed by mercury setup.")
    root = deployment_root()
    backup = root / "original-mozconfig"
    if (source / "mozconfig").is_file() and not backup.exists():
        shutil.copy2(source / "mozconfig", backup)
    variants = VARIANTS if variant == "all" else {variant: VARIANTS[variant]}
    records = {}
    status = 0
    for name, profile in variants.items():
        option = "--" + profile.removeprefix("mozconfig-")
        label, _config = PROFILE_CONFIGS[option]
        prepare_source(SetupOptions(label, profile, False))
        log = root / "logs" / f"configure-{name}.log"
        print(f"Configuring Windows {name}; log: {log}", flush=True)
        with log.open("w") as output:
            child = subprocess.run([str(tools_directory() / "python/bin/python3"),
                                    str(source / "mach"), "configure"], cwd=source, env=env,
                                   stdout=output, stderr=subprocess.STDOUT)
        if child.returncode:
            records[name] = {"configured": False, "exitCode": child.returncode, "log": str(log)}
            status = 1
            continue
        effective = build_environment(source, env=env)
        substs = effective.get("substs", {})
        target = configured_target(source)
        expected_pgo = name != "debug"
        if (substs.get("OS_ARCH") != "WINNT" or substs.get("TARGET_CPU") != "x86_64"
                or substs.get("CC_TYPE") != "clang-cl"
                or bool(substs.get("MOZ_PROFILE_USE")) != expected_pgo
                or substs.get("MOZ_PROFILE_GENERATE")
                or bool(substs.get("MOZ_LTO_CFLAGS")) != expected_pgo
                or substs.get("MOZ_LTO_RUST_CROSS") != ("full" if expected_pgo else None)
                or bool(substs.get("MOZ_DEBUG")) != (name == "debug")):
            records[name] = {"configured": False, "log": str(log),
                             "error": "Configured target or optimization policy differs"}
            status = 1
            continue
        records[name] = {"configured": True, "profile": profile, "artifactTag": target[1],
                         "objectDirectory": effective["topobjdir"], "log": str(log),
                         "configuration": {key: substs.get(key) for key in (
                             "TARGET_CPU", "CC_TYPE", "MOZ_PROFILE_USE", "MOZ_LTO_CFLAGS",
                             "MOZ_LTO_RUST_CROSS", "MOZ_DEBUG", "MOZ_OPTIMIZE_FLAGS",
                             "PROFILE_USE_CFLAGS", "PGO_JARLOG_PATH", "MOZ_WEBRTC",
                             "ENABLE_WEBDRIVER", "MOZ_PKG_FORMAT")},
                         "inputs": input_record(profile)}
    write_json(root / "configure-results.json", {
        "firefoxCommit": FIREFOX_COMMIT, "lockSha256": sha256_file(LOCK_PATH), "variants": records,
    })
    for name, record in records.items():
        print(f"{name}: {'configured' if record['configured'] else 'FAILED'}")
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mercury windows", description=__doc__)
    parser.add_argument("action", choices=("prepare", "check", "env", "configure"))
    parser.add_argument("--variant", choices=("all", *VARIANTS), default="all")
    parser.add_argument("--root", type=Path, help="Deployment directory (or MERCURY_WINDOWS_ROOT)")
    args = parser.parse_args(argv)
    if args.root:
        os.environ["MERCURY_WINDOWS_ROOT"] = str(args.root.expanduser().resolve())
    try:
        if args.action == "prepare":
            prepare()
        elif args.action == "check":
            check()
        elif args.action == "configure":
            return configure(args.variant)
        else:
            for name, value in environment().items():
                if value != os.environ.get(name):
                    print(f"export {name}={shlex.quote(value)}")
    except subprocess.CalledProcessError as error:
        print(f"Windows preparation command failed: {error}", file=sys.stderr)
        return error.returncode or 1
    return 0
