"""Synthetic and in-memory tests of the narrow, offline snapshot contract."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import audit

ORIGIN = "https://demo.invalid"


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def document():
    return json.loads((ROOT / "fixtures" / "valid.json").read_text())


def evaluate(value):
    return audit.evaluate(encode(value))


def active_counts(result):
    return {key: value for key, value in result["counts"].items() if value}


class Fixtures(unittest.TestCase):
    def run_fixture(self, name):
        return audit.evaluate((ROOT / "fixtures" / name).read_bytes())

    def test_known_valid_snapshots_and_private_not_in_sitemap(self):
        result = self.run_fixture("valid.json")
        self.assertEqual((result["evaluation"], result["verdict"]), ("complete", "pass"))
        self.assertEqual(active_counts(result), {})
        self.assertEqual((result["route_count"], result["public_count"], result["private_count"]), (3, 2, 1))
        self.assertTrue(all(row["server_snapshot_parsed"] and row["rendered_snapshot_parsed"] for row in result["route_summaries"]))

    def test_known_defects_exact_counts_and_server_vs_rendered_phase(self):
        result = self.run_fixture("defects.json")
        self.assertEqual((result["evaluation"], result["verdict"]), ("complete", "fail"))
        self.assertEqual(active_counts(result), {
            "title_count": 1, "description_count": 1, "h1_count": 1, "lang_mismatch": 1,
            "canonical_origin_mismatch": 1, "public_noindex": 1,
            "private_noindex_missing": 2, "declared_text_missing": 1, "declared_link_missing": 1,
            "public_robots_disallowed": 2, "robots_sitemap_missing": 1,
            "robots_sitemap_unexpected": 1, "sitemap_noncanonical_origin": 1,
            "sitemap_duplicate": 1, "sitemap_private_route": 1, "sitemap_noncanonical_route": 1,
            "sitemap_public_missing": 1,
        })
        for code in ("declared_text_missing", "declared_link_missing"):
            self.assertIn({"code": code, "phase": "server", "route": 1, "check": 1}, result["findings"])
            self.assertNotIn({"code": code, "phase": "rendered", "route": 1, "check": 1}, result["findings"])
        self.assertEqual(result["findings_omitted"], 0)

    def test_unsupported_and_missing_evidence_remains_indeterminate(self):
        result = self.run_fixture("unknown.json")
        self.assertEqual((result["evaluation"], result["verdict"]), ("partial", "indeterminate"))
        self.assertEqual(active_counts(result), {
            "snapshot_missing": 1, "targeted_robots_meta_unsupported": 1,
            "base_element_unsupported": 1, "robots_unsupported": 1, "sitemap_unsupported": 1,
        })
        self.assertFalse(result["route_summaries"][0]["server_snapshot_parsed"])
        self.assertTrue(result["route_summaries"][0]["rendered_snapshot_parsed"])


class HtmlTests(unittest.TestCase):
    def edit(self, old, new, route=0, phase="server_html"):
        value = document()
        value["routes"][route][phase] = value["routes"][route][phase].replace(old, new)
        return evaluate(value)

    def test_empty_title_description_h1_and_canonical_missing(self):
        result = self.edit("<title>Welcome</title>", "<title> </title>")
        self.assertEqual(result["counts"]["title_empty"], 1)
        self.assertEqual(self.edit('content="Synthetic details"', 'content=""')["counts"]["description_empty"], 1)
        self.assertEqual(self.edit("<h1>Welcome</h1>", "<h1> </h1>")["counts"]["h1_empty"], 1)
        self.assertEqual(self.edit(f'<link rel="canonical" href="{ORIGIN}/">', "")["counts"]["canonical_count"], 1)

    def test_canonical_origin_url_count_and_unexpected_private(self):
        self.assertEqual(self.edit(f'href="{ORIGIN}/"', 'href="/"')["counts"]["canonical_origin_mismatch"], 1)
        self.assertEqual(self.edit(f'href="{ORIGIN}/"', f'href="{ORIGIN}/old"')["counts"]["canonical_url_mismatch"], 1)
        self.assertEqual(self.edit("</head>", f'<link rel="canonical" href="{ORIGIN}/"></head>')["counts"]["canonical_count"], 1)
        self.assertEqual(self.edit("</head>", f'<link rel="canonical" href="{ORIGIN}/"></head>', route=2)["counts"]["canonical_unexpected"], 1)

    def test_case_insensitive_lang_meta_and_rel(self):
        result = self.edit('lang="en"', 'lang="EN"')
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(self.edit('rel="canonical"', 'rel="CANONICAL"')["verdict"], "pass")
        self.assertEqual(self.edit('name="description"', 'name="DESCRIPTION"')["verdict"], "pass")

    def test_global_none_and_conflicting_meta_directives(self):
        self.assertEqual(self.edit("</head>", '<meta name="robots" content="none"></head>')["counts"]["public_noindex"], 1)
        result = self.edit("</head>", '<meta name="ROBOTS" content="index, noindex"></head>')
        self.assertEqual(result["counts"]["robots_meta_conflict"], 1)
        self.assertEqual(result["counts"]["public_noindex"], 1)
        self.assertEqual(self.edit('content="noindex"', 'content="none"', route=2)["verdict"], "pass")

    def test_unsupported_meta_syntax_does_not_guess_private_noindex(self):
        result = self.edit('content="noindex"', 'content="SECRET-UNKNOWN"', route=2)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(result["counts"]["robots_meta_unsupported"], 1)
        self.assertEqual(result["counts"]["private_noindex_unconfirmed"], 1)
        self.assertEqual(result["counts"]["private_noindex_missing"], 0)

    def test_unknown_qualified_meta_value_is_not_a_global_noindex(self):
        for directive in ("max-snippet: noindex", "noindex nofollow"):
            result = self.edit("</head>", f'<meta name="robots" content="{directive}"></head>')
            self.assertEqual(result["verdict"], "indeterminate")
            self.assertEqual(result["counts"]["public_noindex"], 0)
            self.assertEqual(result["counts"]["robots_meta_unsupported"], 1)
        result = self.edit("</head>", '<meta name="robots" content="noindex, unknown"></head>')
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["counts"]["public_noindex"], 1)
        self.assertEqual(result["counts"]["robots_meta_unsupported"], 1)
        private = self.edit('content="noindex"', 'content="max-snippet: noindex"', route=2)
        self.assertEqual(private["counts"]["private_noindex_unconfirmed"], 1)
        self.assertEqual(private["counts"]["private_noindex_missing"], 0)

    def test_unsupported_raw_text_bodies_cannot_satisfy_declared_content(self):
        for tag in ("iframe", "xmp", "noembed", "noframes"):
            result = self.edit('<h1>Welcome</h1><p>Find <strong>seats</strong></p><a href="/account">Account</a>',
                               f'<{tag}><h1>Welcome</h1>Find seats<a href="/account">Fake</a></{tag}>')
            self.assertNotEqual(result["verdict"], "pass")
            if not result["counts"]["html_unsupported"]:
                for code in ("h1_count", "declared_text_missing", "declared_link_missing"):
                    self.assertEqual(result["counts"][code], 1)
        result = self.edit("</body>", "<plaintext>Find seats</plaintext></body>")
        self.assertEqual(result["counts"]["html_unsupported"], 1)

    def test_script_templates_comments_and_noscript_not_counted_as_content_or_links(self):
        body = (
            '<script>const text="<h1>Fake</h1> Find seats <a href=\\\"/account\\\">Fake</a>";</script>'
            '<template><h1>Fake</h1>Find seats<a href="/account">Fake</a></template>'
            '<!-- Find seats <a href="/account">Fake</a> -->'
            '<noscript><h1>Fake</h1>Find seats<a href="/account">Fake</a></noscript>'
        )
        result = self.edit('<p>Find <strong>seats</strong></p><a href="/account">Account</a>', body)
        self.assertEqual(result["counts"]["h1_count"], 0)
        self.assertEqual(result["counts"]["declared_text_missing"], 1)
        self.assertEqual(result["counts"]["declared_link_missing"], 1)

    def test_foreign_svg_self_closing_icons_are_excluded_not_a_whole_page_error(self):
        result = self.edit("</body>", '<svg viewBox="0 0 10 10"><path d="M0 0"/><text>Unrelated</text></svg></body>')
        self.assertEqual(result["verdict"], "pass")
        result = self.edit('<p>Find <strong>seats</strong></p><a href="/account">Account</a>',
                           '<svg><text>Find seats</text><a href="/account"><path/></a></svg>')
        self.assertEqual(result["counts"]["declared_text_missing"], 1)
        self.assertEqual(result["counts"]["declared_link_missing"], 1)

    def test_malformed_body_content_in_head_or_outside_body_unknown(self):
        self.assertEqual(self.edit("</head>", "<div>bad</div></head>")["counts"]["html_unsupported"], 1)
        self.assertEqual(self.edit("</head>", "</head>stray text")["counts"]["html_unsupported"], 1)

    def test_relative_link_and_decoded_entities(self):
        result = self.edit('href="/account"', 'href="account"')
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(self.edit("Find <strong>seats</strong>", "Find&amp;nbsp; seats")["counts"]["declared_text_missing"], 1)
        self.assertEqual(self.edit("Find <strong>seats</strong>", "Find&nbsp;seats")["verdict"], "pass")

    def test_missing_and_malformed_html_unknown_no_fake_metadata_failure(self):
        value = document()
        value["routes"][0]["server_html"] = None
        result = evaluate(value)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(result["counts"]["snapshot_missing"], 1)
        self.assertEqual(result["counts"]["title_count"], 0)
        result = self.edit("</html>", "")
        self.assertEqual(result["counts"]["html_unsupported"], 1)
        self.assertEqual(result["verdict"], "indeterminate")
        result = self.edit('lang="en"', 'lang="en" lang="sr"')
        self.assertEqual(result["counts"]["html_unsupported"], 1)

    def test_depth_and_tag_limits(self):
        result = self.edit("</body>", "<div>" * (audit.MAX_HTML_DEPTH + 1) + "</div>" * (audit.MAX_HTML_DEPTH + 1) + "</body>")
        self.assertEqual(result["counts"]["html_unsupported"], 1)
        result = self.edit("</body>", "<br>" * (audit.MAX_HTML_TAGS + 1) + "</body>")
        self.assertEqual(result["counts"]["html_unsupported"], 1)

    def test_base_href_does_not_invent_link_resolution(self):
        result = self.edit("</head>", '<base href="https://outside.invalid/"></head>')
        self.assertEqual(result["counts"]["base_element_unsupported"], 1)
        self.assertEqual(result["counts"]["declared_link_missing"], 0)


class SiteFiles(unittest.TestCase):
    def test_robots_literal_longest_match_allow_tie(self):
        value = document()
        value["robots_txt"] = f"User-agent: *\nDisallow: /\nAllow: /\nSitemap: {ORIGIN}/sitemap.xml\n"
        self.assertEqual(evaluate(value)["verdict"], "pass")
        value["robots_txt"] = f"User-agent: *\nDisallow: /old\nAllow: /\nSitemap: {ORIGIN}/sitemap.xml\n"
        result = evaluate(value)
        self.assertIn({"code": "public_robots_disallowed", "phase": "robots", "route": 2}, result["findings"])

    def test_complex_robots_or_missing_no_false_crawl_conclusion(self):
        value = document()
        for robots in (None, "User-agent: Googlebot\nDisallow: /", "User-agent: *\nDisallow: /*.pdf$", "User-agent: *\nCrawl-delay: 5"):
            value["robots_txt"] = robots
            result = evaluate(value)
            self.assertEqual(result["verdict"], "indeterminate")
            self.assertEqual(result["counts"]["public_robots_disallowed"], 0)

    def test_non_rfc_line_separators_are_unknown_not_real_robots_lines(self):
        value = document()
        for separator in ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c"):
            value["robots_txt"] = "User-agent: *" + separator + f"Disallow: /\nSitemap: {ORIGIN}/sitemap.xml"
            result = evaluate(value)
            self.assertEqual(result["verdict"], "indeterminate")
            self.assertEqual(result["counts"]["robots_unsupported"], 1)
            self.assertEqual(result["counts"]["public_robots_disallowed"], 0)
        for separator in ("\n", "\r", "\r\n"):
            value["robots_txt"] = separator.join(("User-agent: *", "Disallow: /account", f"Sitemap: {ORIGIN}/sitemap.xml"))
            self.assertEqual(evaluate(value)["verdict"], "pass")

    def test_unknown_sitemap_location_indeterminate_not_public_classification(self):
        value = document()
        value["sitemap_xml"] = value["sitemap_xml"].replace("</urlset>", f"<url><loc>{ORIGIN}/unclassified</loc></url></urlset>")
        result = evaluate(value)
        self.assertEqual(result["counts"]["sitemap_unclassified_route"], 1)
        self.assertEqual(result["verdict"], "indeterminate")

    def test_xml_declaration_and_standard_optional_sitemap_fields(self):
        value = document()
        value["sitemap_xml"] = '<?xml version="1.0" encoding="UTF-8"?>' + value["sitemap_xml"].replace("</url>", "<lastmod>2000-01-01</lastmod></url>")
        self.assertEqual(evaluate(value)["verdict"], "pass")

    def test_missing_sitemap_does_not_count_missing_canonical_routes(self):
        value = document()
        value["sitemap_xml"] = None
        result = evaluate(value)
        self.assertEqual(result["counts"]["sitemap_missing"], 1)
        self.assertEqual(result["counts"]["sitemap_public_missing"], 0)
        self.assertEqual(result["verdict"], "indeterminate")

    def test_nul_interleaved_utf16_dtd_and_non_utf8_declaration_rejected_before_xml_parser(self):
        value = document()
        ordinary = value["sitemap_xml"]
        dtd = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE urlset [<!ENTITY fixture "https://demo.invalid/">]>'
        dtd += ordinary.replace("https://demo.invalid/", "&fixture;")
        for xml in (
            dtd.encode("utf-16-le").decode("latin1"),
            dtd.encode("utf-16-be").decode("latin1"),
            '<?xml version="1.0" encoding="ISO-8859-1"?>' + ordinary,
            '<?xml version="1.0" encoding="UTF-16"?>' + ordinary,
            ordinary.replace("</urlset>", "\x00</urlset>"),
        ):
            value["sitemap_xml"] = xml
            result = evaluate(value)
            self.assertEqual(result["verdict"], "indeterminate")
            self.assertEqual(result["counts"]["sitemap_unsupported"], 1)
            self.assertEqual(result["counts"]["sitemap_public_missing"], 0)
            self.assertNotIn(ORIGIN, json.dumps(result))

    def test_reject_dtd_entity_declarations_malformed_and_index_sitemaps(self):
        value = document()
        for xml in (
            '<!DOCTYPE urlset [<!ENTITY secret SYSTEM "file:///PRIVATE">]><urlset>&secret;</urlset>',
            '<!DOCTYPE urlset [<!ENTITY a "never expand">]><urlset>&a;</urlset>',
            '<urlset>',
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></sitemapindex>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + '<url>' * 17 + '</url>' * 17 + '</urlset>',
        ):
            value["sitemap_xml"] = xml
            result = evaluate(value)
            self.assertEqual(result["counts"]["sitemap_unsupported"], 1)
            self.assertEqual(result["verdict"], "indeterminate")
            self.assertEqual(result["counts"]["sitemap_public_missing"], 0)


class Validation(unittest.TestCase):
    def assert_code(self, value, code):
        result = audit.evaluate(value if isinstance(value, bytes) else encode(value))
        self.assertEqual(result["reason_code"], code)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertNotIn("counts", result)

    def test_duplicate_fields_and_unsupported_version(self):
        raw = encode(document())
        self.assert_code(b'{"schema_version":1,' + raw[1:], "duplicate_json_member")
        value = document()
        value["schema_version"] = 2
        result = evaluate(value)
        self.assertEqual(result["evaluation"], "unsupported_input")
        self.assert_code(value, "unsupported_schema_version")
        value["schema_version"] = True
        self.assert_code(value, "invalid_schema_version")

    def test_url_origin_and_route_identity_limits(self):
        for origin in ("http://demo.invalid", "https://demo.invalid/", "https://demo.invalid:443", "https://user@demo.invalid", "https://DEMO.invalid"):
            value = document()
            value["canonical_origin"] = origin
            self.assert_code(value, "invalid_canonical_origin")
        for url in ("https://demo.invalid.evil.invalid/", ORIGIN+"/#fragment", ORIGIN+"/a/../b", ORIGIN+"/bad%q"):
            value = document()
            value["routes"][0]["url"] = url
            self.assert_code(value, "invalid_route_url")
        value = document()
        value["routes"].append(value["routes"][0])
        self.assert_code(value, "duplicate_route")

    def test_raw_unsafe_url_characters_rejected_percent_encoded_literals_allowed(self):
        for character in audit.UNSUPPORTED_URL_CHARACTERS:
            value = document()
            value["routes"][0]["url"] = ORIGIN + "/raw" + character
            self.assert_code(value, "invalid_route_url")
            self.assertTrue(audit.site_url(ORIGIN + "/encoded%" + format(ord(character), "02X"), ORIGIN))

    def test_public_canonical_target_explicit_and_self_canonical(self):
        value = document()
        value["routes"][0]["canonical_url"] = None
        self.assert_code(value, "public_canonical_required")
        value["routes"][0]["canonical_url"] = ORIGIN + "/account"
        self.assert_code(value, "invalid_public_canonical_target")
        value["routes"][0]["canonical_url"] = ORIGIN + "/unclassified"
        self.assert_code(value, "invalid_public_canonical_target")

    def test_strict_json_depth_utf8_and_integer_limits(self):
        self.assert_code(b"\xff", "invalid_utf8")
        self.assert_code(b"{" + b"[" * 30, "json_depth_limit")
        self.assert_code(b'{"schema_version":' + b"9" * 100_000 + b"}", "integer_literal_limit")
        self.assert_code(b"{", "malformed_json")
        self.assert_code(b" " * (audit.MAX_INPUT + 1), "input_size_limit")

    def test_byte_and_expectation_bounds(self):
        value = document()
        value["routes"][0]["server_html"] = "é" * audit.MAX_HTML
        self.assert_code(value, "invalid_server_snapshot")
        value = document()
        value["routes"][0]["required_text"] = ["hello", " hello "]
        self.assert_code(value, "duplicate_expectation")
        value["routes"][0]["required_text"] = [str(x) for x in range(audit.MAX_EXPECTATIONS + 1)]
        self.assert_code(value, "expectation_limit")
        value = document()
        value["routes"] = []
        self.assert_code(value, "route_count_limit")

    def test_bounded_finding_details_preserve_all_counters(self):
        value = document()
        value["routes"] = []
        for index in range(20):
            route = document()["routes"][0]
            route["url"] = route["canonical_url"] = ORIGIN + f"/route{index}"
            route["required_text"] = [f"Never present {n}" for n in range(audit.MAX_EXPECTATIONS)]
            value["routes"].append(route)
        result = evaluate(value)
        self.assertGreater(result["counts"]["declared_text_missing"], 1000)
        self.assertEqual(len(result["findings"]), audit.MAX_DETAILS)
        self.assertEqual(result["findings_omitted"], sum(result["counts"].values()) - audit.MAX_DETAILS)


class PrivacyAndCli(unittest.TestCase):
    def test_privacy_markers_never_echoed(self):
        value = document()
        value["routes"][0]["server_html"] = value["routes"][0]["server_html"].replace("Welcome", "PRIVATE-ITEM-1").replace("/account", "/PRIVATE-LINK")
        value["routes"][0]["required_text"] = ["PRIVATE-TEXT-2"]
        value["sitemap_xml"] = value["sitemap_xml"].replace("</urlset>", f"<url><loc>{ORIGIN}/PRIVATE-UNCLASSIFIED</loc></url></urlset>")
        rendered = json.dumps(evaluate(value))
        for marker in ("PRIVATE", ORIGIN, "Welcome", "Synthetic details", "/account", "<html"):
            self.assertNotIn(marker, rendered)

    def test_cli_invalid_and_failed_verdict_separate_and_no_raw_diagnostics(self):
        script = ROOT / "audit.py"
        invalid = subprocess.run([sys.executable, "-B", str(script)], input=b'{"PRIVATE', capture_output=True, timeout=10)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(invalid.stderr, b"")
        self.assertNotIn(b"PRIVATE", invalid.stdout)
        failed = subprocess.run([sys.executable, "-B", str(script)], input=(ROOT / "fixtures" / "defects.json").read_bytes(), capture_output=True, timeout=10)
        self.assertEqual(failed.returncode, 0)
        self.assertEqual(json.loads(failed.stdout)["verdict"], "fail")
        self.assertEqual(failed.stderr, b"")


if __name__ == "__main__":
    unittest.main()
