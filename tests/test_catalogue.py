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
<itunes:duration>00:29:15</itunes:duration>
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
        self.assertEqual(e["duration"], 1755)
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
        self.assertEqual(schema["duration"], "PT29M15S")
        self.assertIs(schema["isAccessibleForFree"], True)
        self.assertIn('Durée : <time datetime="PT29M15S">29 min 15 s</time>', body)
        self.assertIn(c.canonical("5000ans", e["id"]), body)

    def test_xml_and_routes(self):
        root = ET.fromstring(c.sitemap_index())
        self.assertEqual(len(root), 5)
        self.assertIn(c.ORIGIN + '/catalogue-sitemap-themes.xml', [node[0].text for node in root])
        with patch.object(c, "get_feed", return_value=self.items):
            for mode in ("series","episode","sitemap"):
                status, _, body = c.respond({"mode":[mode],"series":["5000ans"],"episode":[self.items[0]["id"]]})
                self.assertEqual(status, 200)
                if mode == "sitemap":
                    self.assertEqual(len(ET.fromstring(body)), 3)
            self.assertEqual(c.respond({"mode":["episode"],"series":["5000ans"],"episode":["a"*24]})[0],404)
        self.assertEqual(c.respond({"mode":["series"],"series":["private"]})[0],404)

    def test_price_cleanup_preserves_editorial_text(self):
        raw = "<p>Attention, jusqu'au 21 janvier, l'abonnement est à 2€/mois (pour profiter des émissions 5.000 ans d'Histoire en entier, sans pub, avec les Bonus)</p><p>6/6 Zheng He, l’homme qui aurait pu changer le monde.</p>"
        result = c.clean_description(raw)
        self.assertEqual(result, "6/6 Zheng He, l’homme qui aurait pu changer le monde.")
        self.assertEqual(c.clean_description("<p>En 1900, le prix était de 2 euros par mois.</p>"), "En 1900, le prix était de 2 euros par mois.")
        self.assertEqual(c.clean_description("<p>Abonnez-vous à Premium pour 2 €/mois !</p><p>Napoléon et l’Europe.</p>"), "Napoléon et l’Europe.")
        self.assertNotIn("2€/mois", c.clean_description("Attention, jusqu'au 21 janvier, l'abonnement est à 2€/mois (sans pub) 6/6 Zheng He."))

    def test_legacy_interview_intro(self):
        raw = '''<p>Vous écoutez le podcast "Les interviews Histoire", notre émission hebdomadaire gratuite pour tous. Abonnez-vous à "Timeline 5.000 ans d\'Histoire" et accédez à environ 350 podcasts d\'1 heure pour seulement 2€ par mois sans Pub ! Avec une nouvelle émission chaque semaine :</p><p>Un récit historique.</p>'''
        self.assertEqual(c.clean_description(raw), "Un récit historique.")

    def test_search_accent_period_and_series(self):
        items = [{"id":"a","title":"Napoléon à Rome","description":"Le monde romain et l’Antiquité","date":"2026-01-01","link":""},
                 {"id":"b","title":"Les Vikings","description":"Au Moyen Âge","date":"2026-01-02","link":""}]
        self.assertEqual(c.search_episodes("napoleon", "", "", {"5000ans":items})[0][2]["id"], "a")
        self.assertEqual(c.search_episodes("", "moyen-age", "", {"5000ans":items})[0][2]["id"], "b")
        self.assertEqual(c.search_episodes("Vikings", "", "interviews", {"5000ans":items}), [])
        with patch.object(c, "get_feed", return_value=items):
            status, _, page = c.respond({"mode":["search"],"q":["Vikings"],"series":["5000ans"]})
            self.assertEqual(status, 200)
            self.assertIn("1 résultat", page)
            self.assertIn("noindex,follow", page)
            self.assertIn("Les Vikings", page)
            self.assertNotIn("Napoléon à Rome", page)

    def test_covers_and_catalogue(self):
        content = c.render_index()
        for cover in c.COVERS.values():
            self.assertIn(cover,content)
        self.assertIn('action="/catalogue/recherche"',content)
        self.assertIn('href="/premium.html"',content)

    def test_upstream_failure(self):
        with patch.object(c, "get_feed", side_effect=ValueError()):
            self.assertEqual(c.respond({"mode":["series"],"series":["5000ans"]})[0],503)
        with self.assertRaises(ValueError):
            c.parse_feed(b'<!DOCTYPE rss [<!ENTITY x "x">]><rss/>')
        with self.assertRaises(ValueError):
            c.parse_feed(b'<rss><channel/></rss>')


    def test_thematic_pages_and_sitemap(self):
        items = [
            {"id":"a"*24,"title":"Napoléon à Austerlitz","description":"Une grande bataille","date":"2026-01-01","link":""},
            {"id":"b"*24,"title":"La fin de l’Empire","description":"Napoléon et Sainte-Hélène","date":"2026-01-02","link":""},
            {"id":"c"*24,"title":"Napoléon III","description":"Second Empire","date":"2026-01-03","link":""},
            {"id":"d"*24,"title":"Les Vikings","description":"Le monde scandinave","date":"2026-01-04","link":""},
            {"id":"e"*24,"title":"Un épisode sans rapport direct","description":"Une mention de Napoléon dans un autre récit","date":"2026-01-05","link":""},
        ]
        sources = {"5000ans":items}
        self.assertEqual([x[2]["id"] for x in c.topic_episodes("napoleon",sources)],["a"*24,"b"*24])
        with patch.object(c,"public_sources", return_value=(sources,[])), patch.object(c,"PREMIUM_TITLES",{}):
            status, _, page = c.respond({"mode":["topic"],"topic":["napoleon"]})
            self.assertEqual(status,200)
            self.assertIn("Napoléon à Austerlitz",page)
            self.assertNotIn("Napoléon III",page)
            self.assertIn("2 résultats",page)
            self.assertIn(c.topic_url("napoleon"),page)
            self.assertIn('/catalogue/5000ans/'+"a"*24,page)
            self.assertNotIn("noindex",page)
            self.assertIn('href="/premium.html"',page)
            schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',page).group(1))
            self.assertEqual(schema["@type"],"CollectionPage")
            self.assertEqual(schema["mainEntity"]["numberOfItems"],2)
            self.assertEqual(schema["mainEntity"]["itemListElement"][0]["item"]["name"],items[0]["title"])
            self.assertIn("noindex,follow",c.respond({"mode":["topic"],"topic":["vikings"]})[2])
            self.assertEqual(c.respond({"mode":["topic"],"topic":["unknown"]})[0],404)
            status, _, xml = c.respond({"mode":["sitemap-topics"]})
            self.assertEqual(status,200)
            self.assertEqual([node[0].text for node in ET.fromstring(xml)],[c.topic_url(),c.topic_url("napoleon")])
        self.assertIn('/catalogue/themes/napoleon',c.render_index())
        self.assertIn('/catalogue/themes/rome-antique',c.render_topics_index())


    def test_editorial_overrides(self):
        cases = [
            ("napoleon","Victor Hugo - 14/14 et fin",True),
            ("napoleon","Le sceptre et la plume - Bruno de Cessole",False),
            ("napoleon","La peur du peuple - Marie-Hélène Baylac",False),
            ("revolution-francaise","Louis XVI et la Révolution, un peuple et son roi #1",True),
            ("revolution-francaise","L’éloge des moches",False),
            ("louis-xiv","L’Histoire de France : la France baroque 24/37",True),
            ("louis-xiv","L’Histoire de France : le Siècle des Lumières 26/37",True),
            ("louis-xiv","L’Histoire de France : le Siècle de Louis XIV 25/37",True),
            ("louis-xiv","L’Histoire de France : la Restauration 30/37",False),
            ("vikings","Le 20 Août 1975, cap sur Mars",False),
            ("vikings","Erik le Rouge, la saga des vikings vers l’Amérique",True),
            ("rome-antique","L’Inquisition 5/7 : L’Inquisition Romaine",False),
            ("rome-antique","Les Borgia",False),
            ("rome-antique","La torture au Moyen-âge",False),
            ("rome-antique","Charette",False),
            ("rome-antique","Le Théâtre : le Théâtre romain - 5/22",False),
            ("rome-antique","Le Théâtre : la Musique à Rome - 9/22",True),
            ("rome-antique","Le Théâtre : Comédie et tragédie à Rome - 10/22",True),
            ("moyen-age","L'Histoire de France : Pénétration barbare 4/37",True),
            ("moyen-age","L'Histoire de France : la Fin de la Guerre de Cent Ans 21/37",True),
            ("moyen-age","L'Histoire de France : la Pax Romana 3/37",False),
            ("moyen-age","L'Histoire de France : des Guerres d'Italie 22/37",False),
            ("moyen-age","Histoire des Ninjas",False),
            ("moyen-age","Le 20 août 1975, cap sur Mars, la planète rouge",False),
            ("moyen-age","Saint Bernard, l'art Cistercien - 6/6",True),
            ("moyen-age","Paris au Moyen-Âge - 13/20",True),
            ("seconde-guerre-mondiale","Le carburant secret du IIIè Reich - 6/6 et fin",True),
            ("seconde-guerre-mondiale","Les invasions barbares : l’Empire contre-attaque ? - 21/23",False),
            ("seconde-guerre-mondiale","L’Empire contre-attaque",True),
        ]
        for slug,title,expected in cases:
            with self.subTest(slug=slug,title=title):
                self.assertIs(c.editorial_decision(slug,title),expected)

    def test_premium_metadata_only_and_archive_labels(self):
        title = "La Fille de Napoléon"
        self.assertIn(title,c.premium_topic_titles("napoleon"))
        key = c.premium_key(title)
        status, _, page = c.respond({"mode":["premium-episode"],"episode":[key]})
        self.assertEqual(status,200)
        self.assertIn('href="/premium.html"',page)
        self.assertIn('href="/abonnement.html"',page)
        self.assertNotIn("audiomeans",page)
        self.assertNotIn("<audio",page)
        schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',page).group(1))
        self.assertIs(schema["isAccessibleForFree"],False)
        self.assertEqual(schema["duration"], "PT48M42S")
        self.assertIn('Durée : <time datetime="PT48M42S">48 min 42 s</time>',page)
        self.assertEqual(set(c.PREMIUM_DURATIONS),set(c.PREMIUM_TITLES.values()))
        self.assertEqual(c.respond({"mode":["premium-episode"],"episode":["a"*24]})[0],404)
        topic = c.render_topic("napoleon",{},[])
        self.assertIn("Premium · Réservé aux abonnés",topic)
        self.assertIn("Accès à confirmer",topic)
        self.assertIn("Le Concordat",topic)
        self.assertIn(c.premium_url(title),topic)
        self.assertIn(c.premium_url(title),[node[0].text for node in ET.fromstring(c.sitemap_topics({}))])
        schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',topic).group(1))
        self.assertEqual(schema["mainEntity"]["numberOfItems"],1)
        self.assertNotIn("Le Concordat",json.dumps(schema))

    def test_duration_formats_and_unknown(self):
        for value,seconds in [("29:15",1755),("1755",1755),("1:01:02",3662),("45",45),("",None),("0",None),("29:99",None),("999999",None),("bad",None)]:
            self.assertEqual(c.parse_duration(value),seconds)
        self.assertEqual(c.duration_html(None),"")
        no_duration = dict(self.items[0], duration=None)
        self.assertNotIn("duration",c.public_episode_schema("5000ans",no_duration))
        self.assertNotIn("Durée :",c.render_episode("5000ans",no_duration))

    def test_series_parts_and_links(self):
        first = dict(self.items[0], title="1/6 - Saint Louis", id="a"*24)
        second = dict(self.items[0], title="Saint Louis - 2/6", id="b"*24)
        unrelated = dict(self.items[0], title="2/6 - Rome", id="c"*24)
        self.assertEqual(c.sequence_info(first["title"]),("saint louis",1,6))
        self.assertEqual(c.sequence_info(second["title"]),("saint louis",2,6))
        self.assertIsNone(c.sequence_info("1/1 - Un sujet"))
        self.assertIsNone(c.sequence_info("Saint Louis - 7/6"))
        self.assertEqual(c.sequence_links("5000ans",first,[first,second,unrelated]),[(2,second)])
        body = c.render_episode("5000ans",first,[first,second,unrelated])
        self.assertIn("Partie 1 sur 6",body)
        self.assertIn(c.canonical("5000ans",second["id"]),body)
        self.assertNotIn(c.canonical("5000ans",unrelated["id"]),body)
        self.assertIn("Sur le même thème",body)

    def test_topic_failure_and_safe_routes(self):
        with patch.object(c,"public_sources", return_value=({},["5000ans"])):
            self.assertEqual(c.respond({"mode":["topic"],"topic":["napoleon"]})[0],503)
            self.assertEqual(c.respond({"mode":["sitemap-topics"]})[0],503)
        self.assertEqual(c.respond({"mode":["topic"],"topic":["<script>"]})[0],404)
        config = json.loads((pathlib.Path(__file__).parents[1]/"vercel.json").read_text())
        for path, dest in [("/catalogue/themes","/api/catalogue?mode=topics"),("/catalogue/themes/napoleon","/api/catalogue?mode=topic&topic=$1"),("/catalogue-sitemap-themes.xml","/api/catalogue?mode=sitemap-topics"),("/catalogue/premium/"+"a"*24,"/api/catalogue?mode=premium-episode&episode=$1")]:
            route = next(r for r in config["routes"] if re.fullmatch(r["src"],path))
            self.assertEqual(route["dest"],dest)

if __name__ == "__main__":
    unittest.main()
