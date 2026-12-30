#!/usr/bin/env python3

"""Validate prepared Mercury sources and record build inputs."""

# Copyright (c) 2026 Alex313031 and gz83.

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .common import git_output, mach_command, native_path, pgo_mode
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION, REPOSITORY_ROOT

BUILD_RECORD = "mercury-build.json"
BUILD_RECORD_SCHEMA = 2

PROFILE_ARTIFACT_TAGS = {
    "mozconfig": ("linux", "linux-x86_64-avx"),
    "mozconfig-sse3": ("linux", "linux-x86_64-sse3"),
    "mozconfig-sse4": ("linux", "linux-x86_64-sse4"),
    "mozconfig-avx2": ("linux", "linux-x86_64-avx2"),
    "mozconfig-arm64": ("linux", "linux-aarch64-arm64"),
    "mozconfig-debug": ("linux", "linux-x86_64-avx-debug"),
    "mozconfig-win": ("windows", "windows-x86_64-avx"),
    "mozconfig-win-sse3": ("windows", "windows-x86_64-sse3"),
    "mozconfig-win-sse4": ("windows", "windows-x86_64-sse4"),
    "mozconfig-win-avx2": ("windows", "windows-x86_64-avx2"),
    "mozconfig-win-debug": ("windows", "windows-x86_64-avx-debug"),
    "mozconfig-win-msvc-cross": ("windows", "windows-x86_64-avx"),
    "mozconfig-win-msvc-cross-sse3": ("windows", "windows-x86_64-sse3"),
    "mozconfig-win-msvc-cross-sse4": ("windows", "windows-x86_64-sse4"),
    "mozconfig-win-msvc-cross-avx2": ("windows", "windows-x86_64-avx2"),
    "mozconfig-win-msvc-cross-debug": ("windows", "windows-x86_64-avx-debug"),
    "mozconfig-macos-x64": ("macos", "macos-x86_64-avx2"),
    "mozconfig-macos-x64-cross": ("macos", "macos-x86_64-avx2"),
    "mozconfig-macos-arm64": ("macos", "macos-arm64"),
    "mozconfig-macos-arm64-cross": ("macos", "macos-arm64"),
}

LINUX_RELEASE_PROFILES = {name for name, (target, _tag) in PROFILE_ARTIFACT_TAGS.items()
                          if target == "linux" and name != "mozconfig-debug"}
