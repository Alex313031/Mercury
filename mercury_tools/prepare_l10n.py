#!/usr/bin/env python3

"""Create and validate a complete Mercury localization workspace."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import REPOSITORY_ROOT
from .common import (
    default_source_directory,
    git_output,
    native_path,
    required_output,
    run,
    target_platform,
    tool_command,
)
from .release_config import (
    FIREFOX_COMMIT,
    FIREFOX_VERSION,
    L10N_COMMIT,
    patches_for_role,
)


REFERENCE_PATCHES = patches_for_role("l10n-reference")
BRANDING_OPTION = re.compile(
    r"^[ \t]*ac_add_options[ \t]+"
    r"--with-branding=browser/branding/mercury(?:[ \t]|$)",
    re.MULTILINE,
)

HELP = f"""Usage: ./mercury l10n prepare SOURCE_REPOSITORY OUTPUT_DIRECTORY

Create an isolated Firefox {FIREFOX_VERSION} localization checkout that covers
every locale supported by the pinned Firefox release. Upstream translations are
reused, with a small Mercury-only catalog overlaid and review status recorded per
message. Upstream gaps are reported separately. SOURCE_REPOSITORY is never modified, and
OUTPUT_DIRECTORY must not already exist. Run mercury setup first and set MOZ_SRC_DIR
if the prepared Firefox checkout is not at its platform default location.
"""


def command_succeeds(command: list[str]) -> bool:
    return (
        subprocess.run(
            command,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def files_equal(first: Path, second: Path) -> bool:
    return (
        first.is_file()
        and second.is_file()
        and first.read_bytes() == second.read_bytes()
    )


def prepare(source_value: str, output_value: str) -> None:
    mercury_directory = REPOSITORY_ROOT
    source_repository = native_path(source_value)
    output_directory = native_path(output_value)
    source_value = str(source_repository)
    output_value = str(output_directory)
    firefox_value = os.environ.get("MOZ_SRC_DIR") or default_source_directory(
        target_platform([])
    )
    firefox_directory = native_path(firefox_value)

    if shutil.which("git") is None:
        raise ValueError("Required command is unavailable: git")
    if not command_succeeds(
        ["git", "-C", source_value, "rev-parse", "--git-dir"]
    ):
        raise ValueError(f"Localization Git repository not found: {source_value}")
    if git_output(
        [
            "-C",
            str(firefox_directory),
            "rev-parse",
            "--is-inside-work-tree",
        ],
        stderr=subprocess.DEVNULL,
    ) != "true":
        raise ValueError(
            f"Prepared Firefox Git checkout not found: {firefox_value}"
        )

    current_commit = required_output(
        ["git", "-C", str(firefox_directory), "rev-parse", "HEAD"]
    )
    if current_commit != FIREFOX_COMMIT:
        raise ValueError(
            f"Expected Firefox commit {FIREFOX_COMMIT}, "
            f"found {current_commit}."
        )

    for patch in REFERENCE_PATCHES:
        if not command_succeeds(
            [
                "git",
                "-C",
                str(firefox_directory),
                "apply",
                "--reverse",
                "--check",
                str(patch),
            ]
        ):
            raise ValueError(
                f"{patch.name} is not applied to {firefox_value}; "
                "run mercury setup first."
            )

    expected_branding = (
        mercury_directory / "browser/branding/mercury/configure.sh"
    )
    actual_branding = firefox_directory / "browser/branding/mercury/configure.sh"
    if not files_equal(expected_branding, actual_branding):
        raise ValueError(
            "Mercury branding overlay is missing or stale in "
            f"{firefox_value}; run mercury setup first."
        )

    mozconfig = firefox_directory / "mozconfig"
    if not mozconfig.is_file() or BRANDING_OPTION.search(
        mozconfig.read_text(encoding="utf-8")
    ) is None:
        raise ValueError(
            "The configured checkout does not select Mercury branding: "
            f"{firefox_value}/mozconfig"
        )

    changesets = firefox_directory / "browser/locales/l10n-changesets.json"
    translations = mercury_directory / "l10n/translations.json"
    if not changesets.is_file():
        raise ValueError(
            f"Firefox localization changesets are missing: {changesets}"
        )
    if output_directory.exists():
        raise ValueError(
            "Output path already exists; choose a new empty path: "
            f"{output_value}"
        )
    if not command_succeeds(
        [
            "git",
            "-C",
            source_value,
            "cat-file",
            "-e",
            f"{L10N_COMMIT}^{{commit}}",
        ]
    ):
        raise ValueError(
            f"Required localization revision is unavailable: {L10N_COMMIT}"
        )

    run(["git", "clone", "--no-checkout", source_value, output_value])
    run(
        ["git", "checkout", "--detach", L10N_COMMIT],
        cwd=output_directory,
    )
    run(
        [
            *tool_command("l10n", "locales", "apply-translations"),
            "--changesets",
            str(changesets),
            "--workspace",
            str(output_directory),
            "--reference-root",
            str(firefox_directory / "browser/locales/en-US"),
            "--firefox-root",
            str(firefox_directory),
            "--translations",
            str(translations),
            "--firefox-commit",
            FIREFOX_COMMIT,
        ]
    )

    prepared_directory = output_directory.resolve().as_posix()
    print("\nMercury localization workspace is ready.")
    print(f"export L10NBASEDIR={shlex.quote(prepared_directory)}")


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments in (["--help"], ["-h"]):
        print(HELP, end="")
        return 0
    if len(arguments) != 2 or any(
        argument in {"--help", "-h"} for argument in arguments
    ):
        print(HELP, end="", file=sys.stderr)
        return 2
    try:
        prepare(arguments[0], arguments[1])
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
