#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""Prepare locked Linux compilers, sysroots, and official Firefox PGO."""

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
import tempfile
from pathlib import Path

from . import REPOSITORY_ROOT
from .common import pgo_mode
from .firefox_build import LINUX_RELEASE_PROFILES, sha256_file, write_json
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION
from .windows import TASK_API, archive_path, download, unpack


LOCK_PATH = REPOSITORY_ROOT / "build-config/linux.json"
TARGETS = {"x64": "x86_64-unknown-linux-gnu", "arm64": "aarch64-unknown-linux-gnu"}
RECEIPT = ".mercury-linux.json"
PGO_FILES = ("merged.profdata", "en-US.log")


def load_lock() -> dict:
    lock = json.loads(LOCK_PATH.read_text())
    if (lock.get("schemaVersion") != 1 or lock.get("firefoxCommit") != FIREFOX_COMMIT
            or lock.get("firefoxVersion") != FIREFOX_VERSION
            or lock.get("host") != TARGETS["x64"]):
        raise ValueError("Linux input lock differs from the selected Firefox release.")
    seen = set()
    for item in lock["artifacts"]:
        expected = f"{TASK_API}{item['task']}/runs/{item['runId']}/artifacts/{item['artifact']}"
        if (re.fullmatch(r"public/build/[A-Za-z0-9_.-]+", item["artifact"]) is None
                or item["url"] != expected or item["artifact"] in seen
                or re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is None
                or not isinstance(item["size"], int) or item["size"] <= 0):
            raise ValueError("Invalid or duplicate Linux artifact.")
        seen.add(item["artifact"])
    pgo = lock["pgo"]
    profiles = [item for item in lock["artifacts"]
                if item["artifact"] == "public/build/profdata.tar.xz"]
    if (pgo["kind"] != "ordinary" or (pgo["profile"], pgo["jarlog"]) != PGO_FILES
            or len(profiles) != 1 or profiles[0]["task"] != pgo["taskId"]
            or profiles[0]["runId"] != pgo["runId"]):
        raise ValueError("Invalid Linux PGO artifact mapping.")
    return lock


def deployment_root(parent=None) -> Path:
    parent = os.environ if parent is None else parent
    return Path(parent.get("MERCURY_LINUX_ROOT") or
                Path.home() / ".mozbuild/mercury-linux").expanduser().resolve()


def tools_directory(parent=None) -> Path:
    return deployment_root(parent) / "toolchains" / sha256_file(LOCK_PATH)[:16]


def require_host() -> None:
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("Locked Linux tools require a Linux x86_64 host; use local PGO on ARM64 hosts.")


def read_receipt(parent=None) -> tuple[Path, dict]:
    require_host()
    tools = tools_directory(parent)
    path = tools / RECEIPT
    if not path.is_file() or path.is_symlink():
        raise ValueError("Linux inputs are not prepared; run ./mercury linux prepare.")
    receipt = json.loads(path.read_text())
    if (receipt.get("schemaVersion") != 1 or receipt.get("lockSha256") != sha256_file(LOCK_PATH)
            or set(receipt.get("checkedFiles", {})) != set(PGO_FILES)):
        raise ValueError("Linux installation receipt differs from the current input lock.")
    return tools, receipt


def environment(profile: str, parent=None) -> dict:
    if profile not in LINUX_RELEASE_PROFILES:
        raise ValueError(f"Not a Linux release profile: {profile}")
    parent = dict(os.environ if parent is None else parent)
    mode = pgo_mode(parent)
    for variable in ("MOZ_AUTOMATION", "MOZ_FETCHES_DIR", "MOZ_PGO", "MOZ_PROFILE_GENERATE",
                     "MOZ_PROFILE_USE", "MOZ_LTO", "TASKCLUSTER_PGO_PROFILE_USE",
                     "MACH_USE_SYSTEM_PYTHON"):
        if parent.get(variable):
            raise ValueError(f"Unset {variable} before using the Linux PGO environment.")
    if mode == "local":
        cpu = "aarch64" if profile == "mozconfig-arm64" else "x86_64"
        if sys.platform != "linux" or platform.machine() not in {cpu, "arm64" if cpu == "aarch64" else "amd64"}:
            raise ValueError("Local Linux PGO requires a host that can run the target architecture.")
        if parent.get("MERCURY_LINUX_TOOLS"):
            raise ValueError("Use a shell without exported Linux tool settings for local PGO.")
        return {**parent, "MERCURY_PGO_MODE": mode}
    load_lock()
    tools, _receipt = read_receipt(parent)
    prefixes = [tools / path for path in (
        "python/bin", "clang/bin", "rustc/bin", "nasm", "cbindgen", "node/bin", "pkgconf", "uv",
    )]
    paths = [str(p) for p in prefixes] + parent.get("PATH", "").split(os.pathsep)
    libraries = [str(tools / "clang/lib"), *parent.get("LD_LIBRARY_PATH", "").split(os.pathsep)]
    return {
        **parent, "MERCURY_PGO_MODE": mode, "MERCURY_LINUX_ROOT": str(deployment_root(parent)),
        "MERCURY_LINUX_TOOLS": str(tools), "MOZBUILD_STATE_PATH": str(tools),
        "CC": str(tools / "clang/bin/clang"), "CXX": str(tools / "clang/bin/clang++"),
        "HOST_CC": str(tools / "clang/bin/clang"), "HOST_CXX": str(tools / "clang/bin/clang++"),
        "RUSTC": str(tools / "rustc/bin/rustc"), "CARGO": str(tools / "rustc/bin/cargo"),
        "LLVM_PROFDATA": str(tools / "clang/bin/llvm-profdata"),
        "MOZ_PGO_PROFILE_PATH": str(tools / "merged.profdata"),
        "MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE": "none",
        "PATH": os.pathsep.join(dict.fromkeys(paths)),
        "LD_LIBRARY_PATH": os.pathsep.join(dict.fromkeys(filter(None, libraries))),
    }


