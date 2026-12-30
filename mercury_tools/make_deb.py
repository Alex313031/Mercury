#!/usr/bin/env python3

"""Build a Mercury Debian package with Firefox's repackage tooling."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import List, Optional, Tuple

from . import REPOSITORY_ROOT
from .common import (
    tool_command,
    default_source_directory,
    mach_command,
    native_path,
    run,
    target_platform,
)
from .firefox_build import (
    build_inputs, command_environment, configured_checkout, configured_target,
)
from .package_identity import validate_base_package


PACKAGE_NAME = "mercury-browser"
INSTALL_PATH = "usr/lib/mercury"
SUPPORTED_SUFFIXES = (".tar.xz", ".tar.bz2", ".tar.gz")
REQUIRED_COMMANDS = ("dh", "dpkg-buildpackage", "dpkg-deb", "git")
SAFE_ARCHIVE_ROOT = re.compile(r"^[A-Za-z0-9._+-]+$")
ARCHITECTURES = {
    "amd64": ("x86_64", "amd64"),
    "x86_64": ("x86_64", "amd64"),
    "arm64": ("aarch64", "arm64"),
    "aarch64": ("aarch64", "arm64"),
}

HELP = """Build a Debian package with Firefox's `mach repackage deb` workflow.

Usage: ./mercury deb [options] [archive]

Archives produced by `./mach package` in .tar.xz, .tar.bz2, or .tar.gz
format from the current pinned en-US build are supported. The matching
.mercury.json provenance record from mercury package is required.
If archive is omitted, the script searches this
repository and $MOZ_SRC_DIR/obj-*/dist/ for exactly one Mercury archive.

Options:
  -o, --output FILE  Write the package to FILE
  -h, --help         Show this help

Environment variables:
  MOZ_SRC_DIR       Firefox checkout prepared by mercury setup
  L10NBASEDIR       Workspace created by mercury l10n prepare (required)
  DEB_ARCH          Target architecture: amd64, arm64, x86_64,
                    or aarch64 (default: detected from the archive)
  DEB_BUILD_NUMBER  Debian build number (default: 1)
"""


class HelpRequested(Exception):
    """Raised when command-line help was requested."""


class UsageError(Exception):
    """Raised for an invalid command line."""

    def __init__(self, message: str, *, show_help: bool = False) -> None:
        super().__init__(message)
        self.show_help = show_help


def parse_arguments(arguments: List[str]) -> Tuple[Optional[str], Optional[str]]:
    archive = None
    output = None
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument in {"-o", "--output"}:
            if index + 1 >= len(arguments):
                raise UsageError(f"{argument} requires a file path.")
            output = arguments[index + 1]
            index += 2
        elif argument in {"-h", "--help"}:
            raise HelpRequested
        elif argument.startswith("-"):
            raise UsageError(f"Unknown option: {argument}", show_help=True)
        else:
            if archive:
                raise UsageError("Only one archive may be specified.")
            archive = argument
            index += 1
    return archive, output


def validate_firefox_checkout(script_directory: Path, source_value: str) -> Path:
    os.environ['MOZ_SRC_DIR'] = source_value
    source_directory = configured_checkout()
    if not (script_directory / 'packaging/debian/control.in').is_file():
        raise ValueError('Mercury Debian templates are missing.')
    return source_directory


def validate_l10n_workspace(
    script_directory: Path, source_directory: Path
) -> None:
    workspace_value = os.environ.get("L10NBASEDIR")
    if not workspace_value or not native_path(workspace_value).is_dir():
        raise ValueError(
            "L10NBASEDIR must point to a workspace created by mercury l10n prepare."
        )
    workspace = native_path(workspace_value).resolve()
    os.environ["L10NBASEDIR"] = str(workspace)

    run(
        [
            *tool_command("l10n", "locales", "validate-workspace"),
            "--changesets",
            str(source_directory / "browser/locales/l10n-changesets.json"),
            "--workspace",
            str(workspace),
            "--translations",
            str(script_directory / "l10n/translations.json"),
            "--reference-root",
            str(source_directory / "browser/locales/en-US"),
        ]
    )


def discover_archives(script_directory: Path, source_directory: Path) -> List[Path]:
    archives = []
    for suffix in SUPPORTED_SUFFIXES:
        archives.extend(script_directory.glob(f"[Mm]ercury*{suffix}"))
    for suffix in SUPPORTED_SUFFIXES:
        archives.extend(source_directory.glob(f"obj-*/dist/[Mm]ercury*{suffix}"))
    return archives


def resolve_archive(
    archive_value: Optional[str], script_directory: Path, source_directory: Path
) -> Path:
    if not archive_value:
        archives = discover_archives(script_directory, source_directory)
        if len(archives) != 1:
            raise ValueError(
                "Expected exactly one Mercury package archive, "
                f"found {len(archives)}.\nPass the desired archive path explicitly."
            )
        archive = archives[0]
    else:
        archive = native_path(archive_value)

    if not archive.is_file():
        raise ValueError(f"Archive not found: {archive}")
    if not str(archive).endswith(SUPPORTED_SUFFIXES):
        raise ValueError(f"Unsupported archive format: {archive}")
    if not archive.is_absolute():
        archive = Path.cwd() / archive
    return archive.parent.resolve() / archive.name


def validate_archive_layout(archive: Path) -> None:
    """Debian's repackager requires a safe, single top-level application root."""
    try:
        with tarfile.open(archive, mode="r|*") as package:
            applications = [member for member in package
                            if re.fullmatch(r"[^/]+/application\.ini", member.name)]
        if len(applications) != 1 or not applications[0].isfile():
            raise ValueError(f'Expected one regular top-level application.ini in {archive}.')
        root = applications[0].name.split('/', 1)[0]
        if SAFE_ARCHIVE_ROOT.fullmatch(root) is None or root in {'.', '..'}:
            raise ValueError(f'Unsafe top-level archive directory: {root}')
    except (EOFError, OSError, tarfile.TarError) as error:
        raise ValueError(f'Unable to read Mercury archive: {archive}: {error}') from error


