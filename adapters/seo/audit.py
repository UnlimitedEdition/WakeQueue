"""Offline technical SEO snapshot checks for an explicit, bounded manifest."""
from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
import json
import re
import sys
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

MAX_INPUT = 4 * 1024 * 1024
MAX_JSON_DEPTH = 16
MAX_ROUTES = 128
MAX_URL_BYTES = 2_048
MAX_HTML = 128 * 1024
MAX_HTML_DEPTH = 128
MAX_HTML_TAGS = 20_000
MAX_ROBOTS = 64 * 1024
MAX_SITEMAP = 256 * 1024
MAX_XML_DEPTH = 16
MAX_XML_NODES = 4_096
MAX_SITEMAP_URLS = 500
MAX_EXPECTATIONS = 64
MAX_TEXT_BYTES = 512
MAX_DETAILS = 1_000
LANG = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,6}")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOST = re.compile(rf"{LABEL}(?:\.{LABEL})+")
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())
SUPPRESSED = frozenset("script style template noscript textarea iframe xmp noembed noframes svg math".split())
FOREIGN = frozenset(("svg", "math"))
HEAD_ELEMENTS = frozenset("title meta link base script style noscript template".split())
DIRECTIVES = frozenset(("index", "noindex", "follow", "nofollow", "all", "none"))
UNSUPPORTED_URL_CHARACTERS = frozenset(("<", ">", "{", "}", "|", "^", "`", '"', "'", "[", "]"))
NON_ROBOTS_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]")
FAIL_CODES = (
    "title_count", "title_empty", "description_count", "description_empty",
    "h1_count", "h1_empty", "lang_mismatch", "canonical_count",
    "canonical_unexpected", "canonical_origin_mismatch", "canonical_url_mismatch",
    "robots_meta_conflict", "public_noindex", "private_noindex_missing",
    "declared_text_missing", "declared_link_missing", "public_robots_disallowed",
    "robots_sitemap_missing", "robots_sitemap_unexpected",
    "sitemap_invalid_loc", "sitemap_noncanonical_origin", "sitemap_duplicate",
    "sitemap_private_route", "sitemap_noncanonical_route", "sitemap_public_missing",
)
UNKNOWN_CODES = (
    "snapshot_missing", "html_unsupported", "robots_meta_unsupported",
    "targeted_robots_meta_unsupported", "private_noindex_unconfirmed",
    "base_element_unsupported", "robots_missing", "robots_unsupported",
    "robots_path_unsupported", "sitemap_missing", "sitemap_unsupported",
    "sitemap_unclassified_route",
)
ISSUES = FAIL_CODES + UNKNOWN_CODES


class InputIssue(ValueError):
    """Program-owned input rejection code, never raw parser or content text."""


class UnsupportedSnapshot(ValueError):
    pass


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def text_bytes(value: Any, limit: int, code: str, *, allow_empty: bool = False) -> str:
    require(isinstance(value, str), code)
    try:
        length = len(value.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as exc:
        raise InputIssue(code) from exc
    require((allow_empty or length > 0) and length <= limit, code)
    return value


def object_fields(value: Any, keys: set[str]) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == keys, "invalid_manifest_fields")
    return value


def strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token.lstrip("-")) <= 20, "integer_literal_limit")
    return int(token)


def reject_constant(_: str) -> None:
    raise InputIssue("malformed_json")


def check_json_depth(text: str) -> None:
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            require(depth <= MAX_JSON_DEPTH, "json_depth_limit")
        elif char in "]}":
            depth -= 1
    # The JSON parser checks syntactic correctness separately.


def normalize_text(text: str) -> str:
    return " ".join(text.split())


def plain_url(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= MAX_URL_BYTES
        and all(33 <= ord(char) <= 126 for char in value)
        and "\\" not in value
        and "#" not in value
        and not any(char in UNSUPPORTED_URL_CHARACTERS for char in value)
        and re.search(r"%(?![0-9A-Fa-f]{2})", value) is None
    )