def input_record() -> dict:
    load_lock()
    tools, receipt = read_receipt()
    digests = {name: sha256_file(tools / name) for name in PGO_FILES}
    if digests != receipt["checkedFiles"]:
        raise ValueError("Prepared Linux PGO inputs changed; restore the locked installation.")
    return {
        "lockSha256": sha256_file(LOCK_PATH), "installationSha256": sha256_file(tools / RECEIPT),
        "directory": str(tools), "pgoSha256": digests["merged.profdata"],
        "jarlogSha256": digests["en-US.log"],
    }


def cached_download(root: Path, item: dict) -> Path:
    archive = archive_path(root, item)
    if not archive.exists():
        for name in ("windows", "macos"):
            other = Path(os.environ.get(f"MERCURY_{name.upper()}_ROOT") or
                         Path.home() / f".mozbuild/mercury-{name}").expanduser()
            candidate = archive_path(other, item)
            if (candidate.is_file() and candidate.stat().st_size == item["size"]
                    and sha256_file(candidate) == item["sha256"]):
                archive.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(candidate, archive)
                except OSError:
                    break
                print(f"Reusing cached {item['artifact']}...", flush=True)
                return archive
    return download(root, item)


def prepare() -> None:
    require_host()
    lock = load_lock()
    digest = sha256_file(LOCK_PATH)
    root = deployment_root()
    destination = tools_directory()
    if (destination / RECEIPT).is_file():
        check("all")
        return
    if destination.exists():
        raise ValueError(f"Incomplete Linux installation exists: {destination}")
    if not shutil.which("zstd"):
        raise ValueError("Install zstd before preparing the Linux inputs.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        archives = list(pool.map(lambda item: cached_download(root, item), lock["artifacts"]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=destination.parent) as directory:
        staging = Path(directory) / "tools"
        staging.mkdir()
        for item, archive in zip(lock["artifacts"], archives):
            print(f"Extracting {item['artifact']}...", flush=True)
            unpack(archive, staging)
        if sha256_file(LOCK_PATH) != digest:
            raise ValueError("Linux input lock changed during preparation.")
        write_json(staging / RECEIPT, {
            "schemaVersion": 1, "lockSha256": digest,
            "checkedFiles": {name: sha256_file(staging / name) for name in PGO_FILES},
        })
        staging.rename(destination)
    check("all")


def check(arch: str) -> None:
    load_lock()
    parent = {**os.environ, "MERCURY_PGO_MODE": "official"}
    env = environment("mozconfig", parent)
    tools = tools_directory()
    input_record()
    for command in ([env["CC"], "--version"], [env["RUSTC"], "-vV"],
                    [env["LLVM_PROFDATA"], "show", str(tools / "merged.profdata")]):
        result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
        print(result.stdout.strip())
    for path in ("clang/bin/ld.lld", "rustc/bin/cargo", "pkgconf/pkg-config"):
        if not os.access(tools / path, os.X_OK):
            raise ValueError(f"Missing executable Linux tool: {path}")
    for target_arch in TARGETS if arch == "all" else (arch,):
        target = TARGETS[target_arch]
        result = subprocess.run([env["RUSTC"], "--print", "target-libdir", "--target", target],
                                env=env, capture_output=True, text=True, check=True)
        if not any(Path(result.stdout.strip()).glob("libstd-*.rlib")):
            raise ValueError(f"The locked Rust compiler is missing libraries for {target}.")
        cpu = "aarch64" if target_arch == "arm64" else "x86_64"
        if not (tools / f"sysroot-{cpu}-linux-gnu/usr/include/stdio.h").is_file():
            raise ValueError(f"The locked {cpu} Linux sysroot is incomplete.")
        print(f"Linux {target_arch} Rust libraries and sysroot found.")
    print(f"Linux inputs verified: {tools}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mercury linux", description=__doc__)
    parser.add_argument("action", choices=("prepare", "check", "env"))
    parser.add_argument("--arch", choices=("all", *TARGETS), default="all")
    parser.add_argument("--root", type=Path, help="Deployment directory (or MERCURY_LINUX_ROOT)")
    args = parser.parse_args(argv)
    if args.root:
        os.environ["MERCURY_LINUX_ROOT"] = str(args.root.expanduser().resolve())
    try:
        if args.action == "prepare":
            prepare()
        elif args.action == "check":
            check(args.arch)
        else:
            profile = "mozconfig-arm64" if args.arch == "arm64" else "mozconfig"
            for name, value in environment(profile).items():
                if value != os.environ.get(name):
                    print(f"export {name}={shlex.quote(value)}")
    except subprocess.CalledProcessError as error:
        print(error.stderr or str(error), file=sys.stderr)
        return error.returncode or 1
    return 0
