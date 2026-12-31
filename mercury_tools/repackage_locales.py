#!/usr/bin/env python3

"""Repackage an en-US Mercury build for every supported target locale."""

# Copyright (c) 2026 Alex313031 and gz83.

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from . import REPOSITORY_ROOT
from .common import (
    required_output,
    tool_command,
    default_source_directory,
    mach_command,
    native_path,
    run,
    target_platform,
)
from .firefox_build import (
    build_environment, build_inputs, build_platform, command_environment, configured_checkout,
    configured_target, packaging_inputs, require_base_locale,
    sha256_file, worktree_digest, write_json,
)
from .release_config import FIREFOX_VERSION


HELP = f"""Repackage an en-US Mercury build into every Firefox-supported locale for one
target platform.

Usage: ./mercury l10n repack --platform PLATFORM [options]

Options:
  --platform PLATFORM  linux, windows, or macos (required)
  --all-locales        Repackage every locale supported by the target
  --locales LOCALE...  Repackage only the listed locales
  --locales-file FILE  Read locales from FILE (one per line; # comments allowed)
  --package FILE       Local en-US package to repackage (or MERCURY_PACKAGE)
  --dest DIRECTORY     Artifact directory (defaults under the system temp directory)
  --resume             Skip artifacts with matching input records and checksums
  --langpacks-only     Build and publish only language-pack XPIs
  --dry-run            Validate and print the locale set without building
  -v, --verbose        Enable verbose Firefox repackaging output
  -h, --help           Show this help

Full repacks require the base package and its .mercury.json record even on
resume. Old directories without provenance must be regenerated.
Language-pack-only mode configures fresh object directories automatically;
it does not require a compiled browser or a base package.
Windows repacks require a ZIP base, not an EXE installer. Keep the base and its
record outside localization output/staging directories. A base named target.*
in the object directory's dist folder must be copied elsewhere before repacking.

The prepared L10NBASEDIR must come from mercury l10n prepare. The script selects the
platform-specific Firefox {FIREFOX_VERSION} locale set, including `ja` on
Linux/Windows and `ja-JP-mac` on macOS, and restores the object directory to
en-US on exit.
"""

SUPPORTED_PLATFORMS = {"linux", "windows", "macos"}


@dataclass(frozen=True)
class Options:
    platform: str
    package: Optional[str]
    destination: Optional[str]
    locales: tuple[str, ...]
    locales_file: Optional[str]
    all_locales: bool
    resume: bool
    langpacks_only: bool
    dry_run: bool
    verbose: bool


@dataclass(frozen=True)
class ArtifactContext:
    manager: tuple[str, ...]
    changesets: Path
    workspace: Path
    translations: Path
    reference_root: Path
    destination: Path
    platform: str
    locales: tuple[str, ...]
    artifact_tag: str
    artifact_kind: str
    inputs: Optional[Path] = None
    environment: Optional[dict] = None


class HelpRequested(Exception):
    """Raised when command-line help was requested."""


class UsageError(Exception):
    """Raised for an invalid command line."""

    def __init__(self, message: str, *, show_help: bool = False) -> None:
        super().__init__(message)
        self.show_help = show_help