def valid_origin(value: Any) -> bool:
    if not plain_url(value) or not value.startswith("https://"):
        return False
    host = value[8:]
    return len(host) <= 253 and HOST.fullmatch(host) is not None


def site_url(value: Any, origin: str) -> bool:
    if not plain_url(value) or not value.startswith(origin + "/"):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    # This is exact declared URL syntax, not normalization or a fetch.
    return (
        parsed.scheme == "https"
        and "https://" + parsed.netloc == origin
        and parsed.path.startswith("/")
        and not any(segment in {".", ".."} for segment in parsed.path.split("/"))
    )


@dataclass(frozen=True)
class Route:
    ordinal: int
    url: str
    classification: str
    lang: str
    canonical: str | None
    server: str | None
    rendered: str | None
    required_text: tuple[str, ...]
    required_links: tuple[str, ...]


@dataclass(frozen=True)
class Manifest:
    origin: str
    sitemap_url: str
    robots: str | None
    sitemap: str | None
    routes: tuple[Route, ...]


def nullable_text(value: Any, limit: int, code: str) -> str | None:
    return None if value is None else text_bytes(value, limit, code, allow_empty=True)


def expectations(value: Any, *, links: bool, origin: str) -> tuple[str, ...]:
    require(isinstance(value, list) and len(value) <= MAX_EXPECTATIONS, "expectation_limit")
    result = []
    for item in value:
        if links:
            require(site_url(item, origin), "invalid_expected_link")
        else:
            item = normalize_text(text_bytes(item, MAX_TEXT_BYTES, "invalid_expected_text"))
            require(bool(item), "invalid_expected_text")
        require(item not in result, "duplicate_expectation")
        result.append(item)
    return tuple(result)


def parse_manifest(data: bytes) -> Manifest:
    require(isinstance(data, bytes) and len(data) <= MAX_INPUT, "input_size_limit")
    try:
        raw = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise InputIssue("invalid_utf8") from exc
    check_json_depth(raw)
    try:
        value = json.loads(
            raw, object_pairs_hook=strict_object,
            parse_int=bounded_integer, parse_constant=reject_constant,
        )
    except InputIssue:
        raise
    except (ValueError, RecursionError, OverflowError) as exc:
        raise InputIssue("malformed_json") from exc
    fields = object_fields(value, {
        "schema_version", "canonical_origin", "sitemap_url", "robots_txt", "sitemap_xml", "routes"
    })
    require(type(fields["schema_version"]) is int, "invalid_schema_version")
    require(fields["schema_version"] == 1, "unsupported_schema_version")
    origin = fields["canonical_origin"]
    require(valid_origin(origin), "invalid_canonical_origin")
    sitemap_url = fields["sitemap_url"]
    require(site_url(sitemap_url, origin), "invalid_sitemap_url")
    robots = nullable_text(fields["robots_txt"], MAX_ROBOTS, "invalid_robots_snapshot")
    sitemap = nullable_text(fields["sitemap_xml"], MAX_SITEMAP, "invalid_sitemap_snapshot")
    items = fields["routes"]
    require(isinstance(items, list) and 1 <= len(items) <= MAX_ROUTES, "route_count_limit")
    routes = []
    seen = set()
    for ordinal, item in enumerate(items, 1):
        route = object_fields(item, {
            "url", "classification", "lang", "canonical_url", "server_html", "rendered_html",
            "required_text", "required_links"
        })
        url = route["url"]
        require(site_url(url, origin), "invalid_route_url")
        require(url not in seen, "duplicate_route")
        seen.add(url)
        classification = route["classification"]
        require(classification in ("public", "private"), "invalid_route_classification")
        lang = route["lang"]
        require(isinstance(lang, str) and LANG.fullmatch(lang) is not None, "invalid_expected_lang")
        canonical = route["canonical_url"]
        require(canonical is None or site_url(canonical, origin), "invalid_expected_canonical")
        require(classification != "public" or canonical is not None, "public_canonical_required")
        routes.append(Route(
            ordinal, url, classification, lang.lower(), canonical,
            nullable_text(route["server_html"], MAX_HTML, "invalid_server_snapshot"),
            nullable_text(route["rendered_html"], MAX_HTML, "invalid_rendered_snapshot"),
            expectations(route["required_text"], links=False, origin=origin),
            expectations(route["required_links"], links=True, origin=origin),
        ))
    by_url = {route.url: route for route in routes}
    for route in routes:
        if route.classification == "public":
            destination = by_url.get(route.canonical)
            require(destination is not None and destination.classification == "public"
                    and destination.canonical == destination.url, "invalid_public_canonical_target")
    return Manifest(origin, sitemap_url, robots, sitemap, tuple(routes))


