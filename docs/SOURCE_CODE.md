# Mercury source code and licences

Mercury is an independently modified browser. Mozilla, Firefox and the Firefox
logos remain their respective owners' marks. Changing the product name does not
transfer ownership of upstream code, artwork or translations.

The source for this release consists of the pinned Firefox source, the Mercury
source snapshot (including patches, overlays and build scripts), and, for
localized releases, the pinned localization source plus Mercury's translation
catalog. Additional downstream changes must also be included when distributing
a build that contains them.

Current upstream references:

- Firefox 162.0.2, `FIREFOX_162_0_2_RELEASE`:
  [240969af5975604545e2a230c17bcb3868808f45](https://github.com/mozilla-firefox/firefox/tree/240969af5975604545e2a230c17bcb3868808f45).
- Firefox localization:
  [516c7d88b23603c627933ff817d02b716846ff0c](https://github.com/mozilla-l10n/firefox-l10n/tree/516c7d88b23603c627933ff817d02b716846ff0c).
- Mercury source repository: <https://github.com/Alex313031/Mercury>.

Use the **exact Mercury revision and source archive identified alongside the
release you downloaded**, not an arbitrary current branch. Mercury's release
workflow publishes `SOURCE-RECORD.json` and the referenced Mercury source archive
with the binaries, keeps the pinned upstream sources accessible (or supplies
their archives), and identifies any additional downstream changes.

This record format is a Mercury release convention. [MPL 2.0, section 3.2](https://www.mozilla.org/en-US/MPL/2.0/)
requires making the covered source available and telling binary recipients how
to obtain it; it does not prescribe this JSON filename or a particular archive
format. Other distributors can use a different source-delivery format while
meeting the applicable licence requirements. A commit identifier or checksum
alone does not provide the corresponding source.

The `mercury source export OUTPUT_DIRECTORY` command creates the Mercury source
archive and record from a clean, committed checkout. It does not fetch Firefox
or localization sources, assert that an unrelated binary matches that commit,
or publish anything. Before release, match the archive to the actual build and
localization inputs. The archive excludes the private `mozconfigs/ga` credential
file; build with your own authorized credentials. SDKs, signing keys, profiles
and downloaded toolchains are not part of this source archive.

The source archive includes the command and build documentation. Obtain the
listed Firefox and localization revisions, prepare the applicable Mercury
profile with `mercury setup`, and use the documented build and localization
commands. The SFX and macOS asset source notes preserve their separate generation
history and resource-edit history.

Most Firefox-derived files and Mercury modifications use MPL 2.0. The packaged
`mercury-license.txt` contains the licence text. Third-party components retain
their own licences and notices: consult `about:license`, the source files and
the component licence files. This notice does not relicense every dependency
under MPL or remove upstream attribution.

If you cannot obtain the corresponding source, or a Mercury release is missing
the source record described above, contact the distributor through the release
page. For this repository use
<https://github.com/Alex313031/Mercury/issues>. Do not submit credentials or browser
profile data. Distributors remain responsible for making the corresponding
covered source available and telling recipients how to obtain it, as required
by the applicable licences; this notice alone does not discharge that duty.
