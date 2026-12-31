"""Public RSS discovery pages. No Notion/Stripe credentials or audio enclosures."""
import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

ORIGIN = "https://www.timeline-story.fr"
FEEDS = {
    "5000ans": ("5.000 ans d’Histoire", "b4de9333-deb0-4c99-82e3-3c21cfac3f2a"),
    "interviews": ("Les Interviews Histoire", "3dd7da91-1386-44a5-ad2b-108ac7086e0a"),
    "5minutes": ("5 Minutes d’Histoire", "db9500f3-fa94-4948-adab-340fc9980c6c"),
    "planete": ("La Planète des Hommes", "8056a31b-a92a-4eb6-bf1f-7ba3bf49c189"),
}
LIMIT = 16 * 1024 * 1024
CACHE = {}
XML_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", XML_NS)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "br", "li", "div"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in ("p", "li", "div"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def plain(raw):
    parser = PlainText()
    parser.feed(raw or "")
    text = " ".join("".join(parser.parts).split())
    # No feed URLs, tracking parameters or embedded audio URLs are published.
    return re.sub(r"https?://[^\s]+", "", text).strip()

def field(node, name):
    return node.findtext(name, default="").strip()

def blocked(node):
    return any(child.tag.rsplit("}", 1)[-1] == "block"
               and (child.text or "").strip().lower() in ("yes", "true", "1")
               for child in node)

