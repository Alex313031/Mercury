#!/usr/bin/env python3

# Copyright (c) 2026 Alex313031 and gz83.

"""Validate and prepare Firefox localization data for Mercury releases."""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Optional

from ..firefox_build import git_revision
from ..release_config import FIREFOX_COMMIT, L10N_COMMIT


EXPECTED_L10N_REVISION = L10N_COMMIT
EXPECTED_FIREFOX_COMMIT = FIREFOX_COMMIT
MARKER_NAME = ".mercury-l10n.json"
MARKER_SCHEMA_VERSION = 11
SAFE_LOCALE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")

PRODUCT_ALIASES = {
    "ar": ("فَيَرفُكس",),
    "fa": ("فایرفاکس",),
    "kn": ("ಫೈರ್‌ಫಾಕ್ಸಿಗೆ", "ಫೈರ್ಫಾಕ್ಸ್‍", "ಫೈರ್‌ಫಾಕ್ಸ್", "ಫೈರ್ಫಾಕ್ಸ್"),
    "my": ("မီးမြေခွေး",),
    "ne-NP": ("फायरफक्स",),
    "sat": ("ᱯᱷᱟᱭᱨᱚᱯᱷᱠᱥ", "ᱯᱷᱟᱭᱨᱚ ᱯᱷᱠᱥ"),
    "si": ("ෆයර්ෆොක්ස්", "ෆයර්ෆොක්ස්", "ෆයර්ගෆොක්ස්"),
    "skr": ("فائر فاکس",),
    "ta": ("பயர்பாக்சால்", "பயர்பாக்ஸுக்கு", "ஃபயர்பாக்ஸ்", "பயர்பாக்ஸ்"),
}

PLATFORM_PREFIXES = {
    "linux": "linux",
    "macos": "macos",
    "windows": "win",
}

MOZILLA_PRODUCTS_RESOURCE = "browser/browser/preferences/moreFromMozilla.ftl"
MOZILLA_PRODUCTS_REFERENCE = "browser/preferences/moreFromMozilla.ftl"
MOZILLA_PRODUCT_TERMS = {
    "-vendor-short-name": "-more-from-mozilla-vendor-name",
    "-brand-product-name": "-more-from-mozilla-product-name",
}
MOZILLA_PRODUCT_TERM_PATTERN = re.compile(
    r"(?<![\w-])(?:-vendor-short-name|-brand-product-name)(?![\w-])"
)

FTL_MESSAGES = {
    (
        "browser/browser/aboutDialog.ftl",
        "browser/aboutDialog.ftl",
    ): ("mercury-about-project", "mercury-logo-copyright"),
    (
        "browser/browser/linuxDesktopEntry.ftl",
        "browser/linuxDesktopEntry.ftl",
    ): ("desktop-action-open-temp-profile",),
    (
        "browser/langpack-metadata.ftl",
        "langpack-metadata.ftl",
    ): ("mercury-langpack-description",),
}

UPSTREAM_TRADEMARK_KEY = "mercury-upstream-trademark"
ABOUT_RESOURCE = "browser/browser/aboutDialog.ftl"

PROPERTIES_MESSAGES = {
    (
        "browser/chrome/overrides/appstrings.properties",
        "chrome/overrides/appstrings.properties",
    ): (
        "fileNotFound",
        "unknownProtocolFound",
        "connectionFailure",
        "redirectLoop",
        "clientSocketMisconfiguration",
        "netOffline",
        "deniedPortAccess",
        "proxyResolveFailure",
        "proxyConnectFailure",
        "sslv3Used",
        "blockedByCORP",
        "networkProtocolError",
    ),
}

SORTED_PRODUCT_ALIASES = {
    locale: tuple(sorted(aliases, key=len, reverse=True))
    for locale, aliases in PRODUCT_ALIASES.items()
}

FTL_KEYS = frozenset(key for keys in FTL_MESSAGES.values() for key in keys)
PROPERTY_KEYS = frozenset(key for keys in PROPERTIES_MESSAGES.values() for key in keys)


