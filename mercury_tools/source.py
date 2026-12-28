#!/usr/bin/env python3

"""Clone, synchronize, and restore the Firefox checkout."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import REPOSITORY_ROOT
from .common import (
    ALLOWED_ORIGINS,
    FIREFOX_REPOSITORY,
    UsageError,
    default_source_directory,
    git_output,
    mach_command,
    native_path,
    run,
    target_platform,
)


def checkout_configuration() -> tuple[str, Path]:
    source = os.environ.get("MOZ_SRC_DIR") or default_source_directory(
        target_platform([])
    )
    os.environ["MOZ_SRC_DIR"] = source
    return source, native_path(source)


def export_source(destination_value: str) -> None:
    from .release_config import FIREFOX_COMMIT, FIREFOX_VERSION, L10N_COMMIT

    destination = native_path(destination_value).resolve()
    if destination.exists() or destination.is_relative_to(REPOSITORY_ROOT.resolve()):
        raise ValueError("Source export needs a new directory outside the Mercury checkout.")
    command = ["git", "-c", "core.fsmonitor=false", "-C", str(REPOSITORY_ROOT)]
    excluded = ("mozconfigs/ga", ".aws", ".codex", ".agents", ".env")
    pathspec = [".", *(f":(exclude){name}" for name in excluded)]
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    dirty = subprocess.check_output(
        [*command, "status", "--porcelain", "--untracked-files=all", "--", *pathspec], env=env
    )
    if dirty:
        raise ValueError("Commit the reviewed Mercury changes before exporting release sources; no files were exported.")
    revision = subprocess.check_output([*command, "rev-parse", "HEAD"], env=env, text=True).strip()
    paths = subprocess.check_output(
        [*command, "ls-tree", "-r", "--name-only", "-z", revision], env=env
    ).decode().split("\0")
    paths = [name for name in paths if name and not any(
        name == private or name.startswith(private + "/") for private in excluded
    )]
    if not paths:
        raise ValueError("No public source files are available for export.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mercury-source-", dir=destination.parent) as directory:
        staging = Path(directory) / "export"
        staging.mkdir()
        name = f"mercury-{FIREFOX_VERSION}-{revision[:12]}-source.tar"
        archive = staging / name
        subprocess.run(
            [*command, "archive", "--format=tar", "--prefix=mercury/", f"--output={archive}", revision, "--", *paths],
            check=True, env=env,
        )
        digest = hashlib.sha256()
        with archive.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        record = {
            "schemaVersion": 1,
            "kind": "mercury-source-recipe",
            "version": FIREFOX_VERSION,
            "mercury": {"repository": "https://github.com/Alex313031/Mercury", "commit": revision,
                        "archive": name, "sha256": digest.hexdigest()},
            "firefox": {"repository": "https://github.com/mozilla-firefox/firefox", "commit": FIREFOX_COMMIT},
            "localization": {"repository": "https://github.com/mozilla-l10n/firefox-l10n", "commit": L10N_COMMIT},
            "excludedPrivatePaths": list(excluded),
            "scope": "Mercury sources and recipe only. Publish matching upstream sources or accessible immutable references. Include any additional downstream edits; verify against the actual binary inputs.",
        }
        (staging / "SOURCE-RECORD.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        (staging / "SHA256SUMS").write_text(f"{digest.hexdigest()}  {name}\n", encoding="utf-8")
        if destination.exists():
            raise ValueError("Source export destination appeared during export; refusing to overwrite it.")
        staging.rename(destination)
    print(f"Source archive and SOURCE-RECORD.json: {destination}")
    print("Publish them with matching binaries and verify upstream source availability. Nothing was uploaded.")


def validate_checkout(
    source_value: str, source_directory: Path, *, suggest_bootstrap: bool
) -> None:
    suggestion = " Run ./mercury bootstrap first." if suggest_bootstrap else ""
    if shutil.which("git") is None:
        raise ValueError(
            f"Firefox Git checkout not found at {source_value}.{suggestion}"
        )
    root = git_output(
        [
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(source_directory),
            "rev-parse",
            "--show-toplevel",
        ],
        stderr=subprocess.DEVNULL,
    )
    if not root:
        raise ValueError(
            f"Firefox Git checkout not found at {source_value}.{suggestion}"
        )
    if native_path(root).resolve() != source_directory.resolve():
        raise ValueError(
            "MOZ_SRC_DIR must point to the Firefox Git work-tree root: "
            f"{root}"
        )

    origin_url = git_output(
        [
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(source_directory),
            "remote",
            "get-url",
            "origin",
        ],
        stderr=subprocess.DEVNULL,
    )
    if origin_url not in ALLOWED_ORIGINS:
        raise ValueError(
            "Refusing to clean a checkout with an unexpected origin: "
            f"{origin_url}"
        )


@contextmanager
def maintenance_environment(source_directory: Path, *, bootstrap: bool = False):
    """Keep source maintenance independent of prepared build toolchains."""
    source_directory = source_directory.resolve()
    env = dict(os.environ)
    env["MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE"] = "none"
    env.pop("MACH_USE_SYSTEM_PYTHON", None)
    config = ""
    if not bootstrap:
        # dump_env.py runs outside Mach's in-process module search path.
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (
            str(source_directory / "testing/mozbase/mozshellutil"), env.get("PYTHONPATH"),
        )))
        selected = native_path(env.get("MOZCONFIG") or str(source_directory / "mozconfig"))
        if not selected.is_absolute():
            selected = source_directory / selected
        contents = selected.read_bytes() if selected.is_file() else None
        from .setup import PROFILE_CONFIGS
        from .firefox_build import LINUX_RELEASE_PROFILES, NATIVE_RELEASE_PROFILES

        profiles = {name for _label, name in PROFILE_CONFIGS.values()
                    if name.startswith("mozconfig-win-msvc-cross")
                    or name in {"mozconfig-macos-x64-cross", "mozconfig-macos-arm64-cross"}
                    or name in LINUX_RELEASE_PROFILES or name in NATIVE_RELEASE_PROFILES}
        if contents is None or not any(
            contents == (REPOSITORY_ROOT / "mozconfigs" / name).read_bytes() for name in profiles
        ):
            yield env
            return
        options = [line for line in contents.decode().splitlines()
                   if line.startswith("mk_add_options MOZ_OBJDIR=")]
        if len(options) != 1:
            raise ValueError("Locked-tool mozconfig must declare one object directory for clobber.")
        config = options[0] + "\n"
    if bootstrap and env.get("MOZBUILD_STATE_PATH") in {
        env.get("MERCURY_MACOS_TOOLS"), env.get("MERCURY_WINDOWS_TOOLS"), env.get("MERCURY_LINUX_TOOLS")
    }:
        env.pop("MOZBUILD_STATE_PATH", None)
    with tempfile.TemporaryDirectory(prefix="mercury-source-") as directory:
        path = Path(directory) / "mozconfig"
        path.write_text(config, encoding="utf-8")
        env["MOZCONFIG"] = str(path)
        yield env


def sync_checkout(
    default_revision: str,
    *,
    remote_branch: bool,
    expected_commit: str = "",
) -> None:
    source_value, source_directory = checkout_configuration()
    revision = os.environ.get("FIREFOX_REVISION") or default_revision
    os.environ["FIREFOX_REVISION"] = revision
    validate_checkout(source_value, source_directory, suggest_bootstrap=True)

    print(f"Syncing Firefox to {revision}...")
    git = ["git", "-c", "core.fsmonitor=false"]
    if remote_branch:
        branch_ref = f"refs/heads/{revision}"
        valid_branch = subprocess.run(
            ["git", "check-ref-format", branch_ref],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode == 0
        if not valid_branch:
            raise ValueError(f"Invalid remote branch name: {revision}")
        remote_ref = f"refs/remotes/origin/{revision}"
        run(
            [*git, "fetch", "--tags", "origin", f"+{branch_ref}:{remote_ref}"],
            cwd=source_directory,
        )
        revision_target = remote_ref
    else:
        run([*git, "fetch", "--tags", "origin"], cwd=source_directory)
        revision_target = revision

    checkout_target = git_output(
        [
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(source_directory),
            "rev-parse",
            "--verify",
            "--end-of-options",
            f"{revision_target}^{{commit}}",
        ],
        stderr=subprocess.DEVNULL,
    )
    if not checkout_target:
        target_kind = "remote branch" if remote_branch else "revision"
        raise ValueError(f"Firefox {target_kind} is unavailable: {revision}")
    if (
        expected_commit
        and revision == default_revision
        and checkout_target != expected_commit
    ):
        raise ValueError(
            f"Firefox release {default_revision} resolves to {checkout_target}; "
            f"expected {expected_commit}."
        )

    run([*git, "reset", "--hard"], cwd=source_directory)
    run([*git, "clean", "-fd"], cwd=source_directory)
    run(
        [*git, "checkout", "--detach", checkout_target],
        cwd=source_directory,
    )
    with maintenance_environment(source_directory) as env:
        run(mach_command(["clobber", "objdir"]), cwd=source_directory, env=env)
    with maintenance_environment(source_directory, bootstrap=True) as env:
        run(
            mach_command(["bootstrap", "--application-choice", "browser"]),
            cwd=source_directory, env=env,
        )

    if remote_branch:
        print(f"\nDone. Firefox is at {revision} ({checkout_target}).")
        print(
            "Migrate the Mercury patches and update release.json before "
            "running ./mercury setup."
        )
    elif not expected_commit or checkout_target == expected_commit:
        print("\nDone. Return to the Mercury repository and run ./mercury setup.")
    else:
        print(f"\nDone. Firefox is at {revision} ({checkout_target}).")
        print(
            "This revision differs from Mercury's pinned release. Update "
            "release.json and migrate the patches before running ./mercury setup."
        )


def bootstrap(platform: str) -> None:
    from .release_config import FIREFOX_RELEASE

    source_value = os.environ.get("MOZ_SRC_DIR") or default_source_directory(platform)
    source_directory = native_path(source_value)
    revision = os.environ.get("FIREFOX_REVISION") or FIREFOX_RELEASE
    os.environ["MOZ_SRC_DIR"] = source_value

    if shutil.which("git") is None:
        raise ValueError("git is required. Install Git and run this script again.")

    if source_directory.exists():
        root = git_output(
            [
                "-c", "core.fsmonitor=false", "-C", str(source_directory),
                "rev-parse", "--show-toplevel",
            ],
            stderr=subprocess.DEVNULL,
        )
        if not root:
            raise ValueError(
                "MOZ_SRC_DIR exists but is not a Git working tree: "
                f"{source_value}"
            )
        if native_path(root).resolve() != source_directory.resolve():
            raise ValueError(
                "MOZ_SRC_DIR must point to the Firefox Git work-tree root: "
                f"{root}"
            )
    else:
        source_directory.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", FIREFOX_REPOSITORY, str(source_directory)])

    origin_url = git_output(
        ["-C", str(source_directory), "remote", "get-url", "origin"],
        stderr=subprocess.DEVNULL,
    )
    if origin_url not in ALLOWED_ORIGINS:
        raise ValueError(
            "Refusing to modify a checkout with an unexpected origin: "
            f"{origin_url}"
        )

    run(["git", "fetch", "--tags", "origin"], cwd=source_directory)
    run(["git", "checkout", "--detach", revision], cwd=source_directory)
    with maintenance_environment(source_directory, bootstrap=True) as env:
        run(
            mach_command(["bootstrap", "--application-choice", "browser"]),
            cwd=source_directory, env=env,
        )

    print(f"\nFirefox is ready at {source_value} (revision {revision}).")
    print("Return to the Mercury repository and run ./mercury setup.")


def restore_current_revision() -> None:
    source_value, source_directory = checkout_configuration()
    validate_checkout(source_value, source_directory, suggest_bootstrap=False)

    run(["git", "reset", "--hard", "HEAD"], cwd=source_directory)
    run(["git", "clean", "-fd"], cwd=source_directory)
    with maintenance_environment(source_directory) as env:
        run(mach_command(["clobber", "objdir"]), cwd=source_directory, env=env)

    print("\nDone. Return to the Mercury repository and run ./mercury setup.")


def validate_clean_paths(source_directory: Path) -> None:
    source = source_directory.resolve()
    protected = {
        "Mercury repository": REPOSITORY_ROOT,
        "Mozilla tools and caches": Path.home() / ".mozbuild",
        "Cargo tools and caches": Path.home() / ".cargo",
        "Rust toolchains": Path.home() / ".rustup",
    }
    for name in (
        "MOZBUILD_STATE_PATH", "MERCURY_WINDOWS_ROOT", "MERCURY_MACOS_ROOT", "MERCURY_LINUX_ROOT",
        "MERCURY_LINUX_TOOLS", "MERCURY_NATIVE_ROOT", "MERCURY_NATIVE_PGO_DIR",
        "MERCURY_WINDOWS_TOOLS", "MERCURY_MACOS_TOOLS", "CARGO_HOME", "RUSTUP_HOME",
        "WINSYSROOT", "VC_PATH", "WINDOWSSDKDIR", "MOZ_FETCHES_DIR",
        "MOZ_MACOS_SDK", "MACOS_SDK_DIR", "SDKROOT", "L10NBASEDIR",
    ):
        if os.environ.get(name):
            protected[name] = native_path(os.environ[name]).expanduser()
    for name, path in protected.items():
        path = path.absolute()
        # Check ancestors too: a tool path can enter the checkout through a symlink.
        if (source.is_relative_to(path.resolve())
                or any(parent.resolve().is_relative_to(source)
                       for parent in (path, *path.parents))):
            raise ValueError(
                f"Refusing full cleanup: {name} overlaps the Firefox checkout: {path}. "
                "Keep the source checkout separate from tools, caches and localization inputs."
            )


def clean_pinned_revision(*, dry_run: bool = False) -> None:
    from .release_config import FIREFOX_COMMIT, FIREFOX_RELEASE

    source_value, source_directory = checkout_configuration()
    validate_checkout(source_value, source_directory, suggest_bootstrap=False)
    validate_clean_paths(source_directory)
    git = ["git", "-c", "core.fsmonitor=false"]
    commit = git_output(
        [*git[1:], "-C", str(source_directory), "rev-parse", "--verify",
         "--end-of-options", f"{FIREFOX_COMMIT}^{{commit}}"],
        stderr=subprocess.DEVNULL,
    )
    if commit != FIREFOX_COMMIT:
        raise ValueError(
            f"Pinned Firefox commit {FIREFOX_COMMIT} is unavailable locally. "
            "Fetch the pinned release into this checkout before retrying."
        )
    print(f"Firefox checkout: {source_directory.resolve()}", flush=True)
    print(f"Pinned release: {FIREFOX_RELEASE} ({commit})", flush=True)
    if dry_run:
        print("Dry run: tracked worktree differences relative to the pin:", flush=True)
        run([*git, "diff", "--no-ext-diff", "--stat", commit, "--"], cwd=source_directory)
        print("Staged differences relative to the pin:", flush=True)
        run([*git, "diff", "--no-ext-diff", "--cached", "--stat", commit, "--"], cwd=source_directory)
        print("Untracked and ignored files to remove:", flush=True)
        run([*git, "clean", "-ndx"], cwd=source_directory)
        return

    print("Discarding tracked changes and all untracked/ignored source-tree outputs...", flush=True)
    run([*git, "checkout", "--detach", "--force", commit], cwd=source_directory)
    run([*git, "clean", "-fdx"], cwd=source_directory)
    print("\nDone. Firefox is at the pinned release; external tools and caches were retained.")
    print("Git clean does not force-delete nested repositories. Run ./mercury setup before building.")


BOOTSTRAP_HELP = """Clone Firefox with Git and bootstrap a Mercury build environment.

