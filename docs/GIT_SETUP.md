# Firefox Git setup

This guide covers Firefox checkout requirements, revision selection, and source
cleanup. For the build workflow and profile commands, use [CLI.md](CLI.md).
Mercury requires a full Firefox Desktop build; artifact-build mode is disabled.

Examples use Bash from the Mercury repository root. On native Windows, use
`py -3 mercury` in PowerShell; see [command invocation](CLI.md#run-commands-and-get-help).

## Checkout requirements

Mercury and Firefox are separate repositories. `MOZ_SRC_DIR` selects the Firefox
work-tree root; it defaults to `$HOME/firefox` on Linux/macOS or
`C:\mozilla-source\firefox` on Windows. Set it before running Mercury if the
checkout is elsewhere:

```bash
export MOZ_SRC_DIR=/path/to/firefox
```

A normal checkout, linked Git worktree, or symlink to its root is supported.
Bare repositories and subdirectories such as `firefox/browser` are rejected.
`bootstrap` clones into a missing path; an existing directory must already be
a Git worktree. Host selection and first-time setup are covered in
[CLI.md](CLI.md#prepare-and-build-a-native-release).

`bootstrap` and all `source` commands require `origin` to match one of these
accepted URLs exactly:

- `https://github.com/mozilla-firefox/firefox.git`
- `https://github.com/mozilla-firefox/firefox`
- `git@github.com:mozilla-firefox/firefox.git`

Add a personal fork or mirror under a different remote name. These commands
manage Firefox only; they do not update the Mercury or localization repositories.

## Release pins and revision overrides

[`release.json`](../release.json) declares the Firefox version, release tag,
exact source commit, and a separate localization commit. For normal release
builds, leave `FIREFOX_REVISION` unset.

| Command | Selected revision | Fetches from origin | Cleans sources and active object directory | Runs host bootstrap |
| --- | --- | --- | --- | --- |
| `mercury bootstrap` | Release tag, or `FIREFOX_REVISION` | Yes | No | Yes |
| `mercury source sync` | Release tag, or `FIREFOX_REVISION` | Yes | Yes | Yes |
| `mercury source reset` | Current HEAD | No | Yes | No |
| `mercury source tip` | `origin/main`, or `origin/$FIREFOX_REVISION` | Yes | Yes | Yes |

`bootstrap`, `sync`, and `tip` use detached HEAD. `reset` keeps the current
commit and branch/detached state, but discards working-tree changes.

For `bootstrap` and `sync`, `FIREFOX_REVISION` may name a locally resolvable Git
revision after fetching. For `tip`, it must be a remote branch name such as
`main`, without the `origin/` prefix; a commit hash or tag is not a substitute.
`reset` ignores this variable.

When `sync` selects the configured release tag, it checks that the tag resolves
to the pinned commit before cleaning the checkout. `bootstrap` checks out the
selected revision without this commit comparison. In either case, `setup`
requires HEAD to match the exact pinned commit; an override does not bypass
that check. Porting to another release also requires updating the pins,
patches, and other version-dependent inputs described in [PATCHES.md](PATCHES.md).

## Cleanup scope

**`source reset`, `source sync`, and `source tip` discard tracked modifications
and untracked, non-ignored files in the Firefox checkout. They also remove the
configured object directory's build output. Save source work and artifacts
before running them.**

The commands use `git reset --hard`, `git clean -fd`, and `mach clobber objdir`.
Ignored files can remain, including Firefox's root `mozconfig`; other object
directories are not automatically clobbered. The wrappers do not run
`clobber python` or deliberately clear shared tool downloads and virtualenvs.
They do not clean the Mercury repository.

Rerunning `bootstrap` fetches and uses ordinary Git checkout behavior. It does
not force-reset changes or clobber output: compatible changes may remain, and
conflicting changes can stop the checkout. Use the table above to choose the
appropriate restoration command.

To return to the pinned release after saving any work you need:

```bash
unset FIREFOX_REVISION
./mercury source sync
```

In PowerShell:

```powershell
Remove-Item Env:FIREFOX_REVISION -ErrorAction SilentlyContinue
py -3 mercury source sync
```

Git restoration happens before clobber and bootstrap. A failure in either
later stage does not undo the Git changes. Inspect the checkout before retrying:

```bash
git -C "$MOZ_SRC_DIR" rev-parse HEAD
git -C "$MOZ_SRC_DIR" status --short --untracked-files=all
```

## Cross-profile maintenance

For an installed mozconfig that exactly matches a current Mercury Windows
MSVC or macOS cross profile, source maintenance clobbers through a temporary
configuration containing only its object-directory setting. It does not need
the cross compiler, SDK, or PGO environment. Custom or outdated configurations
use their normal mozconfig behavior and may still require those variables.

Bootstrap uses a temporary empty mozconfig. If `MOZBUILD_STATE_PATH` points
to the exported Mercury cross-tool installation, the wrapper removes that
setting from the bootstrap child. Source-maintenance children also use managed
Python settings to avoid optional native-package conflicts. These adjustments
do not rewrite the installed mozconfig or change the calling shell.

## Prepare and isolate build trees

After creating or restoring the pinned checkout, rerun `setup` with the intended
profile. It reapplies Mercury patches and overlays and replaces the mozconfig.
`setup --check` validates preparation inputs without applying them or selecting
a configuration. See [profile selection](CLI.md#choose-a-build-profile).

Changing CPU or platform profiles on the same Firefox version normally needs
only `setup`, not `source sync`. Use separate Firefox checkouts or worktrees for
concurrent builds: each needs its own source files, mozconfig, and object
directory. Linked worktrees share Git metadata and remotes.

Keep product changes in Mercury's patches or explicit overlays so they can be
reapplied. A custom commit in the Firefox build tree changes HEAD and fails the
pinned-commit check. Build-record requirements after input changes are covered
in [BUILDING.md](BUILDING.md#build-records-and-input-changes).
