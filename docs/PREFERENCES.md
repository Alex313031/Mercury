# Mercury preferences and policies

This guide explains where Mercury's defaults come from, how to inspect their
behavior, and what to review when updating Firefox. The supported upstream
revision is pinned in [release.json](../release.json).

## Configuration sources

| Source | Responsibility |
| --- | --- |
| [Product defaults](../patches/firefox/mercury-default-preferences.patch) | Appends Mercury overrides to `browser/app/profile/firefox.js`. This is the complete list of preferences changed by this patch. |
| [Branding preferences](../browser/branding/mercury/pref/firefox-branding.js) | Welcome-page URLs, manual-update links, update timing defaults, and the initial DevTools paste-protection counter. |
| [Toolbar patch](../patches/firefox/mercury-customizable-ui.patch) | Default toolbar placements and selected layout migrations in `CustomizableUI`. |
| [Distribution policies](../app/distribution/policies.json) | Extension installation and search-engine removal through Firefox's enterprise-policy system. |
| [Build profiles](../mozconfigs/) and [product configuration](../patches/firefox/mercury-build-configuration.patch) | Compiled features and product flags, including updater, telemetry, add-on signing requirements, JXL, and Normandy. |
| [PGO training patch](../patches/firefox/mercury-profileserver-software-rendering.patch) | Sets `gfx.webrender.software=true` in the local PGO training profile. It does not set the shipped browser's rendering default or modify downloaded PGO profiles. |

The product-default patch currently contains **90 unique preference names**,
including one Linux-only GTK preference and seven Sync registrations. Branding
preferences and the other sources above are separate from this count. Keep the
patch as the authoritative list rather than maintaining another full copy of
upstream `firefox.js`.

## Product defaults

The main groups in the patch are:

- **Startup and UI:** restore the previous session by default
  (`browser.startup.page=3`), always show the bookmarks toolbar, adjust tab widths
  and session-undo limits, and disable selected default-browser prompts.
- **Independent branding:** bypass the Firefox browser terms notification and
  disable its Windows alternate-icon picker; see [BRANDING.md](BRANDING.md).
- **New Tab:** provide a default sites list and two shortcut rows, and disable
  the configured Stories, Highlights, sponsored-content, and Contile switches.
- **Privacy and services:** enable DNT and GPC signals; disable the listed
  telemetry, Normandy, discovery, and Mozilla-account promotion switches.
- **Rendering and media:** enable the JXL and Grid Lanes feature gates, EME,
  and forced hardware acceleration, subject to the conditions below.
- **Performance:** adjust initial-paint delays, cache sizes, connection limits,
  and speculative networking. These choices need workload-specific measurement.
- **Sync:** keep the seven listed preferences local. Setting
  `services.sync.prefs.sync.<name>=false` controls synchronization of that
  preference; it does not disable the feature named by `<name>` or Sync itself.

Toolbar placements are maintained by the toolbar patch. Mercury includes Home,
Developer Tools, and Unified Extensions in the default navigation toolbar and
omits selected spacers and buttons. Existing profiles can retain customized or
migrated layouts. Do not replace this with a fixed
`browser.uiCustomization.state` value: that would freeze a serialized layout
instead of using the current upstream layout and migration code.

## Distribution policies

The bundled policy file requests installation of uBlock Origin from a
version-specific AMO URL and removal of the search engines named `Bing`,
`Amazon.com`, and `eBay`. Check `about:policies` for the policies actually active
in a running browser and for any errors.

These local policies can produce the Settings message that the browser is
managed by an organization. The message alone does not imply remote management,
and an active policy does not necessarily lock a preference.