NATIVE_RELEASE_PROFILES = {
    "mozconfig-win": "windows", "mozconfig-win-sse3": "windows",
    "mozconfig-win-sse4": "windows", "mozconfig-win-avx2": "windows",
    "mozconfig-macos-x64": "macos-x64", "mozconfig-macos-arm64": "macos-arm64",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def digest_json(value: object) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    staging = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def configured_profile(source: Path) -> str:
    from .setup import PROFILE_CONFIGS

    active = source / "mozconfig"
    override = os.environ.get("MOZCONFIG")
    if override and native_path(override).resolve() != active.resolve():
        raise ValueError("MOZCONFIG must select the mozconfig installed by mercury setup.")
    contents = active.read_bytes() if active.is_file() else None
    matches = [name for name in sorted({item[1] for item in PROFILE_CONFIGS.values()})
               if contents == (REPOSITORY_ROOT / "mozconfigs" / name).read_bytes()]
    if len(matches) != 1:
        raise ValueError("Missing, modified or stale mozconfig; rerun mercury setup with the intended profile.")
    return matches[0]


def configured_target(source: Path) -> tuple[str, str]:
    profile = configured_profile(source)
    if profile not in PROFILE_ARTIFACT_TAGS:
        raise ValueError(f'No artifact target is declared for {profile}.')
    return PROFILE_ARTIFACT_TAGS[profile]


def read_build_id(object_directory: Path) -> str:
    path = object_directory / 'buildid.h'
    match = re.search(r'^#define MOZ_BUILDID (\d{14})$', path.read_text(), re.MULTILINE)
    if match is None:
        raise ValueError(f'Missing or invalid build ID: {path}')
    return match.group(1)


def require_base_locale(environment: dict) -> None:
    """AB_CD is a Make variable; configure exports MOZ_UI_LOCALE."""
    substs = environment.get('substs')
    locale = substs.get('MOZ_UI_LOCALE') if isinstance(substs, dict) else None
    if locale != 'en-US':
        raise ValueError(
            f'Base builds and packages require MOZ_UI_LOCALE=en-US; found {locale!r}.'
        )


def build_platform(environment: dict) -> str:
    substs = environment.get('substs')
    toolkit = substs.get('MOZ_WIDGET_TOOLKIT') if isinstance(substs, dict) else None
    platform = {'gtk': 'linux', 'windows': 'windows', 'cocoa': 'macos'}.get(toolkit)
    if platform is None:
        raise ValueError(f'Unknown configured target toolkit: {toolkit!r}')
    return platform


def configured_checkout() -> Path:
    from .setup import (
        DIRECTORY_OVERLAYS, FILE_OVERLAYS, PATCH_FILES, inspect_patches,
        resolve_firefox_checkout,
    )

    _value, source = resolve_firefox_checkout()
    mach = source / "mach"
    if not mach.is_file() or (os.name != "nt" and not os.access(mach, os.X_OK)):
        raise ValueError(f"Firefox mach is missing or not executable: {mach}")
    for name in ("version.txt", "version_display.txt"):
        if (source / "browser/config" / name).read_text().strip() != FIREFOX_VERSION:
            raise ValueError("Firefox source version differs from release.json.")
    pending = [patch.name for patch, status in inspect_patches(source, PATCH_FILES)
               if status != "applied"]
    if pending:
        raise ValueError("Mercury patches are not applied; run mercury setup: " + ", ".join(pending))
    pairs = list(FILE_OVERLAYS) + [("mozconfigs/ga", "ga")]
    for origin, target in DIRECTORY_OVERLAYS:
        expected = REPOSITORY_ROOT / origin
        actual = source / target
        expected_files = {p.relative_to(expected) for p in expected.rglob("*") if p.is_file()}
        actual_files = {p.relative_to(actual) for p in actual.rglob("*") if p.is_file()}
        if expected_files != actual_files:
            raise ValueError(f"Missing or stale Mercury overlay: {actual}; rerun mercury setup.")
        pairs.extend((str(Path(origin) / p), str(Path(target) / p)) for p in expected_files)
    for origin, target in pairs:
        actual = source / target
        if (not actual.is_file() or actual.is_symlink()
                or sha256_file(actual) != sha256_file(REPOSITORY_ROOT / origin)):
            raise ValueError(f"Missing or stale Mercury input: {actual}; rerun mercury setup.")
    configured_profile(source)
    return source


def git_revision(source: Path) -> str:
    revision = git_output(
        ['-c', 'core.fsmonitor=false', '-C', str(source),
         'rev-parse', '--show-toplevel', 'HEAD'],
        stderr=subprocess.DEVNULL,
    ).splitlines()
    if (len(revision) != 2 or native_path(revision[0]).resolve() != source.resolve()
            or re.fullmatch(r'[0-9a-f]{40}', revision[1]) is None):
        raise ValueError(f'Expected a Git work-tree root with a valid HEAD: {source}')
    return revision[1]


def worktree_digest(source: Path) -> str:
    command = ["git", "-c", "core.fsmonitor=false", "-C", str(source)]
    digest = hashlib.sha256(git_revision(source).encode() + b'\0')
    digest.update(subprocess.check_output(
        [*command, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD", "--"]
    ))
    digest.update(b'\0')
    names = subprocess.check_output(
        [*command, "ls-files", "--others", "--exclude-standard", "-z"]
    ).split(b"\0")
    for raw in sorted(filter(None, names)):
        path = source / os.fsdecode(raw)
        digest.update(raw + b"\0")
        if path.is_symlink():
            digest.update(os.fsencode(os.readlink(path)))
        elif path.is_file():
            digest.update(sha256_file(path).encode())
    return digest.hexdigest()


def repository_digest(paths) -> str:
    return digest_json({
        p.relative_to(REPOSITORY_ROOT).as_posix(): sha256_file(p)
        for p in sorted(set(paths))
    })


def packaging_inputs() -> str:
    """Track packaging tools/templates separately from compiled browser inputs."""
    modules = (
        "__init__", "common", "release_config", "setup", "linux", "native", "windows", "macos", "firefox_build",
        "package", "package_identity", "make_deb", "make_rpm", "make_portable",
        "repackage_locales", "prepare_l10n", "l10n/__init__",
        "l10n/locale_manager", "l10n/artifact_manager",
    )
    paths = [REPOSITORY_ROOT / "mercury"]
    paths.extend(REPOSITORY_ROOT / "mercury_tools" / f"{name}.py" for name in modules)
    paths.extend(p for p in (REPOSITORY_ROOT / "packaging").rglob("*") if p.is_file())
    return repository_digest(paths)


def build_inputs(source: Path) -> dict:
    from .setup import DIRECTORY_OVERLAYS, FILE_OVERLAYS, PATCH_FILES

    profile = configured_profile(source)
    paths = [REPOSITORY_ROOT / name for name in (
        'release.json', 'patches/manifest.json', 'mozconfigs/ga',
        f'mozconfigs/{profile}', *(origin for origin, _target in FILE_OVERLAYS),
    )]
    paths.extend(PATCH_FILES)
    for origin, _target in DIRECTORY_OVERLAYS:
        paths.extend(p for p in (REPOSITORY_ROOT / origin).rglob('*') if p.is_file())
    parent = os.environ
    windows_inputs = None
    macos_inputs = None
    linux_inputs = None
    native_inputs = None
    if profile.startswith("mozconfig-win-msvc-cross"):
        from .windows import LOCK_PATH, environment as windows_environment, input_record

        paths.append(LOCK_PATH)
        parent = windows_environment()
        windows_inputs = input_record(profile)
    elif profile in {"mozconfig-macos-x64-cross", "mozconfig-macos-arm64-cross"}:
        from .macos import LOCK_PATH, environment as macos_environment, input_record

        paths.append(LOCK_PATH)
        parent = macos_environment(profile)
        macos_inputs = input_record(profile)
    elif profile in LINUX_RELEASE_PROFILES:
        from .linux import LOCK_PATH, environment as linux_environment, input_record

        parent = linux_environment(profile)
        linux_inputs = {"mode": pgo_mode(parent)}
        if linux_inputs["mode"] == "official":
            paths.append(LOCK_PATH)
            linux_inputs.update(input_record())
    elif profile in NATIVE_RELEASE_PROFILES:
        from .native import environment as native_environment, input_record

        parent = native_environment(profile)
        native_inputs = {"mode": pgo_mode(parent)}
        if native_inputs["mode"] == "official":
            native_inputs.update(input_record(profile))
    environment = {name: parent.get(name, "") for name in (
        "CC", "CXX", "HOST_CC", "HOST_CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS",
        "RUSTFLAGS", "RUSTC", "MOZ_MACOS_SDK", "MOZ_BUILD_DATE",
        "MOZ_PGO_PROFILE_PATH", "MOZ_FETCHES_DIR", "MOZ_AUTOMATION",
    )}
    result = {
        "firefoxCommit": FIREFOX_COMMIT, "version": FIREFOX_VERSION,
        "profile": profile, "repositoryInputs": repository_digest(paths),
        "sourceChanges": worktree_digest(source), "environment": environment,
    }
    if windows_inputs is not None:
        result["windowsToolchain"] = windows_inputs
    if macos_inputs is not None:
        result["macosToolchain"] = macos_inputs
    if linux_inputs is not None:
        result["linuxPgo"] = linux_inputs
    if native_inputs is not None:
        result["nativePgo"] = native_inputs
    return result


def command_environment(source: Path, env=None):
    profile = configured_profile(source)
    if profile.startswith("mozconfig-win-msvc-cross"):
        from .windows import environment

        return environment(env)
    if profile in {"mozconfig-macos-x64-cross", "mozconfig-macos-arm64-cross"}:
        from .macos import environment

        return environment(profile, env)
    if profile in LINUX_RELEASE_PROFILES:
        from .linux import environment

        return environment(profile, env)
    if profile in NATIVE_RELEASE_PROFILES:
        from .native import environment

        return environment(profile, env)
    return env


def build_environment(source: Path, verbose: bool = True, *, env=None) -> dict:
    env = command_environment(source, env)
    descriptor, name = tempfile.mkstemp(prefix='mercury-environment-', suffix='.json')
    os.close(descriptor)
    output = Path(name)
    try:
        command = ['environment', '--format', 'json', '--output', str(output)]
        if verbose:
            command.append('--verbose')
        subprocess.run(mach_command(command), cwd=source, env=env, check=True)
        environment = json.loads(output.read_text())
    finally:
        output.unlink(missing_ok=True)
    if (not isinstance(environment, dict)
            or not isinstance(environment.get('topobjdir'), str)
            or not environment['topobjdir']):
        raise ValueError("mach environment did not report an object directory.")
    return environment


def completed_build(source: Path, environment: dict) -> dict:
    record = Path(environment["topobjdir"]) / BUILD_RECORD
    if not record.is_file() or record.is_symlink():
        raise ValueError("No Mercury build record; run mercury build before packaging or running.")
    value = json.loads(record.read_text())
    if (not isinstance(value, dict) or value.get("schemaVersion") != BUILD_RECORD_SCHEMA
            or value.get("inputs") != build_inputs(source)
            or value.get("buildID") != read_build_id(Path(environment["topobjdir"]))):
        raise ValueError("Build record is outdated, or inputs/object BuildID changed; rerun mercury build.")
    return value