def load_changesets(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8") as stream:
        changesets = json.load(stream)
    if (
        not isinstance(changesets, dict)
        or not changesets
        or any(
            not isinstance(locale, str)
            or SAFE_LOCALE.fullmatch(locale) is None
            or not isinstance(entry, dict)
            or not isinstance(entry.get("revision"), str)
            or not isinstance(entry.get("platforms"), list)
            or not all(
                isinstance(platform, str) for platform in entry["platforms"]
            )
            for locale, entry in changesets.items()
        )
    ):
        raise ValueError(f"Invalid localization changesets file: {path}")
    revisions = {entry.get("revision") for entry in changesets.values()}
    if revisions != {EXPECTED_L10N_REVISION}:
        raise ValueError(
            "Firefox localization revisions do not match Mercury's pinned "
            f"revision: {sorted(str(revision) for revision in revisions)}"
        )
    return changesets


def locales_for_platform(changesets: dict[str, dict], platform: str) -> list[str]:
    if platform == "all":
        return sorted(changesets)
    prefix = PLATFORM_PREFIXES[platform]
    return sorted(
        locale
        for locale, entry in changesets.items()
        if any(
            platform_name.startswith(prefix)
            for platform_name in entry.get("platforms", [])
        )
    )


def load_translations(path: Path) -> dict[str, dict]:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(catalog, dict) or catalog.get("schemaVersion") != 6
            or catalog.get("sourceLocale") != "en-US"):
        raise ValueError(f"Unsupported translation catalog: {path}")
    sources = catalog.get("sourceMessages")
    if (not isinstance(sources, dict)
            or set(sources) != {resource for resource, _reference in FTL_MESSAGES}
            or any(not isinstance(sources[resource], dict)
                   or set(sources[resource]) != set(keys)
                   or any(not isinstance(value, str) or not value.strip()
                          for value in sources[resource].values())
                   for (resource, _reference), keys in FTL_MESSAGES.items())):
        raise ValueError(f"Translation catalog English source messages are invalid: {path}")
    locales = catalog.get("locales")
    if not isinstance(locales, dict) or not locales:
        raise ValueError(f"Translation catalog locale map is invalid: {path}")
    for locale, entry in locales.items():
        if (not isinstance(locale, str) or SAFE_LOCALE.fullmatch(locale) is None
                or not isinstance(entry, dict)
                or set(entry) != {"messages", "reviewedMessages"}):
            raise ValueError(f"Translation catalog entry is invalid: {locale}")
        messages = entry["messages"]
        reviewed = entry["reviewedMessages"]
        if (not isinstance(messages, dict) or set(messages) != FTL_KEYS
                or any(not isinstance(value, str) or not value.strip()
                       or "ZXQ" in value for value in messages.values())):
            raise ValueError(f"Mercury messages must all be translated into {locale}")
        if not isinstance(reviewed, dict) or any(key not in FTL_KEYS for key in reviewed):
            raise ValueError(f"Invalid reviewed-message records: {locale}")
        for key, review in reviewed.items():
            if (not isinstance(review, dict)
                    or set(review) != {"reviewer", "reviewedAt", "sourceSha256", "translationSha256"}
                    or not isinstance(review["reviewer"], str) or not review["reviewer"].strip()
                    or not isinstance(review["reviewedAt"], str)):
                raise ValueError(f"Review needs a named reviewer and date: {locale}/{key}")
            try:
                date = datetime.date.fromisoformat(review["reviewedAt"])
            except ValueError as error:
                raise ValueError(f"Invalid review date: {locale}/{key}") from error
            if date.isoformat() != review["reviewedAt"] or date > datetime.date.today():
                raise ValueError(f"Review date must be YYYY-MM-DD and not in the future: {locale}/{key}")
            resource = next(path for (path, _ref), keys in FTL_MESSAGES.items() if key in keys)
            source = sources.get(resource, {}).get(key)
            if (not isinstance(source, str)
                    or review["sourceSha256"] != text_sha256(source)
                    or review["translationSha256"] != text_sha256(messages[key])):
                raise ValueError(f"Stale review for {locale}/{key}; clear it or obtain a new review")
        description = messages["mercury-langpack-description"]
        if ("Mercury" not in description or "firefox" in description.casefold()
                or any(char in description for char in "{}\n\r")
                or len(description) > 132):
            raise ValueError(f"Invalid Mercury language-pack description: {locale}")
    return locales


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def command_review_status(args: argparse.Namespace) -> int:
    translations = load_translations(args.translations)
    catalog = json.loads(args.translations.read_text(encoding="utf-8"))
    locales = sorted(set(args.locales or translations))
    unknown = set(locales) - set(translations)
    if unknown:
        raise ValueError("Unknown locales: " + ", ".join(sorted(unknown)))
    rows = []
    pending = 0
    for locale in locales:
        entry = translations[locale]
        for (resource, _reference), keys in FTL_MESSAGES.items():
            for key in keys:
                review = entry["reviewedMessages"].get(key, {})
                source = catalog["sourceMessages"][resource][key]
                value = entry["messages"][key]
                pending += not bool(review)
                rows.append((locale, resource, key, "reviewed" if review else "pending",
                             review.get("reviewer", ""), review.get("reviewedAt", ""),
                             text_sha256(source), text_sha256(value), source, value))
    if args.output:
        with args.output.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(("locale", "resource", "message", "status", "reviewer", "reviewed_at",
                             "source_sha256", "translation_sha256", "source", "translation"))
            writer.writerows(rows)
    print(f"Mercury message review: {len(rows) - pending}/{len(rows)} reviewed; {pending} pending.")
    if args.require_reviewed and pending:
        raise ValueError("Selected release locales still need named human review; drafting and parsing are not review")
    return 0