def parse_feed(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected XML declarations")
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None or blocked(channel):
        raise ValueError("Unavailable public channel")
    episodes = {}
    for item in channel.findall("item"):
        guid, title = field(item, "guid"), plain(field(item, "title"))[:300]
        if not guid or not title or blocked(item):
            continue
        # Public descriptive metadata only; never use enclosure, content:encoded or transcript.
        description = plain(field(item, "description"))[:1600]
        if not description:
            continue
        key = hashlib.sha256(guid.encode("utf-8")).hexdigest()[:24]
        date = ""
        try:
            dt = parsedate_to_datetime(field(item, "pubDate"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            date = dt.astimezone(timezone.utc).date().isoformat()
        except (ValueError, TypeError, OverflowError):
            pass
        link = field(item, "link")
        try:
            u = urlsplit(link)
            # Only public Audiomeans landing pages, never signed URLs or media.
            link = ("https://podcasts.audiomeans.fr" + u.path
                    if u.scheme == "https" and u.netloc == "podcasts.audiomeans.fr"
                    and re.fullmatch(r"/[A-Za-z0-9_/-]+", u.path) else "")
        except ValueError:
            link = ""
        episodes.setdefault(key, dict(id=key, title=title, description=description,
                                     date=date, link=link))
    if not episodes:
        raise ValueError("Empty public feed")
    return sorted(episodes.values(), key=lambda e: (e["date"], e["id"]), reverse=True)

def get_feed(series):
    cached = CACHE.get(series)
    if cached and time.monotonic() - cached[0] < 900:
        return cached[1]
    url = "https://feeds.audiomeans.fr/feed/" + FEEDS[series][1] + ".xml"
    req = Request(url, headers={"User-Agent": "TimelineStoryCatalogue/1.0", "Accept": "application/rss+xml, application/xml, text/xml"})
    with build_opener(NoRedirect()).open(req, timeout=8) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("RSS too large")
    result = parse_feed(raw)
    CACHE[series] = (time.monotonic(), result)
    return result

def esc(value):
    return html.escape(value, quote=True)

def canonical(series="", episode=""):
    return ORIGIN + "/catalogue" + ("/" + series if series else "") + ("/" + episode if episode else "")

def page(title, description, url, main, schema=None):
    structured = ""
    if schema:
        # Escape script delimiters even in JSON-LD.
        value = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        structured = '<script type="application/ld+json">' + value + '</script>'
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | Timeline Story</title><meta name="description" content="{esc(description[:160])}">
<link rel="canonical" href="{esc(url)}">{structured}
<style>body{{margin:0;background:#f8fafc;color:#17233c;font:17px/1.65 system-ui,sans-serif}}header{{background:#172c50;color:#fff;padding:1rem 5%}}header a{{color:white;margin-right:1.5rem}}main{{max-width:900px;margin:2.5rem auto;padding:0 1.25rem}}h1{{line-height:1.2;font-size:clamp(2rem,5vw,3rem)}}a{{color:#245d9c}}li{{margin:0.7rem 0}}.cta{{background:#17365e;color:white;display:inline-block;padding:0.7rem 1.2rem;border-radius:6px;margin:0.5rem 0}}footer{{border-top:1px solid #d5dce6;padding:1rem 5%;font-size:0.9rem}}time{{color:#516176}}</style></head>
<body><header><nav aria-label="Navigation principale"><a href="/">Timeline Story</a><a href="/podcasts.html">Podcasts</a><a href="/catalogue">Catalogue</a><a href="/premium.html">Premium</a></nav></header>
<main>{main}<aside><h2>Envie d’aller plus loin ?</h2><p>Découvrez l’offre Timeline Premium et ses avantages.</p><a class="cta" href="/premium.html">Découvrir Premium</a></aside></main>
<footer><a href="/qui-sommes-nous.html">Qui sommes-nous ?</a> · <a href="/contact.html">Contact</a></footer></body></html>"""

def render_index():
    items = "".join(f'<li><a href="/catalogue/{s}">{esc(name)}</a></li>' for s, (name, _) in FEEDS.items())
    return page("Catalogue des podcasts historiques", "Retrouvez les fiches des podcasts historiques de Timeline Story.", canonical(),
                "<h1>Catalogue des podcasts historiques</h1><p>Explorez les épisodes par émission.</p><ul>" + items + "</ul>")

def render_series(series, episodes):
    name = FEEDS[series][0]
    items = "".join(f'<li><a href="/catalogue/{series}/{e["id"]}">{esc(e["title"])}</a>'
                    + (f' — <time datetime="{e["date"]}">{e["date"]}</time>' if e["date"] else "")
                    + "</li>" for e in episodes)
    body = f'<p><a href="/catalogue">Toutes les émissions</a></p><h1>{esc(name)}</h1><p>{len(episodes)} fiches issues du flux public.</p><ul>{items}</ul>'
    return page(name, "Épisodes du podcast " + name, canonical(series), body,
                {"@context":"https://schema.org","@type":"PodcastSeries","name":name,"url":canonical(series),"publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN}})

def render_episode(series, e):
    name = FEEDS[series][0]
    url = canonical(series, e["id"])
    body = f'<p><a href="/catalogue/{series}">{esc(name)}</a></p><h1>{esc(e["title"])}</h1>'
    if e["date"]:
        body += f'<p>Publié le <time datetime="{e["date"]}">{e["date"]}</time></p>'
    body += f'<p>{esc(e["description"])}</p>'
    body += f'<p><a href="{esc(e["link"] or ("/emission.html?id=" + series))}">Retrouver le podcast</a></p>'
    schema = {"@context":"https://schema.org","@type":"PodcastEpisode","name":e["title"],"description":e["description"],"url":url,
              "partOfSeries":{"@type":"PodcastSeries","name":name,"url":canonical(series)},
              "publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN},"inLanguage":"fr"}
    if e["date"]:
        schema["datePublished"] = e["date"]
    return page(e["title"], e["description"], url, body, schema)

def xml_doc(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)

def sitemap_index():
    root = ET.Element("{"+XML_NS+"}sitemapindex")
    for series in FEEDS:
        node = ET.SubElement(root, "{"+XML_NS+"}sitemap")
        ET.SubElement(node, "{"+XML_NS+"}loc").text = ORIGIN + "/catalogue-sitemap-" + series + ".xml"
    return xml_doc(root)

def sitemap_series(series, episodes):
    root = ET.Element("{"+XML_NS+"}urlset")
    urls = [canonical(), canonical(series)] + [canonical(series, e["id"]) for e in episodes]
    for url in urls:
        node = ET.SubElement(root, "{"+XML_NS+"}url")
        ET.SubElement(node, "{"+XML_NS+"}loc").text = url
    return xml_doc(root)

def respond(query):
    mode = query.get("mode", ["index"])[0]
    series = query.get("series", [""])[0]
    episode = query.get("episode", [""])[0]
    if mode == "index":
        return 200, "text/html", render_index()
    if mode == "sitemap-index":
        return 200, "application/xml", sitemap_index()
    if series not in FEEDS or mode not in ("series", "episode", "sitemap") or (mode == "episode" and not re.fullmatch("[a-f0-9]{24}", episode)):
        return 404, "text/plain", "Page introuvable"
    try:
        episodes = get_feed(series)
    except Exception as error:
        print("Public RSS unavailable:", series, type(error).__name__)
        return 503, "text/plain", "Catalogue temporairement indisponible."
    if mode == "sitemap":
        return 200, "application/xml", sitemap_series(series, episodes)
    if mode == "series":
        return 200, "text/html", render_series(series, episodes)
    match = next((e for e in episodes if e["id"] == episode), None)
    if match is None:
        return 404, "text/plain", "Épisode introuvable"
    return 200, "text/html", render_episode(series, match)

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve(False)

    def do_HEAD(self):
        self.serve(True)

    def serve(self, head_only):
        status, content_type, body = respond(parse_qs(urlsplit(self.path).query))
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=0, s-maxage=3600, stale-while-revalidate=3600" if status == 200 else "no-store")
        if status == 503:
            self.send_header("Retry-After", "300")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)