def parse_arguments(arguments: list[str]) -> Options:
    if arguments in (["-h"], ["--help"]):
        raise HelpRequested

    platform = ""
    package = None
    destination = None
    locales = []
    locales_file = None
    all_locales = False
    resume = False
    langpacks_only = False
    dry_run = False
    verbose = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--platform":
            if index + 1 >= len(arguments):
                raise UsageError(f"{argument} requires a value.")
            platform = arguments[index + 1]
            index += 2
        elif argument in {"--package", "--dest", "--locales-file"}:
            if index + 1 >= len(arguments):
                raise UsageError(f"{argument} requires a value.")
            if argument == "--package":
                package = arguments[index + 1]
            elif argument == "--dest":
                destination = arguments[index + 1]
            else:
                locales_file = arguments[index + 1]
            index += 2
        elif argument == "--locales":
            index += 1
            start = index
            while index < len(arguments) and not arguments[index].startswith("-"):
                locales.append(arguments[index])
                index += 1
            if index == start:
                raise UsageError("--locales requires at least one locale.")
        elif argument == "--all-locales":
            all_locales = True
            index += 1
        elif argument == "--resume":
            resume = True
            index += 1
        elif argument == "--langpacks-only":
            langpacks_only = True
            index += 1
        elif argument == "--dry-run":
            dry_run = True
            index += 1
        elif argument in {"-v", "--verbose"}:
            verbose = True
            index += 1
        else:
            raise UsageError(f"Unknown option: {argument}", show_help=True)

    if not platform:
        raise UsageError("--platform is required.")
    if platform not in SUPPORTED_PLATFORMS:
        raise UsageError(f"Unsupported platform: {platform}")
    selection_count = int(all_locales) + int(bool(locales)) + int(
        locales_file is not None
    )
    if selection_count != 1:
        raise UsageError(
            "Select exactly one of --all-locales, --locales, or --locales-file."
        )
    return Options(
        platform=platform,
        package=package,
        destination=destination,
        locales=tuple(locales),
        locales_file=locales_file,
        all_locales=all_locales,
        resume=resume,
        langpacks_only=langpacks_only,
        dry_run=dry_run,
        verbose=verbose,
    )


def manager_command(manager: tuple[str, ...], arguments: list[str]) -> list[str]:
    return tool_command(*manager, *arguments)


def artifact_arguments(
    context: ArtifactContext, command: str, locales: tuple[str, ...]
) -> list[str]:
    return [
        command,
        *(["--inputs", str(context.inputs)] if context.inputs is not None else []),
        "--changesets",
        str(context.changesets),
        "--workspace",
        str(context.workspace),
        "--translations",
        str(context.translations),
        "--reference-root",
        str(context.reference_root),
        "--destination",
        str(context.destination),
        "--platform",
        context.platform,
        "--version",
        FIREFOX_VERSION,
        "--artifact-tag",
        context.artifact_tag,
        "--artifact-kind",
        context.artifact_kind,
        "--locales",
        *locales,
    ]


def inventory_arguments(
    context: ArtifactContext,
    command: str,
    output: Path,
) -> list[str]:
    return [
        *artifact_arguments(context, command, context.locales),
        "--output",
        str(output),
    ]


def run_manifest(context: ArtifactContext, output: Path) -> None:
    run(
        manager_command(
            context.manager,
            inventory_arguments(context, "manifest", output),
        ), env=context.environment,
    )


def run_publish(
    context: ArtifactContext,
    output: Path,
    overall: str,
    resumed_locales: tuple[str, ...],
) -> None:
    run(
        manager_command(
            context.manager,
            [
                *inventory_arguments(context, "publish", output),
                "--resumed-locales",
                *resumed_locales,
                "--overall",
                overall,
            ],
        ), env=context.environment,
    )


def validate_firefox_checkout(
    mercury_directory: Path, firefox_value: str
) -> Path:
    os.environ['MOZ_SRC_DIR'] = firefox_value
    return configured_checkout()


def default_destination(platform: str, langpacks_only: bool = False) -> Path:
    base = Path(tempfile.gettempdir()) if os.name == "nt" else Path("/tmp")
    family = "langpacks" if langpacks_only else "localized"
    return base / f"mercury-{family}-{platform}"


def resolve_destination(
    value: Optional[str], platform: str, langpacks_only: bool = False
) -> Path:
    if not value:
        return default_destination(platform, langpacks_only)
    destination = native_path(value)
    if not destination.is_absolute():
        destination = Path.cwd() / destination
    return destination