def validate_catalog_sources(path: Path, messages) -> None:
    expected = {}
    for resource, key, reference, finder in messages:
        if finder is find_ftl_message:
            expected.setdefault(resource, {})[key] = "".join(reference).rstrip("\n")
    actual = json.loads(path.read_text(encoding="utf-8")).get("sourceMessages")
    if actual != expected:
        raise ValueError(
            "Mercury English messages changed. Update the affected catalog translations "
            "and their sourceMessages, and clear their reviewedMessages until reviewed."
        )


def translation_metadata(translations: dict[str, dict], locales: list[str]):
    reviewed_messages = {
        locale: sorted(translations[locale]["reviewedMessages"])
        for locale in sorted(locales)
    }
    reviewed = [locale for locale in sorted(locales)
                if set(reviewed_messages[locale]) == FTL_KEYS]
    drafts = sorted(set(locales) - set(reviewed))
    return reviewed, drafts, reviewed_messages


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_records(records) -> str:
    digest = hashlib.sha256()
    for name, content in records:
        encoded_name = name.encode("utf-8")
        if isinstance(content, str):
            content = content.encode("utf-8")
        digest.update(len(encoded_name).to_bytes(8, "big"))
        digest.update(encoded_name)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def find_ftl_message(
    lines: list[str], key: str
) -> Optional[tuple[int, int]]:
    pattern = re.compile(rf"^{re.escape(key)}\s*=")
    matches = [index for index, line in enumerate(lines) if pattern.match(line)]
    if len(matches) > 1:
        raise ValueError(f"Duplicate Fluent message: {key}")
    if not matches:
        return None
    start = matches[0]
    end = start + 1
    while end < len(lines) and lines[end].startswith((" ", "\t")):
        end += 1
    return start, end


def property_continues(line: str) -> bool:
    content = line.rstrip("\r\n")
    trailing_backslashes = len(content) - len(content.rstrip("\\"))
    return trailing_backslashes % 2 == 1


def find_property(lines: list[str], key: str) -> Optional[tuple[int, int]]:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*[:=]")
    matches = [index for index, line in enumerate(lines) if pattern.match(line)]
    if len(matches) > 1:
        raise ValueError(f"Duplicate properties message: {key}")
    if not matches:
        return None
    start = matches[0]
    end = start + 1
    while end < len(lines) and property_continues(lines[end - 1]):
        end += 1
    return start, end


def extract_message(
    lines: list[str], path: Path, key: str, finder
) -> list[str]:
    span = finder(lines, key)
    if span is None:
        raise ValueError(f"Reference message {key} is missing from {path}")
    start, end = span
    message = lines[start:end]
    if any("firefox" in line.casefold() for line in message):
        raise ValueError(f"Reference message {key} still contains Firefox: {path}")
    return message


def replace_message(
    lines: list[str], replacement: list[str], span: Optional[tuple[int, int]]
) -> None:
    if span is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += "\n"
        lines.extend(replacement)
    else:
        start, end = span
        lines[start:end] = replacement


