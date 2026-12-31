"""Offline regression tests; run python3 -m unittest discover -s tests."""
import importlib.util
import pathlib
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import json
import re

spec = importlib.util.spec_from_file_location("catalogue", pathlib.Path(__file__).parents[1] / "api/catalogue.py")
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
RSS = b"""<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<item><guid>stable-guid</guid><title>History &amp; culture</title>
<description><![CDATA[<p>A public summary</p><script>hidden</script> https://secret.invalid/token]]></description>
<pubDate>Tue, 29 Dec 2026 10:00:00 GMT</pubDate>
<link>https://podcasts.audiomeans.fr/series/episode?token=hidden</link>
<enclosure url="https://secret.invalid/private.mp3" type="audio/mpeg"/></item>
<item><guid>blocked</guid><title>Hidden</title><description>Do not publish</description><itunes:block>Yes</itunes:block></item>
<item><guid>stable-guid</guid><title>Duplicate</title><description>Duplicate</description></item>
</channel></rss>"""

class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.items = c.parse_feed(RSS)

    def test_only_public_metadata(self):
        self.assertEqual(len(self.items), 1)
        e = self.items[0]
        self.assertEqual(e["title"], "History & culture")
        self.assertEqual(e["description"], "A public summary")
        self.assertEqual(e["date"], "2026-12-29")
        self.assertEqual(e["link"], "https://podcasts.audiomeans.fr/series/episode")
        self.assertNotIn("secret", json.dumps(e))

    def test_html_and_schema(self):
        e = self.items[0]
        e["title"] = '</script><img src=x onerror=alert(1)>'
        body = c.render_episode("5000ans", e)
        self.assertIn('href="/premium.html"', body)
        self.assertNotIn("<img src=x", body)
        schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', body).group(1))
        self.assertEqual(schema["@type"], "PodcastEpisode")
        self.assertEqual(schema["name"], e["title"])
        self.assertIn(c.canonical("5000ans", e["id"]), body)

    def test_xml_and_routes(self):
        root = ET.fromstring(c.sitemap_index())
        self.assertEqual(len(root), 4)
        with patch.object(c, "get_feed", return_value=self.items):
            for mode in ("series","episode","sitemap"):
                status, _, body = c.respond({"mode":[mode],"series":["5000ans"],"episode":[self.items[0]["id"]]})
                self.assertEqual(status, 200)
                if mode == "sitemap":
                    self.assertEqual(len(ET.fromstring(body)), 3)
            self.assertEqual(c.respond({"mode":["episode"],"series":["5000ans"],"episode":["a"*24]})[0],404)
        self.assertEqual(c.respond({"mode":["series"],"series":["private"]})[0],404)

    def test_upstream_failure(self):
        with patch.object(c, "get_feed", side_effect=ValueError()):
            self.assertEqual(c.respond({"mode":["series"],"series":["5000ans"]})[0],503)
        with self.assertRaises(ValueError):
            c.parse_feed(b'<!DOCTYPE rss [<!ENTITY x "x">]><rss/>')
        with self.assertRaises(ValueError):
            c.parse_feed(b'<rss><channel/></rss>')

if __name__ == "__main__":
    unittest.main()