def resolve_base_package(value: Optional[str], platform: str) -> Path:
    package_value = value or os.environ.get("MERCURY_PACKAGE")
    if not package_value:
        raise ValueError(
            "A local en-US Mercury package is required. Pass --package FILE "
            "or set MERCURY_PACKAGE."
        )
    package = native_path(package_value)
    if not package.is_absolute():
        package = Path.cwd() / package
    package = package.resolve()
    if not package.is_file() or package.stat().st_size == 0:
        raise ValueError(f"Mercury base package is missing or empty: {package}")
    if platform == 'windows' and package.suffix.lower() != '.zip':
        raise ValueError('Windows localization requires the en-US ZIP and its .mercury.json record; use the ZIP instead of the EXE installer.')
    return package


def validate_base_location(package: Path, topobjdir: Path, destination: Path) -> None:
    from .l10n.artifact_manager import ARTIFACT_VALIDATORS

    package = package.resolve()
    dist = (topobjdir / 'dist').resolve()
    outputs = [(dist / name).resolve() for name in (
        *ARTIFACT_VALIDATORS, 'target.tar.gz', 'target.tar.bz2',
    )]
    staging = [dist / 'l10n-stage', dist / 'xpi-stage', destination.resolve()]
    if (package in outputs
            or any(path.exists() and package.samefile(path) for path in outputs)
            or any(package.is_relative_to(path.resolve()) for path in staging)):
        raise ValueError(
            f'Base package overlaps localization output or staging: {package}. '
            'Copy the package and its .mercury.json record outside the object '
            'and destination directories, then use that copy with --package.'
        )


def read_locale_file(value: str) -> list[str]:
    path = native_path(value)
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.is_file():
        raise ValueError(f"Locale list is missing: {path}")
    locales = []
    for line in path.read_text(encoding="utf-8").splitlines():
        locale = line.split("#", 1)[0].strip()
        if locale:
            locales.append(locale)
    if not locales:
        raise ValueError(f"Locale list is empty: {path}")
    return locales


def select_locales(options: Options, supported: list[str]) -> list[str]:
    if options.all_locales:
        return supported
    requested = (
        list(options.locales)
        if options.locales
        else read_locale_file(options.locales_file or "")
    )
    if len(requested) != len(set(requested)):
        raise ValueError("The requested locale list contains duplicates.")
    unknown = sorted(set(requested) - set(supported))
    if unknown:
        raise ValueError(
            f"Locales are not supported on {options.platform}: "
            + ", ".join(unknown)
        )
    requested_set = set(requested)
    return [locale for locale in supported if locale in requested_set]


def configured_artifact_tag(
    firefox_directory: Path, platform: str
) -> str:
    profile_platform, artifact_tag = configured_target(firefox_directory)
    if profile_platform != platform:
        raise ValueError(
            f'The active mozconfig targets {profile_platform}, not {platform}. '
            'Run mercury setup with the intended profile.'
        )
    return artifact_tag


def resume_artifacts(
    context: ArtifactContext, locales: tuple[str, ...]
) -> str:
    return required_output(
        manager_command(
            context.manager,
            artifact_arguments(context, "resume", locales),
        ), env=context.environment,
    )


def print_dry_run_manifest(
    context: ArtifactContext,
) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix="mercury-localization-manifest.", suffix=".tsv"
    )
    os.close(descriptor)
    output = Path(temporary_name)
    try:
        run_manifest(context, output)
        print(output.read_text(encoding="utf-8"), end="")
    finally:
        output.unlink(missing_ok=True)


def validate_repackage_environment(
    environment: dict, workspace: Path, platform: str, topobjdir: Path,
) -> None:
    if build_platform(environment) != platform:
        raise ValueError('Configured Firefox target differs from the selected platform.')
    if native_path(environment['topobjdir']).resolve() != topobjdir:
        raise ValueError('Firefox object directory changed during repackaging.')
    require_base_locale(environment)
    configured_workspace = environment.get('substs', {}).get('L10NBASEDIR')
    if (not isinstance(configured_workspace, str) or not configured_workspace
            or not native_path(configured_workspace).is_absolute()
            or native_path(configured_workspace).resolve() != workspace):
        raise ValueError('Configured L10NBASEDIR differs from the validated workspace.')


