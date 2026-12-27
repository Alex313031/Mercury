#!/usr/bin/env python3

"""Package Mercury with Firefox's native platform workflow."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import re
import subprocess
import sys
from pathlib import Path

from .common import mach_command, run
from .firefox_build import (
    build_environment, build_platform, command_environment, completed_build, configured_checkout, configured_target,
    packaging_inputs, require_base_locale,
)
from .package_identity import inspect_package, target_architecture, write_package_receipt


HELP = """Package Mercury with Firefox's native platform packaging workflow.

Usage: ./mercury package

Firefox selects the output for the configured target: an XZ archive on Linux,
a TAR or DMG on macOS (depending on the effective configuration), or a ZIP
and full installer on Windows. `mach package` prints
the exact output path. A completed mercury build provenance record is required;
verified packages receive a matching .mercury.json record. Inspecting Windows
installers or macOS DMGs also requires 7zz or 7z on PATH.
MOZ_SIMPLE_PACKAGE_NAME may override the package basename. Outputs are read
from dist/package_name.txt and verified independently of their filenames.
Set MOZ_MAKE_FLAGS="-j8" (or "-j 8") to request eight
parallel make jobs. Mercury's mozconfigs read the variable at invocation time;
leave it unset or empty for automatic parallelism. Rerun mercury setup with your
chosen profile after updating Mercury to refresh the installed mozconfig.
"""


PACKAGE_SUFFIXES = ('.tar.xz', '.tar.bz2', '.tar.gz', '.tar', '.zip', '.dmg')
SAFE_PACKAGE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]*')


def file_stamp(path: Path):
    if path.is_symlink():
        raise ValueError(f'Package output must not be a symbolic link: {path}')
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f'Package output must be a regular file: {path}')
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def package_snapshot(dist: Path) -> dict:
    paths = [dist / 'package_name.txt']
    if dist.is_dir():
        paths.extend(path for path in dist.iterdir()
                     if path.name.endswith((*PACKAGE_SUFFIXES, '.exe')))
    return {path: file_stamp(path) for path in paths}


def produced_packages(dist: Path, platform: str, before: dict) -> list[Path]:
    manifest = dist / 'package_name.txt'
    stamp = file_stamp(manifest)
    if stamp is None or stamp == before.get(manifest) or not 0 < stamp[0] <= 1024:
        raise ValueError('mach package did not produce a fresh package_name.txt.')
    name = manifest.read_text(encoding='utf-8').removesuffix('\n')
    if SAFE_PACKAGE_NAME.fullmatch(name) is None or not name.endswith(PACKAGE_SUFFIXES):
        raise ValueError(f'Invalid package_name.txt entry: {name!r}')
    paths = [dist / name]
    if platform == 'windows':
        if not name.endswith('.zip'):
            raise ValueError('Windows packaging must declare a ZIP package.')
        paths.append(dist / f'{name[:-4]}.installer.exe')
    for path in paths:
        stamp = file_stamp(path)
        if stamp is None or not stamp[0] or stamp == before.get(path):
            raise ValueError(f'mach package did not produce a fresh package: {path}')
    return paths


def package() -> None:
    override = os.environ.get('MOZ_SIMPLE_PACKAGE_NAME')
    if override and SAFE_PACKAGE_NAME.fullmatch(override) is None:
        raise ValueError('MOZ_SIMPLE_PACKAGE_NAME must be a simple filename without directories.')
    source_directory = configured_checkout()
    env = command_environment(source_directory)
    environment = build_environment(source_directory)
    require_base_locale(environment)
    build = completed_build(source_directory, environment)
    platform = build_platform(environment)
    profile_platform, tag = configured_target(source_directory)
    if profile_platform != platform:
        raise ValueError('Object directory target differs from the selected mozconfig.')
    dist = Path(environment['topobjdir']) / 'dist'
    packaging = packaging_inputs()
    before = package_snapshot(dist)
    print("Packaging Mercury with Firefox mach...", flush=True)
    run(mach_command(["package", "--verbose"]), cwd=source_directory, env=env)
    if completed_build(source_directory, environment) != build:
        raise ValueError('Build record changed while packaging.')
    produced = produced_packages(dist, platform, before)
    identities = []
    for path in produced:
        identity = inspect_package(path, platform, locale='en-US',
                                   architecture=target_architecture(tag), env=env)
        if identity['buildID'] != build['buildID']:
            raise ValueError(f'Package BuildID differs from the completed build: {path}')
        identities.append((path, identity))
    if any(identity != identities[0][1] for _path, identity in identities):
        raise ValueError('Generated packages contain different browser builds.')
    if platform == 'windows' and not ({'.zip', '.exe'} <= {path.suffix for path in produced}):
        raise ValueError('Windows packaging must produce both ZIP and full EXE.')
    if packaging_inputs() != packaging:
        raise ValueError('Packaging tools or templates changed; rerun mercury package.')
    for path, identity in identities:
        write_package_receipt(path, identity, build, packaging)
        print(f'Verified package and provenance: {path}')


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments in (["-h"], ["--help"]):
        print(HELP, end="")
        return 0
    if arguments:
        print(f"Unknown option: {arguments[0]}", file=sys.stderr)
        print(HELP, end="", file=sys.stderr)
        return 2

    try:
        package()
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
