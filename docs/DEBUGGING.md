# Debugging Mercury <img src="assets/bug.svg" width="28">

Use this guide for development launches, native debuggers, browser UI debugging,
and logs. Build commands and profile selection are in [CLI.md](CLI.md).

## Choose a build

Mercury provides these debug profiles, all with an AVX baseline and no PGO/LTO:

| Build route | Setup profile | Run and debug on |
| --- | --- | --- |
| Native Linux x86-64 | `--debug` | Linux |
| Native Windows x86-64 | `--win-debug` | Windows |
| Linux to Windows x86-64 | `--win-msvc-cross-debug` | Windows |

These profiles enable assertions and debug-oriented optimization. Use the
relevant release profile to investigate optimization or packaging problems.
There is no dedicated macOS or Linux ARM64 debug profile in the current matrix.

`mercury run` requires a matching completed `mercury build` record and invokes
`mach run` without extra arguments. It neither rebuilds the browser nor accepts
debugger/browser options. Cross-built Windows or macOS binaries must be run on
their target OS; `mercury run` does not provide emulation or remote debugging.
See [build records](BUILDING.md#build-records-and-input-changes).

## Development profiles and launch options

By default, desktop `mach run` uses the reusable profile at
`<object-directory>/tmp/profile-default`. This is separate from your usual
browser profile, but state can persist between launches. Use `--temp-profile`
for a fresh profile on each run.

For debugger controls and preferences, invoke mach from the prepared Firefox
checkout. Set `MOZ_SRC_DIR` to that checkout first:

```bash
cd "$MOZ_SRC_DIR"
./mach run --help
./mach run --temp-profile
./mach run --temp-profile --setpref network.http.http3.enable=false
```

The remaining mach examples also run from that directory against a completed
native build. On native Windows, replace `./mach` with `py -3 mach`.
Direct mach commands do not perform Mercury's build-record checks.

Mach options precede the standalone `--`; browser arguments follow it. For
example, open the Browser Console in a fresh development profile:

```bash
./mach run --temp-profile -- --jsconsole
```

| Browser argument | Purpose |
| --- | --- |
| `--new-instance` | Launch a separate instance instead of forwarding to a running browser |
| `--profile PATH` or `-P NAME` | Use an explicitly selected profile instead of mach's development profile |
| `--devtools` | Open page Developer Tools |
| `--jsconsole` | Open the Browser Console |
| `--purgecaches` | Invalidate startup and JavaScript caches |
| `--safe-mode` | Run in Troubleshoot Mode |
| `--headless` | Run without a GUI |

Use a dedicated development profile when specifying one explicitly. Mach's
`--setpref` cannot be combined with browser `--profile` or `-P`; use
`about:config` in that profile instead. Product defaults are documented in
[PREFERENCES.md](PREFERENCES.md). For the full browser parameter list, see
[Mozilla's command-line reference](https://source.firefox.dev/docs/browser/CommandLineParameters.html).

## Native code and browser UI

Use `./mach run --debug` for the default native debugger, or select an installed
debugger explicitly. For example, on Linux:

```bash
./mach run --temp-profile --debugger=gdb
```

`--debugger-args` passes options to the debugger. Launch debugging starts with
the parent process; content-process problems may require attaching to the
relevant child PID, available in `about:processes`. See
[Mozilla's GDB guide](https://source.firefox.dev/docs/contributing/debugging/debugging_firefox_with_gdb.html).

For Mercury's own browser UI and JavaScript, use the Browser Toolbox. This
example enables its required preferences only in a fresh development profile:

```bash
./mach run --temp-profile \
  --setpref devtools.chrome.enabled=true \
  --setpref devtools.debugger.remote-enabled=true -- --jsdebugger
```

Add `--wait-for-jsdebugger` after `--` alongside `--jsdebugger` to pause supported
startup paths until the debugger connects. Page Developer Tools inspect web
content; the [Browser Toolbox](https://source.firefox.dev/docs/devtools-user/browser_toolbox/index.html)
can inspect browser UI such as settings and onboarding pages.

## Gecko logging

Enable modules for one run using browser arguments:

```bash
./mach run --temp-profile -- --MOZ_LOG=timestamp,nsHttp:5 \
  --MOZ_LOG_FILE=/tmp/mercury-http
```

Replace `/tmp/mercury-http` with a writable path on the target OS. These arguments
override the corresponding environment variables. File output can produce
separate files with process IDs and a `.moz_log` suffix; do not expect just one
file at the exact supplied path. Without a file destination, Gecko logs to the
terminal (normally stderr). Sandboxed processes can be unable to write log
files; use terminal capture or `about:logging` with the Profiler when needed.
See [Gecko logging](https://source.firefox.dev/docs/xpcom/logging.html) for module
levels and output options. Review logs for URLs and other user data before sharing.

## Source changes and existing tests

After changing Mercury patches, overlays, or configuration, rerun the intended
`setup` profile and `mercury build` from the Mercury repository. Direct
`mach build` does not update Mercury's build record. Use a compatible native
build to run existing Firefox tests from the source checkout:

```bash
./mach test path/to/existing/test
./mach lint path/to/changed/source
```

Replace those paths with real files in the Firefox checkout. Use
`./mach test --help`, the selected test harness's help, or `./mach lint --help`
for available options. Add `--fix` to lint only when you want it to apply fixes.