class Snapshot(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.tag_count = 0
        self.html_count = self.head_count = self.body_count = 0
        self.lang: str | None = None
        self.titles: list[list[str]] = []
        self.descriptions: list[str | None] = []
        self.headings: list[list[str]] = []
        self.canonicals: list[str | None] = []
        self.robots: list[str | None] = []
        self.targeted = False
        self.has_base = False
        self.body_text: list[str] = []
        self.raw_links: list[str] = []

    def excluded(self) -> bool:
        return any(tag in SUPPRESSED for tag in self.stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tag_count += 1
        if tag == "plaintext":
            # Its remainder consumes the document in the HTML parser; this
            # structural subset cannot safely reconstruct that behavior.
            raise UnsupportedSnapshot()
        if self.tag_count > MAX_HTML_TAGS or len(self.stack) >= MAX_HTML_DEPTH:
            raise UnsupportedSnapshot()
        fields = dict(attrs)
        if len(fields) != len(attrs):
            raise UnsupportedSnapshot()
        if "title" in self.stack:
            raise UnsupportedSnapshot()
        suppressed = self.excluded()
        parent = self.stack[-1] if self.stack else None
        if tag == "html":
            if parent is not None or self.html_count:
                raise UnsupportedSnapshot()
            self.html_count += 1
            self.lang = fields.get("lang")
        elif tag == "head":
            if parent != "html" or self.head_count or self.body_count:
                raise UnsupportedSnapshot()
            self.head_count += 1
        elif tag == "body":
            if parent != "html" or self.body_count or not self.head_count:
                raise UnsupportedSnapshot()
            self.body_count += 1
        elif not self.stack or parent == "html":
            raise UnsupportedSnapshot()
        elif parent == "head" and tag not in HEAD_ELEMENTS:
            # Browser error recovery could relocate arbitrary body elements.
            # This parser does not attempt to reconstruct that DOM.
            raise UnsupportedSnapshot()

        if not suppressed and tag not in SUPPRESSED:
            in_head = "head" in self.stack
            in_body = "body" in self.stack
            if tag == "title":
                if not in_head:
                    raise UnsupportedSnapshot()
                self.titles.append([])
            if tag == "meta":
                name = (fields.get("name") or "").strip().lower()
                if name in ("description", "robots") or is_targeted(name):
                    if not in_head:
                        raise UnsupportedSnapshot()
                    if name == "description":
                        self.descriptions.append(fields.get("content"))
                    elif name == "robots":
                        self.robots.append(fields.get("content"))
                    else:
                        self.targeted = True
            if tag == "link" and "canonical" in (fields.get("rel") or "").lower().split():
                if not in_head:
                    raise UnsupportedSnapshot()
                self.canonicals.append(fields.get("href"))
            if tag == "base":
                self.has_base = True
            if tag == "h1" and in_body:
                if "h1" in self.stack:
                    raise UnsupportedSnapshot()
                self.headings.append([])
            if tag == "a" and in_body and isinstance(fields.get("href"), str):
                self.raw_links.append(fields["href"])

        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        foreign = tag in FOREIGN or any(ancestor in FOREIGN for ancestor in self.stack)
        if tag not in VOID_TAGS and not foreign:
            # Non-void self-closing HTML requires browser error recovery.
            raise UnsupportedSnapshot()
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            # A self-closing SVG/MathML element is excluded from the structural
            # text/link projection just like its containing foreign subtree.
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            raise UnsupportedSnapshot()
        self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self.excluded():
            return
        if "title" in self.stack:
            self.titles[-1].append(data)
        if "body" in self.stack:
            self.body_text.append(data)
            if "h1" in self.stack:
                self.headings[-1].append(data)
        elif data.strip() and (not self.stack or self.stack[-1] in {"html", "head"}):
            raise UnsupportedSnapshot()

    def handle_decl(self, decl: str) -> None:
        if normalize_text(decl).lower() != "doctype html":
            raise UnsupportedSnapshot()

    def handle_pi(self, data: str) -> None:
        raise UnsupportedSnapshot()

    def unknown_decl(self, data: str) -> None:
        raise UnsupportedSnapshot()

    def finish(self, source: str) -> None:
        self.feed(source)
        self.close()
        if self.stack or (self.html_count, self.head_count, self.body_count) != (1, 1, 1):
            raise UnsupportedSnapshot()


def is_targeted(name: str) -> bool:
    return name.startswith("googlebot") or name in {
        "bingbot", "slurp", "duckduckbot", "yandex", "yandexbot", "baiduspider"
    }


class Findings:
    def __init__(self):
        self.counts = dict.fromkeys(ISSUES, 0)
        self.details = []

    def add(self, code: str, phase: str, route: int | None = None, check: int | None = None) -> None:
        self.counts[code] += 1
        if len(self.details) < MAX_DETAILS:
            row = {"code": code, "phase": phase}
            if route is not None:
                row["route"] = route
            if check is not None:
                row["check"] = check
            self.details.append(row)


def snapshot_audit(findings: Findings, manifest: Manifest, route: Route, phase: str, source: str | None) -> bool:
    def add(code: str, check: int | None = None) -> None:
        findings.add(code, phase, route.ordinal, check)

    if source is None:
        add("snapshot_missing")
        return False
    page = Snapshot()
    try:
        page.finish(source)
    except (UnsupportedSnapshot, ValueError, RecursionError, AssertionError):
        add("html_unsupported")
        return False

    if len(page.titles) != 1:
        add("title_count")
    elif not normalize_text("".join(page.titles[0])):
        add("title_empty")
    if len(page.descriptions) != 1:
        add("description_count")
    elif not normalize_text(page.descriptions[0] or ""):
        add("description_empty")
    if len(page.headings) != 1:
        add("h1_count")
    elif not normalize_text(" ".join(page.headings[0])):
        add("h1_empty")
    if (page.lang or "").lower() != route.lang:
        add("lang_mismatch")
    if route.canonical is None:
        if page.canonicals:
            add("canonical_unexpected")
    elif len(page.canonicals) != 1:
        add("canonical_count")
    elif not site_url(page.canonicals[0], manifest.origin):
        add("canonical_origin_mismatch")
    elif page.canonicals[0] != route.canonical:
        add("canonical_url_mismatch")

    tokens = set()
    unsupported = False
    for meta in page.robots:
        if not isinstance(meta, str) or not meta.strip():
            unsupported = True
            continue
        # Support only standalone comma-delimited tokens. In particular,
        # a parameter value such as "max-snippet: noindex" is not a
        # separate global noindex directive.
        for token in (item.strip().lower() for item in meta.split(",")):
            if token not in DIRECTIVES:
                unsupported = True
            else:
                tokens.add(token)
    if unsupported:
        add("robots_meta_unsupported")
    if page.targeted:
        add("targeted_robots_meta_unsupported")
    noindex = bool(tokens & {"noindex", "none"})
    index = bool(tokens & {"index", "all"})
    if noindex and index:
        add("robots_meta_conflict")
    if route.classification == "public" and noindex:
        add("public_noindex")
    if route.classification == "private" and not noindex:
        add("private_noindex_unconfirmed" if unsupported else "private_noindex_missing")

    body = normalize_text(" ".join(page.body_text))
    for index_number, expected in enumerate(route.required_text, 1):
        if expected not in body:
            add("declared_text_missing", index_number)
    if page.has_base and route.required_links:
        add("base_element_unsupported")
    else:
        links = set()
        for href in page.raw_links:
            try:
                resolved = urljoin(route.url, href)
            except ValueError:
                continue
            if site_url(resolved, manifest.origin):
                links.add(resolved)
        for index_number, expected in enumerate(route.required_links, 1):
            if expected not in links:
                add("declared_link_missing", index_number)
    return True


def robots_audit(findings: Findings, manifest: Manifest) -> None:
    if manifest.robots is None:
        findings.add("robots_missing", "robots")
        return
    rules: list[tuple[str, bool]] = []
    sitemaps = []
    group = False
    supported = True
    if NON_ROBOTS_CONTROL.search(manifest.robots):
        findings.add("robots_unsupported", "robots")
        return
    # splitlines() also treats non-RFC Unicode separators as line endings.
    # The supported projection has CR/LF/CRLF only.
    for line in re.split(r"\r\n|\r|\n", manifest.robots):
        line = line.split("#", 1)[0].strip(" \t")
        if not line:
            continue
        field, separator, value = line.partition(":")
        field = field.strip(" \t").lower()
        value = value.strip(" \t")
        if not separator:
            supported = False
        elif field == "sitemap":
            sitemaps.append(value)
        elif field == "user-agent":
            if group or value != "*":
                supported = False
            group = True
        elif field in {"allow", "disallow"}:
            if not group:
                supported = False
            elif not value:
                continue
            elif (
                not value.startswith("/") or any(c in value for c in "*$%?\\")
                or any(not 33 <= ord(c) <= 126 for c in value)
            ):
                supported = False
            else:
                rules.append((value, field == "allow"))
        else:
            supported = False
    if not supported:
        findings.add("robots_unsupported", "robots")
        return
    if manifest.sitemap_url not in sitemaps:
        findings.add("robots_sitemap_missing", "robots")
    if any(value != manifest.sitemap_url for value in sitemaps):
        findings.add("robots_sitemap_unexpected", "robots")
    for route in manifest.routes:
        if route.classification != "public":
            continue
        parts = urlsplit(route.url)
        target = parts.path + ("?" + parts.query if parts.query else "")
        if rules and ("%" in target or "?" in target):
            findings.add("robots_path_unsupported", "robots", route.ordinal)
            continue
        matching = [(len(prefix), allow) for prefix, allow in rules if target.startswith(prefix)]
        if matching and not max(matching)[1]:
            findings.add("public_robots_disallowed", "robots", route.ordinal)


def sitemap_locations(source: str) -> list[str]:
    # ElementTree never fetches resources here. Reject DTD/entity declarations
    # before parsing even if they would otherwise be expanded locally.
    # The manifest carries decoded Unicode text, always converted to UTF-8.
    # NUL-interleaved text can otherwise be autodetected as UTF-16 by XML
    # parsers and bypass a Unicode DTD-declaration prefilter.
    if "\x00" in source or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", source, re.IGNORECASE):
        raise UnsupportedSnapshot()
    declaration = re.match(r"\A\ufeff?<\?xml(?=\s)(.*?)\?>", source, re.IGNORECASE | re.DOTALL)
    if declaration and re.search(r"\bencoding\b", declaration.group(1), re.IGNORECASE):
        encodings = re.findall(r"\bencoding\s*=\s*(['\"])([^'\"]+)\1", declaration.group(1), re.IGNORECASE)
        if len(encodings) != 1 or encodings[0][1].lower() != "utf-8":
            raise UnsupportedSnapshot()
    depth = nodes = 0
    root = None
    try:
        for event, element in ET.iterparse(BytesIO(source.encode("utf-8")), events=("start", "end")):
            if event == "start":
                nodes += 1
                depth += 1
                if root is None:
                    root = element
                if nodes > MAX_XML_NODES or depth > MAX_XML_DEPTH:
                    raise UnsupportedSnapshot()
            else:
                depth -= 1
    except (ET.ParseError, ValueError, RecursionError, UnicodeError) as exc:
        raise UnsupportedSnapshot() from exc
    if root is None or root.tag != SITEMAP_NS + "urlset" or root.attrib or len(root) > MAX_SITEMAP_URLS:
        raise UnsupportedSnapshot()
    if (root.text or "").strip():
        raise UnsupportedSnapshot()
    locations = []
    permitted = {SITEMAP_NS + name for name in ("loc", "lastmod", "changefreq", "priority")}
    for child in root:
        if child.tag != SITEMAP_NS + "url" or child.attrib or (child.text or "").strip() or (child.tail or "").strip():
            raise UnsupportedSnapshot()
        if any(item.tag not in permitted or item.attrib or len(item) or (item.tail or "").strip() for item in child):
            raise UnsupportedSnapshot()
        locs = [item for item in child if item.tag == SITEMAP_NS + "loc"]
        if len(locs) != 1:
            raise UnsupportedSnapshot()
        locations.append((locs[0].text or "").strip())
    return locations


def sitemap_audit(findings: Findings, manifest: Manifest) -> None:
    if manifest.sitemap is None:
        findings.add("sitemap_missing", "sitemap")
        return
    try:
        locations = sitemap_locations(manifest.sitemap)
    except UnsupportedSnapshot:
        findings.add("sitemap_unsupported", "sitemap")
        return
    by_url = {route.url: route for route in manifest.routes}
    seen = set()
    for location in locations:
        route = by_url.get(location)
        ordinal = route.ordinal if route is not None else None
        if location in seen:
            findings.add("sitemap_duplicate", "sitemap", ordinal)
        seen.add(location)
        if not plain_url(location):
            findings.add("sitemap_invalid_loc", "sitemap")
        elif not site_url(location, manifest.origin):
            findings.add("sitemap_noncanonical_origin", "sitemap")
        elif route is None:
            findings.add("sitemap_unclassified_route", "sitemap")
        elif route.classification == "private":
            findings.add("sitemap_private_route", "sitemap", ordinal)
        elif route.canonical != route.url:
            findings.add("sitemap_noncanonical_route", "sitemap", ordinal)
    for route in manifest.routes:
        if route.classification == "public" and route.canonical == route.url and route.url not in seen:
            findings.add("sitemap_public_missing", "sitemap", route.ordinal)


def invalid_report(code: str) -> dict[str, Any]:
    return {
        "schema_version": 1, "report_type": "technical_seo_snapshot",
        "evaluation": "unsupported_input" if code == "unsupported_schema_version" else "invalid_input",
        "verdict": "indeterminate", "reason_code": code,
    }


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        manifest = parse_manifest(data)
    except InputIssue as exc:
        return invalid_report(str(exc))

    findings = Findings()
    summaries = []
    for route in manifest.routes:
        server_parsed = snapshot_audit(findings, manifest, route, "server", route.server)
        rendered_parsed = snapshot_audit(findings, manifest, route, "rendered", route.rendered)
        summaries.append({
            "route": route.ordinal, "classification": route.classification,
            "server_snapshot_parsed": server_parsed, "rendered_snapshot_parsed": rendered_parsed,
            "declared_text_checks": len(route.required_text),
            "declared_link_checks": len(route.required_links),
        })
    robots_audit(findings, manifest)
    sitemap_audit(findings, manifest)
    failure = any(findings.counts[code] for code in FAIL_CODES)
    unknown = any(findings.counts[code] for code in UNKNOWN_CODES)
    return {
        "schema_version": 1, "report_type": "technical_seo_snapshot",
        "evaluation": "partial" if unknown else "complete",
        "verdict": "fail" if failure else "indeterminate" if unknown else "pass",
        "route_count": len(manifest.routes),
        "public_count": sum(route.classification == "public" for route in manifest.routes),
        "private_count": sum(route.classification == "private" for route in manifest.routes),
        "route_summaries": summaries, "counts": findings.counts, "findings": findings.details,
        "findings_omitted": sum(findings.counts.values()) - len(findings.details),
    }


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B audit.py < local-manifest.json")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = evaluate(sys.stdin.buffer.read(MAX_INPUT + 1))
    except OSError:
        report = invalid_report("input_read_error")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
    return 1 if report["evaluation"] in {"invalid_input", "unsupported_input"} else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
