#!/usr/bin/env python3

"""Build Mercury in the configured Firefox checkout."""

# Copyright (c) 2026 Alex313031 and gz83.

import os
import subprocess
import sys
from pathlib import Path

from .common import mach_command, run
from .firefox_build import (
    BUILD_RECORD, BUILD_RECORD_SCHEMA, build_environment, build_inputs, command_environment, configured_checkout,
    read_build_id, require_base_locale, write_json,
)


HELP = """Build Mercury with Firefox's native build workflow.

Usage: ./mercury build

Set MOZ_MAKE_FLAGS="-j8" (or "-j 8") to request eight parallel jobs.
Mercury's mozconfigs read this variable for each mach invocation. Leave it
unset or empty to use Firefox's automatic parallelism. After updating Mercury,
rerun mercury setup with your chosen profile to refresh the installed mozconfig.
MERCURY_L10N_REPACK is reserved for localization subprocesses; unset it before
building the base browser so the selected profile's PGO policy is preserved.

Environment variables:
  MOZ_SRC_DIR     Firefox checkout prepared by mercury setup
  MOZ_MAKE_FLAGS  Job count and make flags imported by the Mercury mozconfig
  MERCURY_PGO_MODE  Linux/native Windows/macOS releases: official (default) or local
  MERCURY_LINUX_ROOT  Linux tool/PGO deployment prepared by mercury linux prepare
  MERCURY_NATIVE_ROOT  Official PGO prepared by mercury native prepare
"""


def build() -> None:
    if os.environ.get('MERCURY_L10N_REPACK'):
        raise ValueError(
            'MERCURY_L10N_REPACK is only for localization. Unset it before running mercury build.'
        )
    source_directory = configured_checkout()
    env = command_environment(source_directory)
    inputs = build_inputs(source_directory)
    environment = build_environment(source_directory, verbose=False)
    record = Path(environment['topobjdir']) / BUILD_RECORD
    record.unlink(missing_ok=True)
    print("Building Mercury...", flush=True)
    run(mach_command(["build", "-v"]), cwd=source_directory, env=env)
    if build_inputs(source_directory) != inputs:
        raise ValueError('Mercury inputs changed during compilation; no build record was issued.')
    environment = build_environment(source_directory)
    require_base_locale(environment)
    record = Path(environment['topobjdir']) / BUILD_RECORD
    build_id = read_build_id(Path(environment['topobjdir']))
    write_json(record, {'schemaVersion': BUILD_RECORD_SCHEMA, 'inputs': inputs, 'buildID': build_id})
    print("\nBuild completed and provenance recorded.")
    print("Run ./mercury package to generate installation packages.")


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
        build()
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
