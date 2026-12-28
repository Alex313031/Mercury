# Mercury branding and attribution

Mercury is an independent browser maintained by Alex313031, gz83 and contributors.
It uses open-source code from Mozilla's Firefox browser and other projects. It is
not affiliated with, sponsored or endorsed by Mozilla.

Mozilla, Firefox and the Firefox logo are trademarks of Mozilla.org in the U.S.
and other countries. This guide records the project's branding boundaries; it is
not permission to use someone else's marks or a legal clearance for a release.

## Product identity and upstream attribution

Use Mercury's name and artwork wherever an element identifies this browser:
application and installer icons, shortcuts, loading screens, About pages, and
the local browser runtime in developer tools.

Keep copyright and license notices, `about:license`, upstream contributor credits,
and accurate explanations of the project's source. The MPL's source-code license
does not grant general rights to Mozilla's trademarks. Distributing binaries also
requires meeting the applicable source-availability and notice obligations; retain
the pinned upstream revision, Mercury revision, patches, and build inputs so the
corresponding covered source can be provided to recipients.

External services keep their actual identities. For example, **More from Mozilla**
links to Mozilla products, and remote debugging can identify an actual Firefox
runtime. Do not rename those products to Mercury or imply that Mercury's
maintainers operate them. Compatibility strings such as the Firefox user agent,
XPCOM identifiers, namespaces, and service domains are not product-title fields;
do not replace them globally.

## Implemented presentation

- The About dialog identifies the independent Mercury project, links to its
  repository, credits Mozilla's upstream code separately, and shows a trademark
  attribution copied from each locale's upstream translation. Mercury's logo
  copyright is a separate notice. It keeps the license link and links to Mercury's
  own privacy notice. Mozilla fundraising/referrals and Firefox browser terms/
  privacy destinations are omitted from this product's About dialog.
- The About section in Settings uses Mercury's icon and project issue tracker.
  It does not offer the Firefox newsletter as a Mercury newsletter. Language
  and appearance sections also use the Mercury product icon.
- The existing onboarding and local `about:debugging` patches use Mercury artwork.
  Real Mozilla product promotions retain their own identities and destinations.
- Windows does not offer Firefox's alternate-icon collection. Its catalog and
  packaged previews are removed. Published resource IDs remain present in the
  executable, pointing to Mercury's app icon so existing shortcuts do not depend
  on removed IDs. No new artwork or generated icon binaries are required.
- `termsofuse.bypassNotification=true` bypasses the upstream browser-terms prompt
  gate, including builds with `MOZILLA_OFFICIAL=1`. It does not record consent for
  the user. That build flag controls upstream build behavior, not project ownership.
  This does not replace the separate terms of any external service a user chooses.

All 103 external locales supply an explicit About statement in their target
language. No About statement uses English fallback. Review status comes from
the catalog's per-message records and the `l10n locales review-status` command;
translated text alone does not establish review. Complete review before freezing
the release catalog. See [LOCALIZATION.md](LOCALIZATION.md) for the workflow,
generation metadata, and when a new localization workspace is required.

The maintainer confirmed that Mercury operates no data-collection service of its
own. [PRIVACY.md](PRIVACY.md) describes the configured third-party connections
and public Issues contact, with a copy included in applications and XPIs.
[SOURCE_CODE.md](SOURCE_CODE.md) gives recipients source and licence instructions;
release source records must identify the actual distributed code. These notices
are currently English. Unchanged upstream UI labels keep their upstream translations.

Both checked-in Windows SFX binaries now retain `LegalCopyright=Mozilla`, as do
the editable resource patch and rebuild workflow. Their publisher/product fields
still identify Mercury. [The SFX provenance notes](../other-licenses/7zstub/firefox/README.mercury)
record the current hashes, compiler-build history and subsequent resource edits.

## Release review

After applying setup and building new packages, check Windows, Linux, and macOS
as applicable. Inspect the application, installer, shortcut and document icons;
first launch; Settings; About; private browsing; and local developer tools.
Use both fresh and existing profiles, since stored preferences and OS icon caches
can preserve older presentation. Check the new About text for wrapping, keyboard
access and screen-reader descriptions across translated locales, including
right-to-left scripts and languages with long text. Native-speaker review must
check the attribution and the negation of affiliation, sponsorship and endorsement;
Fluent parsing alone does not establish translation quality. No visual or runtime
result is implied by a patch-application check.

Regenerate language packs from a newly prepared localization workspace and inspect
their Mercury review and upstream-fallback metadata.
Language-pack descriptions are localized Mercury messages; names identify Mercury
and the native language. The manifest identifies Mercury's maintainers as publisher;
the XPI separately retains upstream translation-author credits and their original
metadata license header in `browser/mercury-langpack-metadata.ftl`.
Verify that external-product cards retain correct
names, links and attribution. Remote content and future upstream changes can add
new branding surfaces, so repeat this review when upgrading Firefox.

For the governing policies, consult Mozilla's [trademark guidelines](https://www.mozilla.org/en-US/foundation/trademarks/policy/),
[distribution policy](https://www.mozilla.org/en-US/foundation/trademarks/distribution-policy/),
[trademarks list](https://www.mozilla.org/en-US/foundation/trademarks/list/),
and [MPL 2.0](https://www.mozilla.org/en-US/MPL/2.0/).