Usage: ./mercury bootstrap [--linux|--mac|--win]

Environment variables:
  MOZ_SRC_DIR       Firefox checkout root directory (default: $HOME/firefox,
                    or /c/mozilla-source/firefox on Windows)
  FIREFOX_REVISION  Git tag, branch, or commit to check out
                    (default: {FIREFOX_RELEASE})
"""

SYNC_HELP = """Restore the Firefox checkout and sync it to Mercury's stable base.

Usage: ./mercury source sync

Set MOZ_SRC_DIR to choose the Firefox checkout and FIREFOX_REVISION to
override the default release tag ({FIREFOX_RELEASE}).

WARNING: tracked and untracked changes in the Firefox checkout are removed.
"""

TIP_HELP = """Restore the Firefox checkout and sync it to the development tip.

Usage: ./mercury source tip

Set MOZ_SRC_DIR to choose the checkout. FIREFOX_REVISION defaults to main.
WARNING: tracked and untracked changes in the Firefox checkout are removed.
"""

RESET_HELP = """Restore the Firefox checkout to its current Git revision.

Usage: ./mercury source reset

Set MOZ_SRC_DIR to choose the Firefox checkout.
WARNING: tracked and untracked changes in the Firefox checkout are removed.
"""


CLEAN_HELP = """Restore pinned Firefox and remove all source-tree build outputs.