def prepare_repackage_environment(
    firefox_directory: Path, workspace: Path, platform: str, env: dict,
    *, base_package: Optional[Path] = None, destination: Optional[Path] = None,
) -> dict:
    environment = build_environment(firefox_directory, verbose=False, env=env)
    topobjdir = native_path(environment['topobjdir']).resolve()
    if base_package is not None:
        if destination is None:
            raise ValueError('A localization destination is required for a base package.')
        validate_base_location(base_package, topobjdir, destination)
    if (topobjdir / 'config.status').is_file():
        environment = build_environment(firefox_directory, env=env)
        if build_platform(environment) != platform:
            raise ValueError('Configured Firefox target differs from the selected platform.')
        try:
            validate_repackage_environment(environment, workspace, platform, topobjdir)
        except ValueError:
            pass
        else:
            return environment

    print('Configuring the object directory for localization...', flush=True)
    run(
        mach_command(['configure', '--enable-ui-locale=en-US',
                      f'--with-l10n-base={workspace}']),
        cwd=firefox_directory, env=env,
    )
    environment = build_environment(firefox_directory, env=env)
    validate_repackage_environment(environment, workspace, platform, topobjdir)
    return environment


def build_language_packs(
    firefox_directory: Path,
    environment: dict,
    destination: Path,
    locales: tuple[str, ...],
    artifact_tag: str,
    verbose: bool,
    env: dict,
) -> None:
    from .l10n.artifact_manager import published_name

    langpack_path = environment['substs'].get('PKG_LANGPACK_PATH')
    if (not isinstance(langpack_path, str) or Path(langpack_path).is_absolute()
            or '..' in Path(langpack_path).parts):
        raise ValueError('Firefox has no valid relative PKG_LANGPACK_PATH.')
    simple_name = environment['substs'].get('MOZ_SIMPLE_PACKAGE_NAME') or 'target'
    if not isinstance(simple_name, str) or Path(simple_name).name != simple_name:
        raise ValueError('Firefox has no valid MOZ_SIMPLE_PACKAGE_NAME basename.')
    source = (native_path(environment['topobjdir']) / 'dist'
              / langpack_path / f'{simple_name}.langpack.xpi')
    env = {**env, "MOZ_SIMPLE_PACKAGE_NAME": simple_name}
    for index, locale in enumerate(locales, 1):
        print(
            f"[langpack {index}/{len(locales)}] {locale}",
            flush=True,
        )
        source.unlink(missing_ok=True)
        command = mach_command(["build"])
        if verbose:
            command.append("-v")
        command.append(f"langpack-{locale}")
        run(command, cwd=firefox_directory, env=env)
        if not source.is_file() or source.stat().st_size == 0:
            raise ValueError(
                f"Firefox did not produce the expected language pack: {source}"
            )
        locale_directory = destination / locale
        locale_directory.mkdir(parents=True, exist_ok=True)
        published = locale_directory / published_name(
            "target.langpack.xpi", locale, FIREFOX_VERSION, artifact_tag
        )
        published.unlink(missing_ok=True)
        shutil.copy2(source, locale_directory / "target.langpack.xpi")


