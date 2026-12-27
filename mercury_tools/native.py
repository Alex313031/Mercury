#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""Prepare official PGO for native Windows and macOS release builds."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .common import native_path, pgo_mode
from .firefox_build import NATIVE_RELEASE_PROFILES, digest_json, sha256_file, write_json
from .windows import unpack


TARGETS = {
    "windows": ("win32", "x86_64", "x86_64-pc-windows-msvc"),
    "macos-x64": ("darwin", "x86_64", "x86_64-apple-darwin"),
    "macos-arm64": ("darwin", "aarch64", "aarch64-apple-darwin"),
}
PGO_FILES = ("merged.profdata", "en-US.log")
RECEIPT = ".mercury-native-pgo.json"


def specification(target: str) -> dict:
    if target == "windows":
        from .windows import load_lock

        lock = load_lock()
        pgo = lock["pgo"]
    else:
        from .macos import load_lock

        lock = load_lock()
        pgo = lock["architectures"][target.removeprefix("macos-")]["pgo"]
    archive = next(item for item in lock["artifacts"]
                   if item["artifact"] == "public/build/profdata.tar.xz"
                   and item["task"] == pgo["taskId"] and item["runId"] == pgo["runId"])
    clang = next(item for item in lock["artifacts"] if item["artifact"] == "public/build/clang.tar.zst")
    rust = next(item for item in lock["artifacts"] if item["artifact"] == "public/build/rustc.tar.zst")
    llvm_version = re.search(r"-clang-(\d+)$", clang["name"])
    rust_version = re.search(r"-rust(?:-cross|-macos)?-(\d+\.\d+(?:\.\d+)?)$", rust["name"])
    if pgo["kind"] != "ordinary" or not llvm_version or not rust_version:
        raise ValueError("Unsupported native PGO kind or compiler version in the input lock.")
    version = rust_version[1]
    if version.count(".") == 1:
        version += ".0"
    return {
        "firefoxVersion": lock["firefoxVersion"], "firefoxCommit": lock["firefoxCommit"],
        "target": target, "artifact": archive, "llvmMajor": int(llvm_version[1]),
        "rustVersion": version,
    }


def deployment_root(parent=None) -> Path:
    parent = os.environ if parent is None else parent
    return native_path(parent.get("MERCURY_NATIVE_ROOT") or
                       str(Path.home() / ".mozbuild/mercury-native")).expanduser().resolve()


def profile_directory(target: str, parent=None) -> Path:
    return deployment_root(parent) / target / digest_json(specification(target))[:16]


def data_record(target: str, parent=None) -> dict:
    spec = specification(target)
    directory = profile_directory(target, parent)
    path = directory / RECEIPT
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Official PGO is missing; run mercury native prepare --target {target}.")
    receipt = json.loads(path.read_text())
    if receipt.get("schemaVersion") != 1 or receipt.get("specSha256") != digest_json(spec):
        raise ValueError("Native PGO receipt differs from the selected release inputs.")
    digests = {name: sha256_file(directory / name) for name in PGO_FILES}
    if digests != receipt.get("checkedFiles"):
        raise ValueError("Prepared native PGO files changed; restore the verified installation.")
    return {
        "specSha256": digest_json(spec), "installationSha256": sha256_file(path),
        "directory": directory.as_posix(), "pgoSha256": digests["merged.profdata"],
        "jarlogSha256": digests["en-US.log"],
    }


def prepare(target: str) -> None:
    from .linux import cached_download

    spec = specification(target)
    destination = profile_directory(target)
    if not (destination / RECEIPT).is_file():
        if destination.exists():
            raise ValueError(f"Incomplete native PGO installation exists: {destination}")
        archive = cached_download(deployment_root(), spec["artifact"])
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".prepare-", dir=destination.parent) as directory:
            staging = Path(directory) / "pgo"
            staging.mkdir()
            unpack(archive, staging)
            if specification(target) != spec:
                raise ValueError("Native PGO inputs changed during preparation.")
            write_json(staging / RECEIPT, {
                "schemaVersion": 1, "specSha256": digest_json(spec),
                "checkedFiles": {name: sha256_file(staging / name) for name in PGO_FILES},
            })
            staging.rename(destination)
    data_record(target)
    print(f"{target} PGO downloaded and verified: {destination}")


def require_host(target: str) -> None:
    system, cpu, _triple = TARGETS[target]
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine().lower(), platform.machine().lower())
    if sys.platform != system or machine != cpu:
        raise ValueError(f"Native {target} builds/checks require a {system} {cpu} host.")


def command_output(command: list[str], env: dict) -> str:
    return subprocess.run(command, env=env, capture_output=True, text=True, check=True).stdout.strip()