def architecture_options(detected_architecture: str) -> Tuple[str, str]:
    requested_architecture = os.environ.get("DEB_ARCH") or detected_architecture
    try:
        mach_architecture, debian_architecture = ARCHITECTURES[
            requested_architecture
        ]
    except KeyError as error:
        raise ValueError(
            f"Unsupported Debian architecture: {requested_architecture}"
        ) from error
    if debian_architecture != detected_architecture:
        raise ValueError(
            f"DEB_ARCH={requested_architecture} does not match the archive "
            f"architecture ({detected_architecture})."
        )
    return mach_architecture, debian_architecture


def build_package(archive_value: Optional[str], output_value: Optional[str]) -> None:
    script_directory = REPOSITORY_ROOT
    template_directory = script_directory / "packaging/debian"
    source_value = os.environ.get("MOZ_SRC_DIR") or default_source_directory(
        target_platform([])
    )

    for command in REQUIRED_COMMANDS:
        if shutil.which(command) is None:
            raise ValueError(f"Required command not found: {command}")

    source_directory = validate_firefox_checkout(script_directory, source_value)
    validate_l10n_workspace(script_directory, source_directory)
    archive = resolve_archive(archive_value, script_directory, source_directory)
    platform, tag = configured_target(source_directory)
    if platform != 'linux':
        raise ValueError('Debian packaging requires a Linux profile.')
    base = validate_base_package(archive, 'linux', tag, build_inputs(source_directory))
    validate_archive_layout(archive)
    version = base['identity']['version']
    detected_architecture = {'x86_64': 'amd64', 'aarch64': 'arm64'}[
        base['identity']['architecture']
    ]
    mach_architecture, debian_architecture = architecture_options(
        detected_architecture
    )

    build_number = os.environ.get("DEB_BUILD_NUMBER") or "1"
    if re.fullmatch(r"[1-9][0-9]*", build_number) is None:
        raise UsageError("DEB_BUILD_NUMBER must be a positive integer.")

    if not output_value:
        output = script_directory / (
            f"{PACKAGE_NAME}_{version}~build{build_number}_{debian_architecture}.deb"
        )
    else:
        output = native_path(output_value)
        if not output.is_absolute():
            output = Path.cwd() / output
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"Building {output} with Firefox repackage tooling...")
    run(
        mach_command(
            [
                "repackage",
                "deb",
                "--input",
                str(archive),
                "--output",
                str(output),
                "--arch",
                mach_architecture,
                "--version",
                version,
                "--build-number",
                build_number,
                "--templates",
                str(template_directory),
                "--product",
                "mercury",
                "--release-type",
                "release",
                "--package-name",
                PACKAGE_NAME,
                "--install-path",
                INSTALL_PATH,
            ]
        ),
        cwd=source_directory,
        env=command_environment(source_directory),
    )

    quoted_output = shlex.quote(str(output))
    print(f"\nPackage created: {output}")
    print(f"Inspect it with: dpkg-deb --info {quoted_output}")
    print(f"Install it with: sudo dpkg -i {quoted_output}")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        archive, output = parse_arguments(argv)
    except HelpRequested:
        print(HELP, end="")
        return 0
    except UsageError as error:
        print(error, file=sys.stderr)
        if error.show_help:
            print(HELP, end="", file=sys.stderr)
        return 2

    try:
        build_package(archive, output)
    except UsageError as error:
        print(error, file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