def finalize_repackage(
    status: int,
    context: ArtifactContext,
    manifest: Path,
    firefox_directory: Path,
    resumed_locales: tuple[str, ...],
    restore_configuration: bool,
    env: dict,
) -> int:
    from .l10n.locale_manager import validate_workspace_revision

    if restore_configuration:
        print("\nRestoring the object directory to en-US...")
        try:
            run(
                mach_command(["configure", "--enable-ui-locale=en-US",
                              f"--with-l10n-base={context.workspace}"]),
                cwd=firefox_directory, env=env,
            )
        except (OSError, subprocess.CalledProcessError):
            print(
                "Failed to restore the Firefox object directory to en-US.",
                file=sys.stderr,
            )
            status = 1

    expected = json.loads(context.inputs.read_text())
    validate_repackage_environment(
        build_environment(firefox_directory, env=env), context.workspace,
        context.platform, Path(expected['objectDirectory']),
    )
    if (build_inputs(firefox_directory) != expected['source']
            or validate_workspace_revision(context.workspace) != expected['l10nCommit']
            or worktree_digest(context.workspace) != expected['l10nChanges']
            or packaging_inputs() != expected['packagingInputs']):
        raise ValueError('Source, localization or packaging inputs changed during repackaging; no artifacts were published.')
    base = expected.get('basePackage')
    if base is not None:
        package = Path(env['MOZ_ARTIFACT_FILE'])
        if sha256_file(package) != base['sha256']:
            raise ValueError('Base package changed during repackaging; no artifacts were published.')
    overall = "success" if status == 0 else "failed"
    print(
        f"Publishing and inventorying {len(context.locales)} locales...",
        flush=True,
    )
    try:
        run_publish(context, manifest, overall, resumed_locales)
    except (OSError, subprocess.CalledProcessError):
        print("Failed to publish localized artifacts.", file=sys.stderr)
        status = 1

    print(f"Localization manifest: {manifest}")
    if status:
        print(f"Localization failed (exit code {status}); check the errors above and "
              "incomplete entries in the manifest.", file=sys.stderr)
    else:
        print("Localization completed successfully.")
    return status


