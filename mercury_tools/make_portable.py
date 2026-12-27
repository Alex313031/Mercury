#!/usr/bin/env python3

"""Create a Mercury portable package from a native Firefox package."""

# Copyright (c) 2026 Alex313031 and gz83.

import copy
import os
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

from . import REPOSITORY_ROOT
from .common import native_path
from .firefox_build import (
    build_inputs, configured_checkout, configured_target, packaging_inputs,
    sha256_file, write_json,
)
from .package_identity import inspect_package, receipt_path, validate_base_package


HELP = """Create a Mercury portable package from Firefox's native package output.

Usage: ./mercury portable [options] ARCHIVE

Supported inputs:
  .tar.xz, .tar.bz2, .tar.gz  Linux package produced by `mach package`
  .zip                        Windows package produced by `mach package`

The input must contain one top-level `mercury/` directory. The portable
launcher and its USER_DATA profile directory live beside that directory.
Linux output is a ZIP with a single directory named after the output file,
matching Mercury's historical release layout.
The source checkout selected by MOZ_SRC_DIR must match the package's profile
and build inputs. An en-US input requires its mercury package .mercury.json sidecar.
A localized input must remain in its published locale directory with the
parent mercury-inputs.json and .mercury-repackage.json records. Historical or
unrecorded packages are rejected. The output receives a .mercury.json sidecar.

Options:
  -o, --output FILE  Write the portable package to FILE
  -h, --help         Show this help
"""

LINUX_SUFFIXES = (".tar.xz", ".tar.bz2", ".tar.gz")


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
                raise UsageError("Only one package archive may be specified.")
            archive = argument
            index += 1
    if not archive:
        raise UsageError("A package archive is required.", show_help=True)
    return archive, output


def resolve_archive(value: str) -> Path:
    archive = native_path(value)
    if not archive.is_file():
        raise ValueError(f"Archive not found: {value}")
    if not archive.is_absolute():
        archive = Path.cwd() / archive
    return archive.parent.resolve() / archive.name


def archive_options(archive: Path) -> Tuple[str, str, str]:
    name = archive.name
    for suffix in LINUX_SUFFIXES:
        if name.endswith(suffix):
            return "linux", name[: -len(suffix)], ".portable.zip"
    if name.endswith(".zip"):
        return "windows", name[:-4], ".portable.zip"
    raise ValueError(f"Unsupported archive format: {archive}")


def resolve_output(
    value: Optional[str], script_directory: Path, stem: str, suffix: str
) -> Path:
    if not value:
        return script_directory / f"{stem}{suffix}"
    output = native_path(value)
    if not output.is_absolute():
        output = Path.cwd() / output
    return output


def normalized_member(name: str) -> str:
    return name[2:] if name.startswith("./") else name


def validate_member(name: str) -> str:
    name = normalized_member(name)
    if (
        not name
        or name.startswith("/")
        or name.startswith("../")
        or "/../" in name
        or name.endswith("/..")
        or "\\" in name
    ):
        raise ValueError(f"Unsafe archive member: {name}")
    if name != "mercury" and not name.startswith("mercury/"):
        raise ValueError(f"Unexpected top-level archive member: {name}")
    return name


def validate_link(member: tarfile.TarInfo, normalized_name: str) -> None:
    if member.islnk():
        validate_member(member.linkname)
        return
    if not member.issym():
        return
    target = member.linkname
    if not target or target.startswith("/") or "\\" in target:
        raise ValueError(f"Unsafe symbolic link: {member.name} -> {target}")
    resolved = posixpath.normpath(
        posixpath.join(posixpath.dirname(normalized_name), target)
    )
    if resolved != "mercury" and not resolved.startswith("mercury/"):
        raise ValueError(f"Unsafe symbolic link: {member.name} -> {target}")


def zip_timestamp(timestamp: float) -> Tuple[int, int, int, int, int, int]:
    value = time.localtime(timestamp)[:6]
    if value[0] < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if value[0] > 2107:
        return (2107, 12, 31, 23, 59, 58)
    return value


def linux_zip_info(
    name: str, mode: int, timestamp: float, *, directory: bool = False
) -> zipfile.ZipInfo:
    if directory and not name.endswith("/"):
        name += "/"
    member = zipfile.ZipInfo(name, zip_timestamp(timestamp))
    member.create_system = 3
    file_type = 0o040000 if directory else mode & 0o170000
    if not file_type:
        file_type = 0o100000
    member.external_attr = ((file_type | (mode & 0o7777)) << 16) | (
        0x10 if directory else 0
    )
    member.compress_type = (
        zipfile.ZIP_STORED if directory else zipfile.ZIP_DEFLATED
    )
    return member


