#!/usr/bin/env python3

"""Shared process, platform, and checkout helpers."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import REPOSITORY_ROOT


FIREFOX_REPOSITORY = "https://github.com/mozilla-firefox/firefox.git"

ALLOWED_ORIGINS = {
    "https://github.com/mozilla-firefox/firefox",
    FIREFOX_REPOSITORY,
    "git@github.com:mozilla-firefox/firefox.git",
}

class UsageError(Exception):
    """Raised when the command line is not supported."""

def pgo_mode(parent=None) -> str:
    parent = os.environ if parent is None else parent
    mode = parent.get("MERCURY_PGO_MODE") or "official"
    if mode not in {"official", "local"}:
        raise ValueError("MERCURY_PGO_MODE must be official or local.")
    return mode

def target_platform(arguments: List[str]) -> str:
    if len(arguments) > 1:
        raise UsageError
    if arguments:
        argument = arguments[0]
        if argument in {"--linux", "--mac", "--win"}:
            return argument[2:]
        raise UsageError
    if sys.platform.startswith(("win", "cygwin", "msys")):
        return "win"
    if sys.platform == "darwin":
        return "mac"
    return "linux"

def default_source_directory(platform: str) -> str:
    if platform == "win":
        return "/c/mozilla-source/firefox"
    try:
        return f"{os.environ['HOME']}/firefox"
    except KeyError as error:
        raise ValueError("HOME is not set") from error

def native_path(path: str) -> Path:
    if os.name == "nt":
        match = re.fullmatch(r"/([A-Za-z])(?:/(.*))?", path)
        if match:
            drive, remainder = match.groups()
            path = f"{drive.upper()}:/{remainder or ''}"
    return Path(path)

def run(command: List[str], *, cwd: Optional[Path] = None, env=None) -> None:
    subprocess.run(command, cwd=cwd, env=env, check=True)

def git_output(arguments: List[str], *, stderr=None) -> str:
    result = subprocess.run(
        ["git", *arguments],
        check=False,
        stdout=subprocess.PIPE,
        stderr=stderr,
        universal_newlines=True,
    )
    if result.returncode:
        return ""
    return result.stdout.strip()

def mach_command(arguments: List[str]) -> List[str]:
    command = ["./mach"] if os.name != "nt" else [sys.executable, "mach"]
    return [*command, *arguments]


def required_output(command: list[str], *, env=None) -> str:
    result = subprocess.run(
        command,
        check=False,
        stdout=subprocess.PIPE,
        universal_newlines=True,
        env=env,
    )
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, command)
    return result.stdout.strip()


def tool_command(*arguments: str) -> list[str]:
    return [sys.executable, str(REPOSITORY_ROOT / "mercury"), *arguments]