def replace_product_name(locale: str, message: list[str]) -> list[str]:
    rendered = []
    for line in message:
        line = re.sub("firefox", "Mercury", line, flags=re.IGNORECASE)
        for alias in SORTED_PRODUCT_ALIASES.get(locale, ()):
            line = line.replace(alias, "Mercury")
        rendered.append(line)
    return rendered



def format_ftl_message(key: str, value: str) -> list[str]:
    value_lines = value.splitlines()
    if not value_lines or not value_lines[0].strip():
        raise ValueError(f"Translation for {key} has an empty first line")
    lines = [f"{key} = {value_lines[0]}\n"]
    lines.extend(f"    {line}\n" for line in value_lines[1:])
    return lines


def validate_message(
    lines: list[str], path: Path, key: str, finder, locale: str, reference: list[str]
) -> None:
    span = finder(lines, key)
    if span is None:
        raise ValueError(f"Prepared message {key} is missing from {path}")
    start, end = span
    message = lines[start:end]
    if any("firefox" in line.casefold() for line in message):
        raise ValueError(f"Prepared message {key} still contains Firefox: {path}")
    for alias in PRODUCT_ALIASES.get(locale, ()):
        if any(alias in line for line in message):
            raise ValueError(
                f"Prepared message {key} still contains a localized Firefox "
                f"name: {path}"
            )
    if key == "mercury-about-project":
        text = "".join(message)
        overlays = re.findall(r'<label data-l10n-name="([\w-]+)">[^<]+</label>', text)
        if sorted(overlays) != [
            "community-creditsLink", "community-mozillaLink", "mercury-projectLink"
        ] or "{ -brand-short-name }" not in text:
            raise ValueError(f"Mercury project attribution has invalid links: {path}")
    if key == "mercury-logo-copyright" and any(
        name not in "".join(message) for name in ("Mercury", "Alex313031")
    ):
        raise ValueError(f"Mercury logo copyright attribution is missing: {path}")
    if finder is find_ftl_message:
        value = "".join(message).split("=", 1)[1]
        if key == "mercury-about-project":
            value = value.replace("{ -brand-short-name }", "")
        if "{" in value or "}" in value:
            raise ValueError(f"Unexpected Fluent expression in Mercury message {key}: {path}")
    if finder is find_property:
        expected_placeholders = "".join(reference).count("%S")
        actual_placeholders = "".join(message).count("%S")
        if actual_placeholders != expected_placeholders:
            raise ValueError(
                f"Prepared message {key} has {actual_placeholders} %S markers; "
                f"expected {expected_placeholders}: {path}"
            )


def reference_messages(reference_root: Path):
    messages = []
    for resources, finder in (
        (FTL_MESSAGES, find_ftl_message),
        (PROPERTIES_MESSAGES, find_property),
    ):
        for (workspace_path, reference_path), keys in resources.items():
            source = reference_root / reference_path
            lines = source.read_text(encoding="utf-8").splitlines(keepends=True)
            for key in keys:
                messages.append(
                    (
                        workspace_path,
                        key,
                        extract_message(lines, source, key, finder),
                        finder,
                    )
                )
    return messages


def reference_messages_sha256(messages) -> str:
    return sha256_records(
        (f"{path}\0{key}", "".join(message))
        for path, key, message, _finder in messages
    )


def controlled_resources_sha256(workspace: Path, locales: list[str]) -> str:
    relative_paths = sorted(
        {
            workspace_path
            for workspace_path, _reference_path in (
                *FTL_MESSAGES.keys(),
                *PROPERTIES_MESSAGES.keys(),
            )
        } | {MOZILLA_PRODUCTS_RESOURCE}
    )

    def records():
        for locale in sorted(locales):
            for relative_path in relative_paths:
                path = workspace / locale / relative_path
                if not path.is_file():
                    raise ValueError(
                        f"Controlled localization resource is missing: {path}"
                    )
                yield f"{locale}/{relative_path}", path.read_bytes()

    return sha256_records(records())