def copy_tar_file_to_zip(
    source: tarfile.TarFile,
    destination: zipfile.ZipFile,
    member: tarfile.TarInfo,
    target_name: str,
) -> None:
    if member.issym():
        info = linux_zip_info(target_name, 0o120000 | member.mode, member.mtime)
        destination.writestr(info, member.linkname.encode("utf-8"))
        return

    stream = source.extractfile(member)
    if stream is None:
        raise ValueError(f"Unable to read archive member: {member.name}")
    info = linux_zip_info(target_name, 0o100000 | member.mode, member.mtime)
    info.file_size = member.size
    with stream, destination.open(info, mode="w", force_zip64=True) as output:
        shutil.copyfileobj(stream, output, length=1024 * 1024)


def create_linux_portable(archive: Path, output: Path, launcher: Path) -> None:
    if not launcher.is_file() or not os.access(str(launcher), os.X_OK):
        raise ValueError(
            f"Linux portable launcher is missing or not executable: {launcher}"
        )
    try:
        with tarfile.open(archive, mode="r:*") as source:
            archive_root = output.name[:-4]
            if archive_root in {"", ".", ".."}:
                raise ValueError(f"Invalid Linux portable output name: {output.name}")
            output.parent.mkdir(parents=True, exist_ok=True)
            now = time.time()
            with tempfile.TemporaryDirectory(
                prefix=f".{output.name}.", dir=output.parent
            ) as temporary_directory:
                staged_output = Path(temporary_directory) / output.name
                with zipfile.ZipFile(
                    staged_output,
                    mode="w",
                    compression=zipfile.ZIP_DEFLATED,
                    allowZip64=True,
                ) as destination:
                    destination.writestr(
                        linux_zip_info(
                            archive_root, 0o40755, now, directory=True
                        ),
                        b"",
                    )
                    launcher_stat = launcher.stat()
                    launcher_info = linux_zip_info(
                        f"{archive_root}/MERCURY_PORTABLE",
                        0o100000 | (launcher_stat.st_mode & 0o777),
                        launcher_stat.st_mtime,
                    )
                    with launcher.open("rb") as stream, destination.open(
                        launcher_info, mode="w", force_zip64=True
                    ) as launcher_output:
                        shutil.copyfileobj(stream, launcher_output)

                    member_count = 0
                    root_present = False
                    executable_valid = False
                    for member in source:
                        member_count += 1
                        name = validate_member(member.name)
                        validate_link(member, name)
                        if not (
                            member.isfile()
                            or member.isdir()
                            or member.issym()
                            or member.islnk()
                        ):
                            raise ValueError(
                                f"Unsupported Linux archive member: {member.name}"
                            )
                        if name in {"mercury", "mercury/"} and member.isdir():
                            root_present = True
                        if name == "mercury/mercury":
                            executable_valid = (
                                member.isfile() and member.mode & 0o111 != 0
                            )

                        target_name = f"{archive_root}/{name}"
                        if member.isdir():
                            destination.writestr(
                                linux_zip_info(
                                    target_name,
                                    0o040000 | member.mode,
                                    member.mtime,
                                    directory=True,
                                ),
                                b"",
                            )
                        else:
                            copy_tar_file_to_zip(
                                source, destination, member, target_name
                            )

                    if member_count == 0:
                        raise ValueError(f"Archive is empty: {archive}")
                    if not root_present:
                        destination.writestr(
                            linux_zip_info(
                                f"{archive_root}/mercury",
                                0o40755,
                                now,
                                directory=True,
                            ),
                            b"",
                        )
                    if not executable_valid:
                        raise ValueError(
                            "Linux Mercury executable is missing from the package."
                        )
                os.replace(staged_output, output)
    except (EOFError, OSError, tarfile.TarError, zipfile.BadZipFile) as error:
        raise ValueError(
            f"Invalid Linux package archive: {archive}: {error}"
        ) from error


def zip_member_is_symlink(member: zipfile.ZipInfo) -> bool:
    unix_mode = (member.external_attr >> 16) & 0o170000
    return member.create_system == 3 and unix_mode == 0o120000


def directory_zip_info(name: str) -> zipfile.ZipInfo:
    timestamp = time.localtime()[:6]
    member = zipfile.ZipInfo(name, timestamp)
    member.create_system = 3
    member.external_attr = (0o40755 << 16) | 0x10
    member.compress_type = zipfile.ZIP_STORED
    return member


def add_zip_launcher(destination: zipfile.ZipFile, launcher: Path) -> None:
    content = launcher.read_bytes()
    member = zipfile.ZipInfo("MERCURY.BAT", time.localtime()[:6])
    member.create_system = 3
    member.external_attr = launcher.stat().st_mode << 16
    member.compress_type = zipfile.ZIP_DEFLATED
    destination.writestr(member, content)


