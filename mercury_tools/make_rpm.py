#!/usr/bin/env python3

"""Repackage a recorded Linux release as an unsigned RPM without recompiling."""

# Copyright (c) 2026 Alex313031 and gz83.

import argparse
import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from string import Template

from . import REPOSITORY_ROOT
from .common import mach_command, native_path
from .firefox_build import (
    LINUX_RELEASE_PROFILES, build_inputs, command_environment, configured_checkout,
    configured_target, digest_json, packaging_inputs, sha256_file, write_json,
)
from .make_deb import validate_l10n_workspace
from .make_portable import LINUX_SUFFIXES, validate_link, validate_member
from .package_identity import read_ini, receipt_path, validate_base_package


PACKAGE_NAME = "mercury-browser"
APP_PATH = Path("usr/lib/mercury")
LICENSE_PATH = Path("usr/share/licenses/mercury-browser/MPL-2.0.txt")
DOC_PATH = Path("usr/share/doc/mercury-browser")
DESKTOP_SCRIPT = """
import json, sys
from pathlib import Path
from fluent.runtime.fallback import FluentLocalization, FluentResourceLoader
from mozbuild.repackaging.desktop_file import generate_browser_desktop_entry_file_text
values = json.loads(Path(sys.argv[1]).read_text())
text = generate_browser_desktop_entry_file_text(
    lambda *args, **kwargs: None, values, "mercury", "release",
    FluentLocalization, FluentResourceLoader,
)
Path(sys.argv[2]).write_text(text + "\\n", encoding="utf-8")
"""


def output(command, *, env=None, input=None):
    return subprocess.check_output(command, text=True, env=env, input=input).strip()


def localization_inputs(source):
    workspace = Path(os.environ["L10NBASEDIR"])
    changesets = json.loads((source / "browser/locales/l10n-changesets.json").read_text())
    paths = {
        "marker": workspace / ".mercury-l10n.json",
        "brand": source / "browser/branding/mercury/locales/en-US/brand.ftl",
        "en-US": source / "browser/locales/en-US/browser/linuxDesktopEntry.ftl",
    }
    for locale, entry in changesets.items():
        if any(platform.startswith("linux") for platform in entry["platforms"]):
            paths[locale] = workspace / locale / "browser/browser/linuxDesktopEntry.ftl"
    return {name: sha256_file(path) if path.is_file() else None
            for name, path in sorted(paths.items())}


def extract_browser(archive, directory):
    seen = set()
    with tarfile.open(archive, "r|*") as packed:
        for member in packed:
            name = str(PurePosixPath(validate_member(member.name)))
            if name in seen or re.search(r'[\x00-\x1f\x7f%"\\]', name):
                raise ValueError(f"Duplicate or unsupported archive path: {member.name}")
            seen.add(name)
            if not (member.isdir() or member.isfile() or member.issym() or member.islnk()):
                raise ValueError(f"Unsupported archive member: {member.name}")
            validate_link(member, name)
            packed.extract(member, directory, filter="data")
    app = directory / "mercury"
    if app.is_symlink() or not app.is_dir():
        raise ValueError("The input archive must have a mercury/ application root.")
    return app


