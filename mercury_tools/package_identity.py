#!/usr/bin/env python3

"""Read Mercury package identity without executing packaged programs."""

# Copyright (c) 2026 Alex313031 and gz83.

import configparser
import contextlib
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import zipfile

from . import REPOSITORY_ROOT
from .firefox_build import (
    BUILD_RECORD_SCHEMA, PROFILE_ARTIFACT_TAGS, packaging_inputs, sha256_file, write_json,
)
from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION


RELEASE_NOTICES = {
    'mercury-privacy.md': 'docs/PRIVACY.md',
    'mercury-source.txt': 'docs/SOURCE_CODE.md',
    'mercury-license.txt': 'LICENSE.md',
}


@contextlib.contextmanager
def package_files(path, *, env=None):
    """Yield member names and a binary stream opener; never unpack tar/zip."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            names = [item.filename for item in archive.infolist() if not item.is_dir()]
            yield checked_names(names), archive.open
    elif path.name.endswith(('.tar', '.tar.xz', '.tar.gz', '.tar.bz2')):
        with tarfile.open(path, 'r:*') as archive:
            names = [item.name for item in archive.getmembers() if item.isfile()]
            yield checked_names(names), archive.extractfile
    elif path.suffix.lower() in {'.exe', '.dmg'}:
        with path.open('rb') as stream:
            if path.suffix.lower() == '.dmg':
                if path.stat().st_size < 512:
                    raise ValueError('DMG is smaller than its UDIF trailer.')
                stream.seek(-512, 2)
                if stream.read(4) != b'koly':
                    raise ValueError('DMG has no UDIF trailer.')
            else:
                header = stream.read(64)
                if len(header) != 64 or header[:2] != b'MZ':
                    raise ValueError('Installer has no DOS header.')
                offset = int.from_bytes(header[60:64], 'little')
                if offset < 64 or offset > path.stat().st_size - 4:
                    raise ValueError('Installer PE offset is invalid.')
                stream.seek(offset)
                if stream.read(4) != b'PE\0\0':
                    raise ValueError('Installer has no PE header.')
        search_path = env.get('PATH') if env is not None else None
        tool = shutil.which('7zz', path=search_path) or shutil.which('7z', path=search_path)
        if not tool:
            raise ValueError('Inspecting EXE/DMG payloads requires 7zz or 7z on PATH.')
        # Only identity files, release notices and the native binaries are materialized.
        # No installer is run, and the macOS /Applications link is not extracted.
        with tempfile.TemporaryDirectory(prefix='mercury-package-inspect-') as directory:
            root = Path(directory)
            result = subprocess.run(
                [tool, 'x', '-y', '-r', f'-o{root}', str(path.resolve()),
                 '*application.ini', '*platform.ini', '*default.locale', '*omni.ja',
                 *(f'*{name}' for name in RELEASE_NOTICES),
                 '*mercury', '*mercury.exe', '*XUL', '*xul.dll', '*libxul.so'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
            )
            if result.returncode:
                raise ValueError(f'Cannot inspect {path.name} payload with {tool}: {result.stdout[-2000:]}')
            names = []
            for member in root.rglob('*'):
                if member.is_symlink():
                    raise ValueError(f'Linked identity member in {path.name}: {member.name}')
                if member.is_file():
                    names.append(member.relative_to(root).as_posix())
            yield checked_names(names), lambda name: (root / name).open('rb')
    else:
        raise ValueError(f'Unsupported Mercury package format: {path.name}')


def checked_names(names):
    if len(names) != len(set(names)):
        raise ValueError('Package contains duplicate file paths.')
    for name in names:
        parts = PurePosixPath(name).parts
        if not parts or name.startswith('/') or '\\' in name or '..' in parts or ':' in parts[0]:
            raise ValueError(f'Unsafe package path: {name}')
    return names


def read_small(opener, name):
    with opener(name) as stream:
        value = stream.read(1024 * 1024 + 1)
    if len(value) > 1024 * 1024:
        raise ValueError(f'Oversized package metadata: {name}')
    return value


def validate_release_notices(opener, directory):
    for name, source in RELEASE_NOTICES.items():
        actual = read_small(opener, str(PurePosixPath(directory) / name))
        if actual != (REPOSITORY_ROOT / source).read_bytes():
            raise ValueError(f'Missing or stale Mercury release notice: {name}')


def read_omnijar_locale(packed):
    """Read standard ZIPs and Gecko's front-directory optimized JARs.

    Firefox 162 mozpack.mozjar.JarWriter writes an optimized JAR as:
    preload length, central directory, EOCD, local records, identical EOCD.
    zipfile assumes the directory immediately precedes the final EOCD. In a
    private copy, move that directory to the end, retaining local offsets;
    zipfile can then enforce its normal header, overlap and CRC checks.
    """
    with tempfile.TemporaryFile() as staging:
        shutil.copyfileobj(packed, staging)
        size = staging.tell()
        staging.seek(0)
        header = staging.read(8)
        optimized = header[4:8] == b'PK\x01\x02'
        if optimized:
            end_record = struct.Struct('<4s4H2IH')
            if size < 4 + 2 * end_record.size:
                raise ValueError('Truncated optimized omnijar.')
            data_end = size - end_record.size
            staging.seek(data_end)
            original_end = staging.read(end_record.size)
            end = list(end_record.unpack(original_end))
            directory_size = end[5]
            data_start = 4 + directory_size + end_record.size
            preload = int.from_bytes(header[:4], 'little')
            if (end[0] != b'PK\x05\x06' or end[1:3] != [0, 0]
                    or not 0 < end[3] == end[4] < 0xffff
                    or end[6] != 4 or end[7] != 0 or directory_size <= 0
                    or not data_start < preload <= data_end):
                raise ValueError('Invalid optimized omnijar directory or preload bounds.')
            staging.seek(4 + directory_size)
            if staging.read(end_record.size) != original_end:
                raise ValueError('Optimized omnijar end records disagree.')
            # Replace the trailing EOCD with a copy of the central directory.
            # Copy in chunks so large omnijars do not need to fit in memory.
            copied = 0
            while copied < directory_size:
                staging.seek(4 + copied)
                block = staging.read(min(1024 * 1024, directory_size - copied))
                if not block:
                    raise ValueError('Truncated optimized omnijar directory.')
                staging.seek(data_end + copied)
                staging.write(block)
                copied += len(block)
            end[6] = data_end
            staging.write(end_record.pack(*end))
        staging.seek(0)
        with zipfile.ZipFile(staging) as omni:
            names = checked_names(omni.namelist())
            if optimized:
                if len(names) != end[4]:
                    raise ValueError('Optimized omnijar entry count disagrees with its directory.')
                for entry in omni.infolist():
                    if (entry.header_offset < data_start
                            or entry.header_offset + 30 + entry.compress_size > data_end):
                        raise ValueError('Optimized omnijar entry is outside its data region.')
            if names.count('default.locale') != 1:
                raise ValueError('GRE omnijar must contain exactly one default.locale.')
            return read_small(omni.open, 'default.locale')


def read_ini(opener, name, section):
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(read_small(opener, name).decode('utf-8'))
        return dict(parser[section])
    except (UnicodeError, KeyError, configparser.Error) as error:
        raise ValueError(f'Invalid {name}: {error}') from error


def binary_architecture(header, platform):
    machine = None
    if platform == 'linux' and len(header) >= 20 and header[:4] == b'\x7fELF':
        if header[4] != 2 or header[5] not in (1, 2):
            raise ValueError('Expected a 64-bit ELF binary.')
        machine = int.from_bytes(header[18:20], 'little' if header[5] == 1 else 'big')
        architecture = {62: 'x86_64', 183: 'aarch64'}.get(machine)
    elif platform == 'windows' and len(header) >= 64 and header[:2] == b'MZ':
        offset = int.from_bytes(header[60:64], 'little')
        if offset < 64 or header[offset:offset + 4] != b'PE\0\0':
            raise ValueError('Invalid PE header in browser binary.')
        machine = int.from_bytes(header[offset + 4:offset + 6], 'little')
        architecture = {0x8664: 'x86_64', 0xaa64: 'aarch64'}.get(machine)
    elif platform == 'macos' and len(header) >= 8 and header[:4] in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf'):
        machine = int.from_bytes(header[4:8], 'little' if header[0] == 0xcf else 'big')
        architecture = {0x1000007: 'x86_64', 0x100000c: 'aarch64'}.get(machine)
    else:
        raise ValueError(f'Browser binary is not a supported {platform} executable.')
    if architecture is None:
        raise ValueError(f'Unsupported browser architecture: {machine}')
    return architecture


def inspect_package(path: Path, platform: str, version=FIREFOX_VERSION,
                    locale=None, architecture=None, *, env=None) -> dict:
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'Missing, empty or linked Mercury package: {path}')
    try:
        with package_files(path, env=env) as (names, opener):
            applications = [name for name in names if PurePosixPath(name).name == 'application.ini']
            if len(applications) != 1:
                raise ValueError('Package must contain exactly one application.ini.')
            application = applications[0]
            resources = PurePosixPath(application).parent
            validate_release_notices(opener, resources / 'distribution')
            app = read_ini(opener, application, 'App')
            if app.get('name') != 'Mercury' or app.get('vendor') != 'Alex313031':
                raise ValueError('Package does not identify Mercury and its vendor.')
            if app.get('version') != version:
                raise ValueError(f"Package version {app.get('version')!r} does not match {version}.")
            if app.get('sourcestamp') != FIREFOX_COMMIT:
                raise ValueError('Package SourceStamp does not match the pinned Firefox commit.')
            build_id = app.get('buildid', '')
            if re.fullmatch(r'\d{14}', build_id) is None:
                raise ValueError('Package has no valid BuildID.')
            build = read_ini(opener, str(resources / 'platform.ini'), 'Build')
            if build.get('buildid') != build_id or build.get('sourcestamp') != FIREFOX_COMMIT:
                raise ValueError('application.ini and platform.ini identify different builds.')
            locale_path = str(resources / 'default.locale')
            if locale_path in names:
                locale_bytes = read_small(opener, locale_path)
            else:
                # Firefox's OmniJarFormatter puts default.locale in the GRE omnijar.
                with opener(str(resources / 'omni.ja')) as packed:
                    locale_bytes = read_omnijar_locale(packed)
            actual_locale = locale_bytes.decode('utf-8').strip()
            if not re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', actual_locale):
                raise ValueError('Package default.locale is invalid.')
            if locale is not None and actual_locale != locale:
                raise ValueError(f'Package locale {actual_locale!r} does not match {locale!r}.')
            if platform == 'macos':
                if resources.name != 'Resources' or resources.parent.name != 'Contents':
                    raise ValueError('macOS package has no application bundle layout.')
                binaries = resources.parent / 'MacOS'
                executable, library = 'mercury', 'XUL'
            else:
                binaries = resources
                executable, library = ('mercury.exe', 'xul.dll') if platform == 'windows' else ('mercury', 'libxul.so')
            native_files = {}
            detected = None
            for name in (executable, library):
                with opener(str(binaries / name)) as stream:
                    header = stream.read(1024 * 1024)
                    current_arch = binary_architecture(header, platform)
                    digest = hashlib.sha256(header)
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(block)
                if detected is not None and current_arch != detected:
                    raise ValueError('Browser and XUL architectures differ.')
                detected = current_arch
                native_files[name] = digest.hexdigest()
            if architecture is not None and detected != architecture:
                raise ValueError(f'Package architecture {detected} does not match {architecture}.')
            return {'product': 'Mercury', 'version': version, 'firefoxCommit': FIREFOX_COMMIT,
                    'buildID': build_id, 'locale': actual_locale, 'platform': platform,
                    'architecture': detected, 'nativeFiles': native_files}
    except (OSError, KeyError, UnicodeError, tarfile.TarError, zipfile.BadZipFile) as error:
        raise ValueError(f'Cannot inspect Mercury package {path}: {error}') from error


def target_architecture(tag):
    if 'x86_64' in tag:
        return 'x86_64'
    if 'arm64' in tag or 'aarch64' in tag:
        return 'aarch64'
    raise ValueError(f'Unknown artifact architecture: {tag}')


def receipt_path(path):
    return path.with_name(path.name + '.mercury.json')


def write_package_receipt(path, identity, build, packaging=None):
    write_json(receipt_path(path), {'schemaVersion': 1, 'kind': 'base-package',
                                   'sha256': sha256_file(path), 'identity': identity, 'build': build,
                                   'packagingInputs': packaging if packaging is not None else packaging_inputs()})


def validate_recorded_build(build, platform, tag, inputs):
    if PROFILE_ARTIFACT_TAGS.get(inputs.get('profile')) != (platform, tag):
        raise ValueError('Package target/CPU label does not match the selected build profile.')
    if (not isinstance(build, dict)
            or build.get('schemaVersion') != BUILD_RECORD_SCHEMA
            or build.get('inputs') != inputs):
        raise ValueError('Package was produced from different or unknown Mercury build inputs.')


def validate_base_package(path, platform, tag, inputs):
    receipt = receipt_path(path)
    if not receipt.is_file() or receipt.is_symlink():
        raise ValueError(f'Missing package provenance: {receipt}; regenerate with mercury build and mercury package.')
    data = json.loads(receipt.read_text())
    if (not isinstance(data, dict) or data.get('schemaVersion') != 1
            or data.get('kind') != 'base-package'):
        raise ValueError('Base package was produced from different or unknown Mercury build inputs.')
    validate_recorded_build(data.get('build'), platform, tag, inputs)
    if data.get('sha256') != sha256_file(path):
        raise ValueError('Base package checksum does not match its provenance record.')
    identity = inspect_package(path, platform, locale='en-US', architecture=target_architecture(tag))
    if identity != data.get('identity') or identity['buildID'] != data['build'].get('buildID'):
        raise ValueError('Base package metadata does not match its build record.')
    return data