Usage: ./mercury source clean [--dry-run]

Set MOZ_SRC_DIR to choose the Firefox checkout. The exact commit in release.json
must already be available locally; FIREFOX_REVISION is ignored. The command
detaches HEAD without moving existing branches. It does not fetch, bootstrap,
or run mach, so no configured mozconfig or cross-tool environment is required.

WARNING: tracked changes and all untracked/ignored files in the checkout are
discarded, including every object directory, package, build record and mozconfig.
Git clean does not force-delete nested repositories. External object directories
and exported packages are outside the cleanup scope.

External toolchains, SDKs, PGO and caches are retained. Cleanup is refused if
the checkout overlaps Mercury, standard tool/cache directories, or configured
toolchain/SDK/localization paths. Stop builds and save any work you need first.

--dry-run  Show tracked differences and git clean's removal list without changes.
"""


HELP = {
    "bootstrap": BOOTSTRAP_HELP,
    "sync": SYNC_HELP,
    "tip": TIP_HELP,
    "reset": RESET_HELP,
    "clean": CLEAN_HELP,
    "export": """Usage: ./mercury source export OUTPUT_DIRECTORY

Export a clean, committed Mercury source snapshot and SOURCE-RECORD.json to a
new directory outside the checkout. Private credential/configuration paths are
excluded. No Firefox files are changed, no build runs, and nothing is uploaded.
This exports Mercury sources, not the full upstream Firefox/l10n trees. Publish
matching upstream sources or accessible immutable references and any additional
downstream modifications. See docs/SOURCE_CODE.md and docs/RELEASING.md.
""",
}


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    action = arguments.pop(0) if arguments else ""
    if action not in HELP:
        print("Unknown source action; use ./mercury --help.", file=sys.stderr)
        return 2
    help_text = HELP[action]
    if action in {"bootstrap", "sync"}:
        from .release_config import FIREFOX_COMMIT, FIREFOX_RELEASE

        help_text = help_text.format(FIREFOX_RELEASE=FIREFOX_RELEASE)
    if arguments in (["--help"], ["-h"]):
        print(help_text, end="")
        return 0
    if (action not in {"bootstrap", "export"} and arguments
            and not (action == "clean" and arguments == ["--dry-run"])):
        argument = arguments[0] or "<empty>"
        print(f"Unknown option: {argument}", file=sys.stderr)
        print(help_text, end="", file=sys.stderr)
        return 2
    try:
        if action == "export":
            if len(arguments) != 1 or arguments[0].startswith("-"):
                raise UsageError("source export requires an output directory")
            export_source(arguments[0])
        elif action == "bootstrap":
            bootstrap(target_platform(arguments))
        elif action == "sync":
            sync_checkout(
                FIREFOX_RELEASE,
                remote_branch=False,
                expected_commit=FIREFOX_COMMIT,
            )
        elif action == "tip":
            sync_checkout("main", remote_branch=True)
        elif action == "clean":
            clean_pinned_revision(dry_run=bool(arguments))
        else:
            restore_current_revision()
    except UsageError:
        print(help_text, end="", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