def repackage(
    options: Options,
) -> int:
    from .l10n.artifact_manager import ARTIFACT_VALIDATORS, begin_run, published_name
    from .l10n.locale_manager import (
        load_changesets, load_marker, locales_for_platform, validate_workspace_revision,
    )
    from .package_identity import validate_base_package

    mercury_directory = REPOSITORY_ROOT
    locale_manager = ("l10n", "locales")
    artifact_manager = ("l10n", "artifacts")
    translations = mercury_directory / "l10n/translations.json"
    firefox_value = os.environ.get("MOZ_SRC_DIR") or default_source_directory(
        target_platform([])
    )

    if shutil.which("git") is None:
        raise ValueError("Required command is unavailable: git")
    firefox_directory = validate_firefox_checkout(
        mercury_directory, firefox_value
    )

    workspace_value = os.environ.get("L10NBASEDIR")
    if not workspace_value or not native_path(workspace_value).is_dir():
        raise ValueError(
            "L10NBASEDIR must point to a workspace created by mercury l10n prepare."
        )
    workspace = native_path(workspace_value).resolve()
    env = {**os.environ, "L10NBASEDIR": str(workspace), "MERCURY_L10N_REPACK": "1"}
    env = command_environment(firefox_directory, env)

    changesets = firefox_directory / "browser/locales/l10n-changesets.json"
    locales_output = required_output(
        manager_command(
            locale_manager,
            [
                "list",
                "--changesets",
                str(changesets),
                "--platform",
                options.platform,
            ],
        )
    )
    supported_locales = locales_output.splitlines() if locales_output else []
    if not supported_locales:
        raise ValueError(f"Firefox returned no locales for {options.platform}.")
    locales = tuple(select_locales(options, supported_locales))
    artifact_tag = configured_artifact_tag(
        firefox_directory, options.platform
    )
    artifact_kind = "langpack" if options.langpacks_only else "full"

    destination = resolve_destination(
        options.destination, options.platform, options.langpacks_only
    )
    reference_root = firefox_directory / "browser/locales/en-US"
    context = ArtifactContext(
        manager=artifact_manager,
        changesets=changesets,
        workspace=workspace,
        translations=translations,
        reference_root=reference_root,
        destination=destination,
        platform=options.platform,
        locales=locales,
        artifact_tag=artifact_tag,
        artifact_kind=artifact_kind,
        environment=env,
    )
    if options.dry_run:
        print_dry_run_manifest(context)
        return 0

    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Artifact destination is not a directory: {destination}")
    if (
        not options.resume
        and destination.is_dir()
        and next(destination.iterdir(), None) is not None
    ):
        raise ValueError(f"Artifact destination must be empty: {destination}")

    source_inputs = build_inputs(firefox_directory)
    base_package = resolve_base_package(options.package, options.platform) if not options.langpacks_only else None
    base_record = validate_base_package(
        base_package, options.platform, artifact_tag, source_inputs
    ) if base_package is not None else None
    marker = load_marker(workspace, translations, reference_root,
                         locales_for_platform(load_changesets(changesets), 'all'))
    if base_package is not None:
        env['MOZ_ARTIFACT_FILE'] = str(base_package)
    environment = prepare_repackage_environment(
        firefox_directory, workspace, options.platform, env,
        base_package=base_package, destination=destination,
    )
    topobjdir = native_path(environment['topobjdir']).resolve()
    inputs = {
        'version': FIREFOX_VERSION, 'platform': options.platform,
        'artifactTag': artifact_tag, 'artifactKind': artifact_kind,
        'source': source_inputs, 'basePackage': base_record,
        'l10nMarker': marker, 'l10nChanges': worktree_digest(workspace),
        'l10nCommit': validate_workspace_revision(workspace),
        'l10nWorkspace': str(workspace), 'objectDirectory': str(topobjdir),
        'changesetsSha256': sha256_file(changesets),
        'packagingInputs': packaging_inputs(),
        'packageFormatOverride': os.environ.get('MOZ_PKG_FORMAT', ''),
    }
    begin_run(destination, inputs, options.resume)
    context = replace(context, inputs=destination / 'mercury-inputs.json')
    write_json(context.inputs, inputs)
    manifest = destination / "localization-manifest.tsv"

    resumed_locales: tuple[str, ...] = ()
    if options.resume:
        print(
            f"Validating {len(locales)} existing locale directories...",
            flush=True,
        )
        completed_output = resume_artifacts(context, locales)
        completed = set(completed_output.splitlines()) if completed_output else set()
        resumed_locales = tuple(
            locale for locale in locales if locale in completed
        )
    pending_locales = tuple(
        locale for locale in locales if locale not in resumed_locales
    )
    for locale in pending_locales:
        directory = destination / locale
        if directory.is_symlink():
            raise ValueError(f'Locale destination is a symbolic link: {directory}')
        for native in ('target.langpack.xpi', *ARTIFACT_VALIDATORS):
            for name in (native, published_name(native, locale, FIREFOX_VERSION, artifact_tag)):
                path = directory / name
                if path.exists() or path.is_symlink():
                    if path.is_symlink() or not path.is_file():
                        raise ValueError(f'Unsafe incomplete artifact: {path}')
                    path.unlink()
    run_manifest(context, manifest)

    print(f"Selected locales: {len(locales)}")
    if resumed_locales:
        print(f"Already complete: {len(resumed_locales)}")
    print(f"Locales to repackage: {len(pending_locales)}")
    status = 0
    if pending_locales:
        try:
            if options.langpacks_only:
                build_language_packs(
                    firefox_directory,
                    environment,
                    destination,
                    pending_locales,
                    artifact_tag,
                    options.verbose,
                    env,
                )
            else:
                command = mach_command(
                    [
                        "repackage-single-locales",
                        "--locales",
                        *pending_locales,
                        "--dest",
                        str(destination),
                    ]
                )
                if options.verbose:
                    command.append("--verbose")
                run(command, cwd=firefox_directory, env=env)
        except subprocess.CalledProcessError as error:
            status = error.returncode or 1
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            status = 1
        except KeyboardInterrupt:
            status = 130
    return finalize_repackage(
        status,
        context,
        manifest,
        firefox_directory,
        resumed_locales,
        bool(pending_locales) and not options.langpacks_only,
        env,
    )


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        options = parse_arguments(argv)
    except HelpRequested:
        print(HELP, end="")
        return 0
    except UsageError as error:
        print(error, file=sys.stderr)
        if error.show_help:
            print(HELP, end="", file=sys.stderr)
        return 2

    try:
        return repackage(options)
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