[extensions-lock.json](../app/distribution/extensions-lock.json) records the
extension URL and expected SHA-256. Setup validates its structure and agreement
with the policy URL list; it does **not** download or hash the XPI. See
[policy configuration and release inputs](PATCHES.md#policy-configuration-and-release-inputs)
when changing an extension version.

## Conditions and limits

- **Firefox browser terms:** `termsofuse.bypassNotification=true` bypasses the
  upstream terms-notification gate even with `MOZILLA_OFFICIAL=1`. It does not
  write an accepted version/date. Mercury supplies a separate [privacy notice](PRIVACY.md)
  linked from About and packaged with releases; the preference does not record
  consent to it. Terms for separately used Mozilla services still belong to them.
- **Windows icons:** `browser.shell.customIcon.enabled=false` hides the picker
  by default. The app-branding patch also removes its Firefox icon catalog and
  packaged previews; legacy executable resource IDs use the Mercury app icon.
  Existing OS icon caches may need a shortcut refresh after installing an update.
- **Add-on signatures:** `xpinstall.signatures.required=false` and
  `extensions.langpacks.signatures.required=false` are honored in normal use
  only when the build does not require signing. Mercury's mozconfigs clear
  `MOZ_REQUIRE_SIGNING`. Allowing unsigned add-ons weakens authenticity checks.
- **Language packs:** `extensions.getAddons.langpacks.url=""` disables discovery
  through Firefox's AMO language-pack endpoint.
  `app.update.langpack.enabled=false` disables special coordination of language
  packs with application updates, including the background-update check for
  installed language packs. Neither setting is a master switch for all add-on
  updates. Install and update Mercury language packs from the corresponding
  Mercury release; see [LOCALIZATION.md](LOCALIZATION.md).
- **Application updates:** Mercury's mozconfigs use `--disable-updater`.
  `app.update.auto=false` and the branding update preferences do not provide an
  update mechanism. Use Mercury release artifacts or the package manager that
  supplied the browser.
- **Telemetry:** `toolkit.telemetry.enabled` can be locked by upstream
  channel/build policy. Granular sender switches and build flags also matter.
  The listed settings do not establish that the browser makes no network
  requests.
- **Graphics:** `layers.acceleration.force-enabled=true` can bypass GPU/driver
  blocklisting and may reduce stability or rendering correctness.
- **JXL and EME:** `image.jxl.enabled=true` requires compiled JXL support;
  Mercury's mozconfigs use `--enable-jxl`. `media.eme.enabled=true` enables the
  EME preference and can allow DRM-module downloads, subject to platform and
  module availability.
- **CSS:** `layout.css.display-grid-lanes.enabled` is the current feature gate.
  It is not an alias for the removed masonry preference or its old CSS syntax.
- **Performance:** larger caches and higher connection limits can consume more
  memory and network resources. Disabling DNS prefetch, link prefetch, and
  speculative connections can increase navigation latency. None of these
  settings guarantees better performance for every workload.
- **Privacy signals:** DNT and GPC preferences send signals to sites; they do
  not guarantee that a site honors those signals.

## Inspecting a running browser

Product and branding preferences supply **default-branch values**. A profile's
user-branch values take precedence unless a preference is locked. Policies,
Autoconfig, extensions, and runtime initialization can also affect behavior.

1. Find the exact key in `about:config` and inspect its current value and
   modified/locked state. Resetting a modified preference restores the current
   application default, which can be Mercury's value rather than stock Firefox's.
   A key's presence in `about:config` does not prove that code still reads it.
2. Check `about:policies`, including **Active** and **Errors**, before treating a
   managed or unavailable setting as a preference-patch problem.
3. Compare a fresh profile with the affected existing profile. User values,
   profile `user.js` files, extensions, and toolbar migrations can explain a
   difference. See [DEBUGGING.md](DEBUGGING.md) for temporary-profile commands.
4. For graphics behavior, inspect the Graphics section of `about:support` as
   well as the preference. An enabled gate alone does not prove that a backend
   or hardware feature is actually in use.

## Maintaining defaults across Firefox upgrades

1. Use the exact Firefox revision pinned in `release.json`. Change the owning
   patch, overlay, policy, or mozconfig from the table above; follow
   [PATCHES.md](PATCHES.md) for patch and overlay maintenance.
2. Recount the product preference names and account for additions, removals,
   and replacements. Do not carry the current total forward as a requirement.
3. Inspect definitions **and runtime consumers** in the new upstream tree.
   Start with `browser/app/profile/firefox.js`,
   `modules/libpref/init/StaticPrefList.yaml`, and `modules/libpref/init/all.js`,
   then follow the owning implementation. A definition or test-only reference
   is insufficient evidence of an effective setting.
4. Account for dynamically registered names. Activity Stream supplies New Tab
   defaults in `browser/extensions/newtab/`; its `DefaultPrefs.init()` preserves
   an already registered application default. Sync uses a generic
   `services.sync.prefs.sync.*` branch consumer. A missing full-string match in
   one defaults file does not establish that a key is obsolete.
5. Compare upstream defaults, platform conditions, and compile-time flags.
   Drop obsolete or redundant overrides, and verify the meaning of replacement
   keys instead of assuming that a rename preserves behavior.
6. Run `./mercury setup --check` with the intended
   [build-profile flag](CLI.md#choose-a-build-profile). This checks preparation
   and patch applicability; it does not establish runtime preference behavior.
   After building, verify fresh and existing profiles on the relevant target
   platforms and measure the effects of performance changes.