def upstream_reference_sha256(reference_root: Path) -> str:
    about = (reference_root / "browser/aboutDialog.ftl").read_text(
        encoding="utf-8"
    ).splitlines(keepends=True)
    span = find_ftl_message(about, UPSTREAM_TRADEMARK_KEY)
    if span is None:
        raise ValueError("The upstream trademark reference is missing")
    return sha256_records((
        (MOZILLA_PRODUCTS_REFERENCE, (reference_root / MOZILLA_PRODUCTS_REFERENCE).read_bytes()),
        (UPSTREAM_TRADEMARK_KEY, "".join(about[slice(*span)])),
    ))


def validate_fluent_resources(
    workspace: Path, firefox_root: Path, locales: list[str]
) -> None:
    dependencies = [
        firefox_root / "third_party/python" / name
        for name in ("fluent.syntax", "typing_extensions")
    ]
    for dependency in dependencies:
        if not dependency.is_dir():
            raise ValueError(
                f"Firefox's vendored Fluent dependency is missing: {dependency}"
            )
    original_path = sys.path[:]
    sys.path[:0] = [str(dependency) for dependency in dependencies]
    try:
        from fluent.syntax import FluentParser, ast as fluent_ast
    except ImportError as error:
        raise ValueError(
            f"Unable to load Firefox's vendored Fluent parser: {error}"
        ) from error
    finally:
        sys.path[:] = original_path

    parser = FluentParser()
    relative_paths = sorted({path for path, _reference in FTL_MESSAGES}
                            | {MOZILLA_PRODUCTS_RESOURCE})
    for locale in locales:
        for relative_path in relative_paths:
            path = workspace / locale / relative_path
            resource = parser.parse(path.read_text(encoding="utf-8"))
            if any(isinstance(entry, fluent_ast.Junk) for entry in resource.body):
                raise ValueError(f"Prepared Fluent resource is invalid: {path}")


def restore_upstream_attribution(
    workspace: Path, reference_root: Path, locales: list[str], fallbacks: dict
) -> None:
    reference = reference_root / MOZILLA_PRODUCTS_REFERENCE
    fallback = reference.read_text(encoding="utf-8").splitlines(keepends=True)
    about_reference = (reference_root / "browser/aboutDialog.ftl").read_text(
        encoding="utf-8"
    ).splitlines(keepends=True)
    for locale in locales:
        page = workspace / locale / MOZILLA_PRODUCTS_RESOURCE
        content = MOZILLA_PRODUCT_TERM_PATTERN.sub(
            lambda match: MOZILLA_PRODUCT_TERMS[match.group()],
            page.read_text(encoding="utf-8"),
        )
        lines = content.splitlines(keepends=True)
        branding = workspace / locale / "browser/branding/official/brand.ftl"
        brand_lines = branding.read_text(encoding="utf-8").splitlines(keepends=True)
        for original, scoped in MOZILLA_PRODUCT_TERMS.items():
            span = find_ftl_message(brand_lines, original)
            if span is not None:
                term = brand_lines[slice(*span)]
                term[0] = term[0].replace(original, scoped, 1)
            else:
                fallbacks[locale].append(f"{MOZILLA_PRODUCTS_RESOURCE}:{scoped}")
                span = find_ftl_message(fallback, scoped)
                if span is None:
                    raise ValueError(f"Mozilla product term {scoped} is missing: {reference}")
                term = fallback[slice(*span)]
            existing = find_ftl_message(lines, scoped)
            if existing is None:
                if lines and not lines[-1].endswith("\n"):
                    lines[-1] += "\n"
                if lines and lines[-1].strip():
                    lines.append("\n")
            replace_message(lines, term, existing)
        page.write_text("".join(lines), encoding="utf-8")
        span = find_ftl_message(brand_lines, "trademarkInfo")
        if span is None:
            fallbacks[locale].append(f"{ABOUT_RESOURCE}:{UPSTREAM_TRADEMARK_KEY}")
            span = find_ftl_message(about_reference, UPSTREAM_TRADEMARK_KEY)
            if span is None:
                raise ValueError("The upstream trademark reference is missing")
            trademark = about_reference[slice(*span)]
        else:
            trademark = brand_lines[slice(*span)]
            trademark[0] = trademark[0].replace("trademarkInfo", UPSTREAM_TRADEMARK_KEY, 1)
        if "{" in "".join(trademark):
            raise ValueError(f"Upstream trademark now needs scoped brand terms: {locale}")
        about = workspace / locale / ABOUT_RESOURCE
        lines = about.read_text(encoding="utf-8").splitlines(keepends=True)
        replace_message(lines, trademark, find_ftl_message(lines, UPSTREAM_TRADEMARK_KEY))
        about.write_text("".join(lines), encoding="utf-8")