def stage_payload(archive, source, base, work, env):
    payload = work / "SOURCES/payload"
    app = extract_browser(archive, work / "unpacked")
    destination = payload / APP_PATH
    destination.parent.mkdir(parents=True)
    app.rename(destination)

    def copy(origin, relative, mode=0o644):
        target = payload / relative
        if target.is_symlink():
            raise ValueError(f"Refusing to replace a linked packaging file: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, target)
        target.chmod(mode)

    copy(REPOSITORY_ROOT / "packaging/debian/mercury-launcher",
         Path("usr/bin/mercury-browser"), 0o755)
    copy(REPOSITORY_ROOT / "packaging/rpm/distribution.ini",
         APP_PATH / "distribution/distribution.ini")
    marker = destination / "is-packaged-app"
    if marker.is_symlink():
        raise ValueError("The packaged-app marker must not be a symbolic link.")
    marker.write_text("This is a packaged app.\n")
    marker.chmod(0o644)
    for size in (16, 32, 48, 64, 128):
        copy(destination / f"browser/chrome/icons/default/default{size}.png",
             Path(f"usr/share/icons/hicolor/{size}x{size}/apps/mercury-browser.png"))
    copy(destination / "distribution/mercury-license.txt", LICENSE_PATH)
    for name in ("mercury-privacy.md", "mercury-source.txt"):
        copy(destination / "distribution" / name, DOC_PATH / name)

    values = work / "desktop-values.json"
    app_info = read_ini(lambda name: (destination / name).open("rb"), "application.ini", "App")
    write_json(values, {"PKG_NAME": PACKAGE_NAME, "Icon": PACKAGE_NAME,
                        "REMOTING_NAME": app_info.get("remotingname", "mercury")})
    desktop = payload / "usr/share/applications/mercury-browser.desktop"
    desktop.parent.mkdir(parents=True)
    subprocess.run(mach_command([
        "python", "--virtualenv", "repackage-desktop-file", "-c", DESKTOP_SCRIPT,
        str(values), str(desktop),
    ]), cwd=source, env=env, check=True)
    desktop.chmod(0o644)
    subprocess.run(["desktop-file-validate", str(desktop)], check=True)

    date = datetime.datetime.strptime(base["identity"]["buildID"], "%Y%m%d%H%M%S")
    manual = Template((REPOSITORY_ROOT / "packaging/debian/manpage.1.in").read_text())
    manpage = payload / "usr/share/man/man1/mercury-browser.1"
    manpage.parent.mkdir(parents=True)
    manpage.write_text(manual.substitute(MANPAGE_DATE=date.strftime("%B %d, %Y")))
    manpage.chmod(0o644)
    return payload


def inventory(payload):
    result = {}
    for path in sorted(payload.rglob("*")):
        relative = path.relative_to(payload)
        if path.is_dir() and not path.is_symlink() and not any(
            relative.is_relative_to(root) for root in (APP_PATH, DOC_PATH, LICENSE_PATH.parent)
        ):
            continue
        mode = path.lstat().st_mode
        if mode & 0o7000:
            raise ValueError(f"Unexpected special permission bits: {relative}")
        result["/" + relative.as_posix()] = {
            "mode": mode,
            "sha256": sha256_file(path) if stat.S_ISREG(mode) else "",
            "link": os.readlink(path) if stat.S_ISLNK(mode) else "",
        }
    return result


def private_requirements(payload, rpmdeps, env):
    native = []
    for path in sorted((payload / APP_PATH).rglob("*")):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                if stream.read(4) == b"\x7fELF":
                    native.append(str(path))
    capabilities = output([str(rpmdeps), "--provides"], env=env,
                          input="\n".join(native) + "\n").splitlines()
    libraries = sorted({line.split(" ", 1)[0] for line in capabilities
                        if ".so" in line.split(" ", 1)[0]})
    if not libraries:
        raise ValueError("RPM dependency scanning found no bundled shared libraries.")
    if any(not re.fullmatch(r"[A-Za-z0-9_.+()\-]+", name) for name in libraries):
        raise ValueError("Unsupported private-library capability from rpmdeps.")
    return "^(" + "|".join(re.escape(name) for name in libraries) + ")$"


def write_spec(work, base, release, variant, private, files):
    values = {"VERSION": base["identity"]["version"], "RELEASE": release,
              "ARCH": base["identity"]["architecture"], "VARIANT": variant,
              # RPM macro expansion consumes one level of backslash escaping.
              "PRIVATE_REQUIRES": private.replace("\\", "\\\\")}
    template = REPOSITORY_ROOT / "packaging/rpm/mercury.spec.in"
    spec = work / "SPECS/mercury.spec"
    spec.write_text(Template(template.read_text()).substitute(values))
    lines = []
    for name, entry in files.items():
        prefix = "%dir " if stat.S_ISDIR(entry["mode"]) else ""
        if name == "/" + LICENSE_PATH.as_posix():
            prefix = "%license "
        elif PurePosixPath(name).is_relative_to("/" + DOC_PATH.as_posix()) and not prefix:
            prefix = "%doc "
        lines.append(f'{prefix}"{name}"')
    (work / "SOURCES/files.list").write_text("\n".join(lines) + "\n")
    return spec


def verify_rpm(path, base, release, expected, private, work, env):
    rpm = ["rpm", "--dbpath", str(work / "rpmdb")]
    subprocess.run([*rpm, "--checksig", "--nosignature", str(path)], env=env, check=True)
    actual = output([*rpm, "-qp", "--queryformat",
                     "%{NAME}\t%{VERSION}\t%{RELEASE}\t%{ARCH}\t%{FILEDIGESTALGO}",
                     str(path)], env=env).split("\t")
    if actual != [PACKAGE_NAME, base["identity"]["version"], release,
                  base["identity"]["architecture"], "8"]:
        raise ValueError(f"RPM metadata differs from the recorded browser: {actual}")
    query = ("[%{FILENAMES}\t%{FILEMODES:octal}\t%{FILEDIGESTS}\t%{FILEUSERNAME}"
             "\t%{FILEGROUPNAME}\t%{FILELINKTOS}\n]")
    listing = subprocess.check_output([*rpm, "-qp", "--queryformat", query, str(path)],
                                      env=env, text=True)
    actual_files = {}
    for line in listing.splitlines():
        name, mode, digest, user, group, link = line.split("\t")
        if name in actual_files or user != "root" or group != "root":
            raise ValueError(f"Invalid RPM ownership or duplicate file: {name}")
        actual_files[name] = {"mode": int(mode, 8), "sha256": digest, "link": link}
    if actual_files != expected:
        changed = sorted(name for name in actual_files.keys() | expected.keys()
                         if actual_files.get(name) != expected.get(name))
        raise ValueError(f"RPM altered the staged payload: {', '.join(changed[:10])}")
    dependencies = {key: output([*rpm, "-qp", "--" + key, str(path)], env=env).splitlines()
                    for key in ("requires", "provides")}
    for key, entries in dependencies.items():
        leaked = [entry for entry in entries if re.fullmatch(private, entry.split(" ", 1)[0])]
        if leaked:
            raise ValueError(f"RPM {key} exposes bundled libraries: {', '.join(leaked[:10])}")
    return dependencies


def publish(staged, record, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mercury-rpm-", dir=destination.parent) as directory:
        copied = Path(directory) / destination.name
        shutil.copyfile(staged, copied)
        copied.chmod(0o644)
        write_json(receipt_path(copied), record)
        receipt_path(copied).chmod(0o644)
        os.link(receipt_path(copied), receipt_path(destination))
        try:
            os.link(copied, destination)
        except BaseException:
            receipt_path(destination).unlink()
            raise


def create_rpm(args):
    if not sys.platform.startswith("linux"):
        raise ValueError("RPM repackaging requires a Linux host.")
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("RPM repackaging requires Python with tarfile.data_filter support.")
    for tool in ("rpmbuild", "rpm", "desktop-file-validate"):
        if shutil.which(tool) is None:
            raise ValueError(f"Required command not found: {tool}")
    archive = native_path(args.archive).absolute()
    if not archive.name.endswith(LINUX_SUFFIXES):
        raise ValueError("RPM input must be a recorded Linux en-US TAR archive.")
    source = configured_checkout()
    platform, tag = configured_target(source)
    inputs = build_inputs(source)
    if platform != "linux" or inputs["profile"] not in LINUX_RELEASE_PROFILES:
        raise ValueError("Select a Linux release profile matching the input archive.")
    base = validate_base_package(archive, "linux", tag, inputs)
    validate_l10n_workspace(REPOSITORY_ROOT, source)
    l10n = localization_inputs(source)
    packaging = packaging_inputs()
    variant = tag.rsplit("-", 1)[-1]
    number = os.environ.get("RPM_BUILD_NUMBER") or "1"
    if re.fullmatch(r"[1-9][0-9]*", number) is None:
        raise ValueError("RPM_BUILD_NUMBER must be a positive integer.")
    version = base["identity"]["version"]
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version) is None:
        raise ValueError("RPM repackaging requires a stable numeric release version.")
    release = f"{number}.{variant}"
    arch = base["identity"]["architecture"]
    destination = native_path(args.output).absolute() if args.output else (
        Path.cwd() / f"{PACKAGE_NAME}-{version}-{release}.{arch}.rpm"
    )
    if destination.suffix != ".rpm":
        raise ValueError("RPM output must use the .rpm extension.")
    for path in (destination, receipt_path(destination)):
        if path.exists() or path.is_symlink():
            raise ValueError(f"Output already exists: {path}")
    # Honor PATH like rpm/rpmbuild. CI supplies an adapter to the same pinned
    # packaging container, while ordinary hosts retain the RPM-config fallback.
    selected_rpmdeps = shutil.which("rpmdeps")
    rpmdeps = (Path(selected_rpmdeps) if selected_rpmdeps else
               Path(output(["rpm", "--eval", "%{_rpmconfigdir}"])) / "rpmdeps")
    if not rpmdeps.is_file() or not os.access(rpmdeps, os.X_OK):
        raise ValueError(f"RPM dependency generator is unavailable: {rpmdeps}")
    print(f"RPM: {PACKAGE_NAME} {version}-{release} ({arch}); input: {archive}", flush=True)
    if args.dry_run:
        print(f"Validated inputs; would create {destination} and its .mercury.json record.")
        return

    with tempfile.TemporaryDirectory(prefix="mercury-rpm-") as directory:
        work = Path(directory).resolve()
        if re.search(r'[\x00-\x1f\x7f%"\\]', str(work)):
            raise ValueError("TMPDIR contains unsupported RPM macro characters.")
        for name in ("BUILD", "BUILDROOT", "RPMS", "SOURCES", "SPECS", "SRPMS", "tmp", "rpmdb"):
            (work / name).mkdir()
        env = dict(os.environ, LC_ALL="C.UTF-8", TMPDIR=str(work / "tmp"),
                   PYTHONDONTWRITEBYTECODE="1")
        payload = stage_payload(archive, source, base, work, command_environment(source, env))
        files = inventory(payload)
        for name, digest in base["identity"]["nativeFiles"].items():
            if files["/" + (APP_PATH / name).as_posix()]["sha256"] != digest:
                raise ValueError(f"Staging changed the recorded browser binary: {name}")
        private = private_requirements(payload, rpmdeps, env)
        spec = write_spec(work, base, release, variant, private, files)
        subprocess.run([
            "rpmbuild", "-bb", "--dbpath", str(work / "rpmdb"),
            "--define", f"_topdir {work}", "--define", f"_tmppath {work / 'tmp'}",
            "--define", "_rpmfilename %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}.rpm",
            "--target", arch, str(spec),
        ], env=env, check=True)
        produced = list((work / "RPMS").rglob("*.rpm"))
        if len(produced) != 1:
            raise ValueError(f"Expected exactly one binary RPM, found {len(produced)}.")
        staged = produced[0]
        dependencies = verify_rpm(staged, base, release, files, private, work, env)
        if (sha256_file(archive) != base["sha256"]
                or json.loads(receipt_path(archive).read_text()) != base
                or build_inputs(source) != inputs or packaging_inputs() != packaging
                or localization_inputs(source) != l10n):
            raise ValueError("Source package, build, packaging or localization inputs changed.")
        record = {"schemaVersion": 1, "kind": "rpm-package", "identity": base["identity"],
                  "sha256": sha256_file(staged), "sourcePackage": base,
                  "packagingInputs": packaging, "localizationInputs": l10n,
                  "payloadSha256": digest_json(files), "rpm": {
                      "name": PACKAGE_NAME, "version": version, "release": release,
                      "architecture": arch, "variant": variant,
                      "rpmbuildVersion": output(["rpmbuild", "--version"], env=env),
                      **dependencies,
                  }}
        publish(staged, record, destination)
    print(f"Verified unsigned RPM and provenance: {destination}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="mercury rpm", description=__doc__,
        epilog="Requires a matching prepared Linux release profile, its en-US TAR and "
               ".mercury.json record, and a prepared L10NBASEDIR. RPM_BUILD_NUMBER "
               "defaults to 1. Existing outputs are never overwritten. No browser "
               "compilation, installation or signing is performed.",
    )
    parser.add_argument("archive", help="Recorded Linux en-US .tar.xz/.tar.bz2/.tar.gz")
    parser.add_argument("-o", "--output", help="Output RPM (default: variant-specific name in cwd)")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs without creating an RPM")
    args = parser.parse_args(argv)
    try:
        create_rpm(args)
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