def create_windows_portable(archive: Path, output: Path, launcher: Path) -> None:
    if not launcher.is_file():
        raise ValueError(f"Windows portable launcher is missing: {launcher}")
    try:
        with zipfile.ZipFile(archive) as source:
            members = source.infolist()
            if not members:
                raise ValueError(f"Archive is empty: {archive}")
            normalized = [validate_member(member.filename) for member in members]
            executable = [
                member
                for member, name in zip(members, normalized)
                if name == "mercury/mercury.exe" and not member.is_dir()
            ]
            if not executable or zip_member_is_symlink(executable[-1]):
                raise ValueError(
                    "Windows Mercury executable is missing from the package."
                )
            for member, name in zip(members, normalized):
                if zip_member_is_symlink(member):
                    raise ValueError(f"Unsafe archive member: {name}")

            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=f".{output.name}.", dir=output.parent
            ) as temporary_directory:
                staged_output = Path(temporary_directory) / output.name
                with zipfile.ZipFile(
                    staged_output, mode="w", compression=zipfile.ZIP_DEFLATED
                ) as destination:
                    add_zip_launcher(destination, launcher)
                    if (
                        "mercury" not in normalized
                        and "mercury/" not in normalized
                    ):
                        destination.writestr(directory_zip_info("mercury/"), b"")
                    for member, name in zip(members, normalized):
                        copied = copy.copy(member)
                        copied.filename = name
                        if member.is_dir():
                            copied.compress_type = zipfile.ZIP_STORED
                            destination.writestr(copied, b"")
                            continue
                        copied.compress_type = member.compress_type
                        with source.open(member) as source_stream, destination.open(
                            copied, mode="w", force_zip64=True
                        ) as destination_stream:
                            shutil.copyfileobj(
                                source_stream,
                                destination_stream,
                                length=1024 * 1024,
                            )
                os.replace(staged_output, output)
    except (
        OSError,
        RuntimeError,
        zipfile.BadZipFile,
    ) as error:
        raise ValueError(
            f"Invalid Windows package archive: {archive}: {error}"
        ) from error


def create_portable(archive_value: str, output_value: Optional[str]) -> None:
    script_directory = REPOSITORY_ROOT
    archive = resolve_archive(archive_value)
    platform, stem, suffix = archive_options(archive)
    output = resolve_output(output_value, script_directory, stem, suffix)
    if output.suffix.lower() != ".zip":
        raise ValueError("Portable output must use the .zip extension.")
    if output == archive:
        raise ValueError("Output must not overwrite the input archive.")
    record = receipt_path(output)
    for path in (output, record):
        if path.exists() or path.is_symlink():
            raise ValueError(f"Output already exists: {path}")
    source_directory = configured_checkout()
    selected_platform, tag = configured_target(source_directory)
    if selected_platform != platform:
        raise ValueError('Portable input format differs from the selected build platform.')
    inputs = build_inputs(source_directory)

    def validated_source():
        receipt = receipt_path(archive)
        if receipt.exists() or receipt.is_symlink():
            return validate_base_package(archive, platform, tag, inputs)
        from .l10n.artifact_manager import validate_published_package

        return validate_published_package(archive, platform, tag, inputs)

    source = validated_source()
    packaging = packaging_inputs()
    if platform == 'linux':
        converter = create_linux_portable
        launcher = script_directory / 'packaging/portable/linux/MERCURY_PORTABLE.sh'
    else:
        converter = create_windows_portable
        launcher = script_directory / 'packaging/portable/windows/MERCURY.BAT'
    launcher_digest = sha256_file(launcher)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f'.{output.name}.', dir=output.parent) as directory:
        staged = Path(directory) / output.name
        converter(archive, staged, launcher)
        identity = inspect_package(staged, platform, locale=source['identity']['locale'],
                                   architecture=source['identity']['architecture'])
        if identity != source['identity']:
            raise ValueError('Portable conversion changed the browser identity or native binaries.')
        if (validated_source() != source or build_inputs(source_directory) != inputs
                or packaging_inputs() != packaging or sha256_file(launcher) != launcher_digest):
            raise ValueError('Portable source or packaging inputs changed during conversion.')
        write_json(receipt_path(staged), {
            'schemaVersion': 1, 'kind': 'portable-package', 'identity': identity,
            'sha256': sha256_file(staged), 'sourcePackage': source,
            'packagingInputs': packaging, 'launcherSha256': launcher_digest,
        })
        for path in (output, record):
            if path.exists() or path.is_symlink():
                raise ValueError(f'Output appeared during conversion: {path}')
        receipt_path(staged).replace(record)
        try:
            staged.replace(output)
        except BaseException:
            record.unlink(missing_ok=True)
            raise
    print(f"Verified portable package and provenance: {output}")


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
        create_portable(archive, output)
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