def command_list(args: argparse.Namespace) -> int:
    changesets = load_changesets(args.changesets)
    locales = locales_for_platform(changesets, args.platform)
    if args.include_en_us:
        locales.insert(0, "en-US")
    print("\n".join(locales))
    return 0


def command_apply_translations(args: argparse.Namespace) -> int:
    validate_workspace_revision(args.workspace)
    if args.firefox_commit != EXPECTED_FIREFOX_COMMIT:
        raise ValueError(
            "Prepared Firefox checkout does not match Mercury's pinned commit: "
            f"{args.firefox_commit}"
        )
    changesets = load_changesets(args.changesets)
    supported_locales = locales_for_platform(changesets, "all")
    translations = load_translations(args.translations)
    if set(translations) != set(supported_locales):
        raise ValueError("Translation catalog does not exactly cover Firefox locales")
    reviewed_locales, draft_locales, reviewed_messages = translation_metadata(
        translations, supported_locales
    )

    missing_directories = [
        locale for locale in supported_locales if not (args.workspace / locale).is_dir()
    ]
    if missing_directories:
        raise ValueError(
            "Pinned localization checkout is missing supported locales: "
            + ", ".join(missing_directories)
        )

    messages = reference_messages(args.reference_root)
    validate_catalog_sources(args.translations, messages)
    references = {(path, key): reference for path, key, reference, _finder in messages}
    fallbacks = {locale: [] for locale in supported_locales}

    for locale in supported_locales:
        catalog_messages = translations[locale]["messages"]
        for (relative_path, _reference_path), keys in FTL_MESSAGES.items():
            target = args.workspace / locale / relative_path
            lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
            for key in keys:
                replacement = format_ftl_message(key, catalog_messages[key])
                replace_message(lines, replacement, find_ftl_message(lines, key))
            target.write_text("".join(lines), encoding="utf-8")

        for (relative_path, _reference_path), keys in PROPERTIES_MESSAGES.items():
            target = args.workspace / locale / relative_path
            lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
            for key in keys:
                span = find_property(lines, key)
                if span is None:
                    replacement = references[(relative_path, key)]
                    fallbacks[locale].append(f"{relative_path}:{key}")
                else:
                    replacement = replace_product_name(locale, lines[slice(*span)])
                replace_message(lines, replacement, span)
            target.write_text("".join(lines), encoding="utf-8")

    restore_upstream_attribution(
        args.workspace, args.reference_root, supported_locales, fallbacks
    )
    validate_fluent_resources(
        args.workspace, args.firefox_root, supported_locales
    )

    for locale in supported_locales:
        resource_lines = {}
        for relative_path, key, reference, finder in messages:
            path = args.workspace / locale / relative_path
            if relative_path not in resource_lines:
                resource_lines[relative_path] = path.read_text(
                    encoding="utf-8"
                ).splitlines(keepends=True)
            lines = resource_lines[relative_path]
            validate_message(
                lines,
                path,
                key,
                finder,
                locale,
                reference,
            )

    marker = {
        "schemaVersion": MARKER_SCHEMA_VERSION,
        "firefoxCommit": args.firefox_commit,
        "l10nRevision": EXPECTED_L10N_REVISION,
        "translationsSha256": sha256_file(args.translations),
        "generatorSha256": sha256_file(Path(__file__).resolve()),
        "referenceMessagesSha256": reference_messages_sha256(messages),
        "upstreamAttributionReferenceSha256": upstream_reference_sha256(args.reference_root),
        "controlledResourcesSha256": controlled_resources_sha256(
            args.workspace, supported_locales
        ),
        "supportedLocales": supported_locales,
        "reviewedLocales": reviewed_locales,
        "machineDraftLocales": draft_locales,
        "reviewedMessages": reviewed_messages,
        "upstreamFallbacks": {locale: sorted(keys) for locale, keys in fallbacks.items() if keys},
        "controlledMessages": [
            {"path": path, "key": key}
            for path, key, _replacement, _finder in messages
        ],
    }
    marker_path = args.workspace / MARKER_NAME
    marker_content = json.dumps(marker, ensure_ascii=False, indent=2) + "\n"
    marker_mode = (
        marker_path.stat().st_mode & 0o777
        if marker_path.is_file() and not marker_path.is_symlink()
        else 0o644
    )
    descriptor, staging_name = tempfile.mkstemp(
        prefix=f".{marker_path.name}.", dir=marker_path.parent
    )
    staging_path = Path(staging_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(marker_content)
            stream.flush()
            os.fsync(stream.fileno())
        staging_path.chmod(marker_mode)
        staging_path.replace(marker_path)
    finally:
        staging_path.unlink(missing_ok=True)
    print(
        f"Prepared {len(supported_locales)} external locales: "
        f"{len(reviewed_locales)} reviewed, {len(draft_locales)} "
        "using explicitly identified machine drafts."
    )
    print(
        "Mercury-owned messages: complete. Upstream fallbacks in adapted resources: "
        f"{sum(len(keys) for keys in fallbacks.values())} "
        "(recorded separately; not whole-browser coverage)."
    )
    return 0


def command_target_platform(args: argparse.Namespace) -> int:
    environment = json.loads(args.environment.read_text(encoding="utf-8"))
    if not isinstance(environment, dict) or not isinstance(
        environment.get("substs"), dict
    ):
        raise ValueError(f"Invalid Firefox build environment: {args.environment}")
    toolkit = environment["substs"].get("MOZ_WIDGET_TOOLKIT")
    platforms = {
        "cocoa": "macos",
        "gtk": "linux",
        "windows": "windows",
    }
    try:
        print(platforms[toolkit])
    except KeyError as error:
        raise ValueError(
            f"Unsupported or unconfigured Firefox widget toolkit: {toolkit!r}"
        ) from error
    return 0


def validate_workspace_revision(workspace: Path) -> str:
    revision = git_revision(workspace)
    if revision != EXPECTED_L10N_REVISION:
        raise ValueError(
            f'Localization HEAD is {revision}, expected {EXPECTED_L10N_REVISION}. '
            'Run mercury l10n prepare with a new workspace.'
        )
    return revision


def load_marker(
    workspace: Path,
    translations: Path,
    reference_root: Path,
    expected_locales: list[str],
) -> dict:
    validate_workspace_revision(workspace)
    marker_path = workspace / MARKER_NAME
    if not marker_path.is_file():
        raise ValueError(
            f"Mercury localization marker is missing: {marker_path}. "
            "Run mercury l10n prepare first."
        )
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    if not isinstance(marker, dict):
        raise ValueError(f"Localization marker is not an object: {marker_path}")
    if marker.get("schemaVersion") != MARKER_SCHEMA_VERSION:
        raise ValueError(f"Unsupported Mercury localization marker: {marker_path}")
    if marker.get("l10nRevision") != EXPECTED_L10N_REVISION:
        raise ValueError(f"Localization marker uses the wrong revision: {marker_path}")
    if marker.get("firefoxCommit") != EXPECTED_FIREFOX_COMMIT:
        raise ValueError(
            f"Localization marker uses the wrong Firefox commit: {marker_path}"
        )
    expected_digest = sha256_file(translations)
    if marker.get("translationsSha256") != expected_digest:
        raise ValueError(
            "Localization marker was prepared from a different translation "
            f"catalog: {marker_path}"
        )
    expected_generator = sha256_file(Path(__file__).resolve())
    if marker.get("generatorSha256") != expected_generator:
        raise ValueError(
            f"Localization marker was prepared by a different generator: {marker_path}"
        )
    messages = reference_messages(reference_root)
    validate_catalog_sources(translations, messages)
    expected_reference = reference_messages_sha256(messages)
    if marker.get("referenceMessagesSha256") != expected_reference:
        raise ValueError(
            "Localization marker was prepared from different patched en-US "
            f"messages: {marker_path}"
        )
    if marker.get("upstreamAttributionReferenceSha256") != upstream_reference_sha256(reference_root):
        raise ValueError(f"Upstream attribution reference has changed: {marker_path}")
    translations_by_locale = load_translations(translations)
    if set(translations_by_locale) != set(expected_locales):
        raise ValueError("Translation catalog does not cover the Firefox locale set")
    expected_reviewed, expected_drafts, expected_messages = translation_metadata(
        translations_by_locale, expected_locales
    )
    if (marker.get("supportedLocales") != expected_locales
            or marker.get("reviewedLocales") != expected_reviewed
            or marker.get("machineDraftLocales") != expected_drafts
            or marker.get("reviewedMessages") != expected_messages):
        raise ValueError(f"Localization marker review metadata is invalid: {marker_path}")
    fallbacks = marker.get("upstreamFallbacks")
    allowed = {f"{resource}:{key}" for (resource, _ref), keys in PROPERTIES_MESSAGES.items()
               for key in keys}
    allowed.update(f"{MOZILLA_PRODUCTS_RESOURCE}:{key}" for key in MOZILLA_PRODUCT_TERMS.values())
    allowed.add(f"{ABOUT_RESOURCE}:{UPSTREAM_TRADEMARK_KEY}")
    if (not isinstance(fallbacks, dict)
            or any(locale not in expected_locales or not isinstance(keys, list)
                   or any(not isinstance(key, str) or key not in allowed for key in keys)
                   or keys != sorted(set(keys)) for locale, keys in fallbacks.items())):
        raise ValueError(f"Invalid upstream fallback report: {marker_path}")
    expected_controlled_messages = [
        {"path": path, "key": key}
        for path, key, _replacement, _finder in messages
    ]
    if marker.get("controlledMessages") != expected_controlled_messages:
        raise ValueError(
            "Localization marker controlled-message metadata is invalid: "
            f"{marker_path}"
        )
    expected_resources = controlled_resources_sha256(workspace, expected_locales)
    if marker.get("controlledResourcesSha256") != expected_resources:
        raise ValueError(
            f"Controlled localization resources have changed: {marker_path}"
        )
    return marker


def command_validate_workspace(args: argparse.Namespace) -> int:
    changesets = load_changesets(args.changesets)
    locales = locales_for_platform(changesets, "all")
    load_marker(
        args.workspace,
        args.translations,
        args.reference_root,
        locales,
    )
    print(f"Validated localization workspace for {len(locales)} locales.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mercury l10n locales")
    subparsers = parser.add_subparsers(dest="command", required=True)

    review_parser = subparsers.add_parser("review-status")
    review_parser.add_argument("--translations", type=Path, required=True)
    review_parser.add_argument("--locales", nargs="+")
    review_parser.add_argument("--output", type=Path)
    review_parser.add_argument("--require-reviewed", action="store_true")
    review_parser.set_defaults(handler=command_review_status)

    list_parser = subparsers.add_parser("list")
    list_parser.add_argument("--changesets", type=Path, required=True)
    list_parser.add_argument(
        "--platform", choices=["all", *PLATFORM_PREFIXES], required=True
    )
    list_parser.add_argument("--include-en-us", action="store_true")
    list_parser.set_defaults(handler=command_list)

    translation_parser = subparsers.add_parser("apply-translations")
    translation_parser.add_argument("--changesets", type=Path, required=True)
    translation_parser.add_argument("--workspace", type=Path, required=True)
    translation_parser.add_argument("--reference-root", type=Path, required=True)
    translation_parser.add_argument("--firefox-root", type=Path, required=True)
    translation_parser.add_argument("--translations", type=Path, required=True)
    translation_parser.add_argument("--firefox-commit", required=True)
    translation_parser.set_defaults(handler=command_apply_translations)

    target_parser = subparsers.add_parser("target-platform")
    target_parser.add_argument("--environment", type=Path, required=True)
    target_parser.set_defaults(handler=command_target_platform)

    validation_parser = subparsers.add_parser("validate-workspace")
    validation_parser.add_argument("--changesets", type=Path, required=True)
    validation_parser.add_argument("--workspace", type=Path, required=True)
    validation_parser.add_argument("--translations", type=Path, required=True)
    validation_parser.add_argument("--reference-root", type=Path, required=True)
    validation_parser.set_defaults(handler=command_validate_workspace)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