def toolchain(target: str, parent: dict) -> tuple[dict, dict]:
    require_host(target)
    spec = specification(target)
    state = native_path(parent.get("MOZBUILD_STATE_PATH") or str(Path.home() / ".mozbuild")).expanduser().resolve()
    suffix = ".exe" if target == "windows" else ""
    clang = state / "clang/bin"
    compiler = clang / ("clang-cl.exe" if target == "windows" else "clang")
    rustup = shutil.which("rustup", path=parent.get("PATH"))
    if parent.get("RUSTC"):
        rustc = native_path(parent["RUSTC"]).expanduser().resolve()
    elif rustup:
        try:
            rustc = native_path(command_output(
                [rustup, "which", "--toolchain", spec["rustVersion"], "rustc"], parent)).resolve()
        except subprocess.CalledProcessError as error:
            raise ValueError(f"Install the matching Rust first: rustup toolchain install {spec['rustVersion']} --profile minimal") from error
    else:
        raise ValueError("Rustup is missing; run Firefox bootstrap on the native host first.")
    tools = {
        "CC": compiler, "CXX": compiler if target == "windows" else clang / "clang++",
        "RUSTC": rustc, "CARGO": rustc.parent / ("cargo" + suffix),
        "LLVM_PROFDATA": clang / ("llvm-profdata" + suffix),
    }
    linker = clang / ("lld-link.exe" if target == "windows" else "ld64.lld")
    for path in (*tools.values(), linker):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"Missing native tool: {path}; bootstrap the pinned Firefox checkout on this host.")
    clang_version = command_output([str(compiler), "--version"], parent)
    rust_version = command_output([str(rustc), "-vV"], parent)
    clang_major = re.search(r"clang version (\d+)\.", clang_version)
    rust_llvm = re.search(r"^LLVM version: (\d+)\.", rust_version, re.MULTILINE)
    if (not clang_major or "Apple clang" in clang_version
            or int(clang_major[1]) != spec["llvmMajor"] or not rust_llvm
            or int(rust_llvm[1]) != spec["llvmMajor"]
            or f"release: {spec['rustVersion']}" not in rust_version.splitlines()
            or f"host: {TARGETS[target][2]}" not in rust_version.splitlines()):
        raise ValueError(f"Official PGO needs Clang/LLVM {spec['llvmMajor']} and Rust {spec['rustVersion']} with matching LLVM; refresh native tools.")
    paths = [str(clang), str(rustc.parent), *parent.get("PATH", "").split(os.pathsep)]
    env = {**parent, **{name: path.as_posix() for name, path in tools.items()},
           "MOZBUILD_STATE_PATH": state.as_posix(), "PATH": os.pathsep.join(dict.fromkeys(paths))}
    env["HOST_CC"], env["HOST_CXX"] = env["CC"], env["CXX"]
    if target == "windows":
        env["LINKER"] = linker.as_posix()
    versions = {"clang": clang_version, "rust": rust_version}
    return env, versions


def environment(profile: str, parent=None) -> dict:
    parent = dict(os.environ if parent is None else parent)
    target = NATIVE_RELEASE_PROFILES[profile]
    require_host(target)
    mode = pgo_mode(parent)
    for name in ("MOZ_PGO", "MOZ_PROFILE_GENERATE", "MOZ_PROFILE_USE", "MOZ_LTO",
                 "MOZ_AUTOMATION", "MOZ_FETCHES_DIR", "TASKCLUSTER_PGO_PROFILE_USE"):
        if parent.get(name):
            raise ValueError(f"Unset {name} before using the native PGO environment.")
    if mode == "local":
        if parent.get("MERCURY_NATIVE_PGO_DIR"):
            raise ValueError("Use a shell without exported official PGO tool settings for local training.")
        return {**parent, "MERCURY_PGO_MODE": mode}
    directory = profile_directory(target, parent)
    if not (directory / RECEIPT).is_file():
        raise ValueError(f"Official PGO is missing; run mercury native prepare --target {target}.")
    env, _versions = toolchain(target, parent)
    return {**env, "MERCURY_PGO_MODE": mode,
            "MERCURY_NATIVE_ROOT": deployment_root(parent).as_posix(),
            "MERCURY_NATIVE_PGO_DIR": directory.as_posix(),
            "MOZ_PGO_PROFILE_PATH": (directory / "merged.profdata").as_posix()}


def input_record(profile: str) -> dict:
    target = NATIVE_RELEASE_PROFILES[profile]
    env, versions = toolchain(target, dict(os.environ))
    return {**data_record(target), "versions": versions,
            "compilerSha256": sha256_file(native_path(env["CC"])),
            "rustcSha256": sha256_file(native_path(env["RUSTC"]))}


def check(target: str) -> None:
    data_record(target)
    env, versions = toolchain(target, dict(os.environ))
    print(versions["clang"])
    print(versions["rust"])
    print(command_output([env["LLVM_PROFDATA"], "show", str(profile_directory(target) / "merged.profdata")], env))
    library = command_output([env["RUSTC"], "--print", "target-libdir", "--target", TARGETS[target][2]], env)
    if not any(native_path(library).glob("libstd-*.rlib")):
        raise ValueError(f"The native Rust toolchain lacks libraries for {target}.")
    print(f"Native {target} PGO and compiler compatibility verified; SDK/configure/build checks remain separate.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mercury native", description=__doc__)
    parser.add_argument("action", choices=("prepare", "check"))
    parser.add_argument("--target", choices=("all", *TARGETS), required=True)
    parser.add_argument("--root", type=Path, help="PGO directory (or MERCURY_NATIVE_ROOT)")
    args = parser.parse_args(argv)
    if args.root:
        os.environ["MERCURY_NATIVE_ROOT"] = str(args.root.expanduser().resolve())
    if args.action == "check" and args.target == "all":
        parser.error("check needs one native target; all is only supported by prepare")
    try:
        for target in TARGETS if args.target == "all" else (args.target,):
            if args.action == "prepare":
                prepare(target)
            else:
                check(target)
    except subprocess.CalledProcessError as error:
        print(error.stderr or str(error), file=sys.stderr)
        return error.returncode or 1
    return 0
