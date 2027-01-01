"""Public RSS discovery pages. No Notion/Stripe credentials or audio enclosures."""
import hashlib
import html
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

ORIGIN = "https://www.timeline-story.fr"
FEEDS = {
    "5000ans": ("5.000 ans d’Histoire", "b4de9333-deb0-4c99-82e3-3c21cfac3f2a"),
    "interviews": ("Les Interviews Histoire", "3dd7da91-1386-44a5-ad2b-108ac7086e0a"),
    "5minutes": ("5 Minutes d’Histoire", "db9500f3-fa94-4948-adab-340fc9980c6c"),
    "planete": ("La Planète des Hommes", "8056a31b-a92a-4eb6-bf1f-7ba3bf49c189"),
}
COVERS = {
    "5000ans": "/images/5000ans.png",
    "interviews": "/images/ITWhistoire.png",
    "5minutes": "/images/5MINUTES.png",
    "planete": "/images/LaPlaneteDesHommes.png",
}
SERIES_DESC = {
    "5000ans": "Les grands récits de l’Histoire, des origines à nos jours.",
    "interviews": "Des échanges avec des historiens, auteurs et spécialistes.",
    "5minutes": "Des histoires à découvrir en quelques minutes.",
    "planete": "Aux origines des sociétés et des civilisations.",
}
# Thematic vocabulary, not publication dates or formal historical classification.
PERIODS = {
    "prehistoire": ("Préhistoire", "prehistoire|paleolith|neolith|neandertal|homo sapiens|chasseurs cueilleurs|age de pierre"),
    "antiquite": ("Antiquité", "antiquite|antique|pharaon|egypte antique|rome|romain|grece|grec|gaulois|mesopotam|perses|troie|carthage|babylone|alexandre le grand"),
    "moyen-age": ("Moyen Âge", "moyen age|medieval|meroving|caroling|viking|croisade|templier|saint louis|charlemagne|guerre de cent ans|feodal|byzance|capetien"),
    "moderne": ("Époque moderne", "renaissance|louis xiv|louis xv|louis xvi|francois ier|francois 1er|ancien regime|lumieres|revolution francaise|guerres de religion|henri iv|colomb|xvi e|xvii e|xviii e|xvie|xviie|xviiie"),
    "contemporaine": ("Époque contemporaine", "napoleon|xixe|xxe|xxie|guerre mondiale|republique|revolution industrielle|guerre froide|de gaulle|hitler|communisme|colonisation|decolonisation|empire colonial|1968|1914|1939|1945|1989"),
}

# Curated public thematic landing pages. Fixed slugs prevent arbitrary indexable search URLs.
# Patterns are applied to normalized titles and public summaries, not to private audio.
TOPICS = {
    "napoleon": ("Napoléon et le Premier Empire", "De Bonaparte à Sainte-Hélène, explorez l’ascension de Napoléon, les campagnes, les institutions et la société impériale à travers les podcasts de Timeline Story.", r"\b(?:napoleon(?! (?:iii|3|trois)\b)\w*|(?:napoleon|letizia|joseph|lucien|louis|jerome) bonaparte|premier empire|austerlitz|waterloo|sainte helene|marie louise|josephine de beauharnais)\b"),
    "revolution-francaise": ("La Révolution française", "De 1789 à la fin de la Révolution, retrouvez les récits sur les acteurs, les bouleversements politiques et la vie quotidienne des Français.", r"\b(?:revolution francaise|1789|prise de la bastille|robespierre|danton|marat|thermidor|guerres? de vendee|convention nationale|directoire|etats generaux)\b"),
    "louis-xiv": ("Louis XIV et le Grand Siècle", "Découvrez le Roi-Soleil, Versailles, la cour, les ambitions de la monarchie et les transformations du royaume de France au XVIIe siècle.", r"\b(?:louis xiv|roi soleil|grand siecle|colbert|madame de maintenon|madame de montespan|fouquet|vauban)\b"),
    "vikings": ("Les Vikings", "Les sociétés scandinaves, leurs voyages, leurs échanges et leurs conquêtes : des récits pour dépasser les idées reçues sur le monde viking.", r"\b(?:vikings?|normands? de rollon|rollon|leif erikson|erik le rouge|ragnar|drakkars?|age viking)\b"),
    "rome-antique": ("La Rome antique", "De la République à l’Empire, découvrez les Romains, leurs conquêtes, leurs institutions, leurs croyances et leur vie quotidienne.", r"\b(?:rome antique|romains?|romaines?|empire romain|republique romaine|jules cesar|gaule romaine|pompei|gladiateurs?|marc aurele|romulus|neron)\b"),
    "egypte-antique": ("L’Égypte des pharaons", "Remontez le Nil des pharaons, explorez les dynasties, les croyances et les monuments de l’Égypte ancienne avec les récits et entretiens de Timeline Story.", r"\b(?:egypte antique|egypte ancienne|pharaons?|pharaonique|toutankhamon|ramses|cleopatre|akhenaton|nefertiti|pyramides? d egypte|champo(?:llion|lion))\b"),
    "moyen-age": ("Le Moyen Âge", "Des royaumes médiévaux aux villes, aux croisades et aux grands changements de société, explorez plusieurs siècles d’histoire européenne et au-delà.", r"\b(?:moyen age|mediev\w*|meroving\w*|caroling\w*|vikings?|croisades?|templiers?|saint louis|charlemagne|guerre de cent ans|feodal\w*|capetien\w*|jeanne d arc)\b"),
    "renaissance": ("La Renaissance", "Explorez les arts, les découvertes, les humanistes, les cours européennes et les mutations du monde aux XVe et XVIe siècles.", r"\b(?:renaissance|leonard de vinci|michel ange|francois (?:ier|1er)|catherine de medicis|mach iavel|machiavel|humanisme|erasme|gutenberg|christophe colomb)\b"),
    "premiere-guerre-mondiale": ("La Première Guerre mondiale", "Des origines du conflit à ses conséquences, découvrez les sociétés, les expériences humaines et les bouleversements de 1914 à 1918.", r"\b(?:premiere guerre mondiale|grande guerre|1914 1918|14 18|verdun|chemin des dames|armistice de 1918|poilus?)\b"),
    "seconde-guerre-mondiale": ("La Seconde Guerre mondiale", "Retrouvez les récits et entretiens sur les sociétés en guerre, la Résistance, l’Occupation, la Libération et les conséquences du conflit mondial.", r"\b(?:seconde guerre mondiale|deuxieme guerre mondiale|1939 1945|39 45|occupation allemande|resistance francaise|debarquement de normandie|shoah|vichy|liberation de paris)\b"),
}
TOPIC_PATTERNS = {slug: re.compile(value[2]) for slug, value in TOPICS.items()}
TOPIC_MIN_EPISODES = 2


# Editorial corrections supplied by Timeline Story. Exclusions override automatic matching.
TOPIC_EDITORIAL = {
    "napoleon": [
        [
            "Victor Hugo",
            "\\bvictor hugo\\b"
        ],
        [
            "Napoléon et les arts",
            "\\bnapoleon et les arts\\b"
        ],
        [
            "Le Concordat",
            "\\b(?:le )?concordat\\b"
        ],
        [
            "Napoléon à la plage, un stratège dans un transat",
            "\\bnapoleon a la plage\\b"
        ],
        [
            "La fille de Napoléon",
            "\\bfille de napoleon\\b"
        ],
        [
            "Napoléon Ier et l’Administration",
            "\\bnapoleon (?:1er|ier|i|premier) et l administration\\b"
        ],
        [
            "Ose et osez Joséphine",
            "\\bose et osez josephine\\b"
        ],
        [
            "Les Cent Jours",
            "\\bcent jours\\b"
        ],
        [
            "La campagne de Russie",
            "\\bcampagne de russie\\b"
        ]
    ],
    "revolution-francaise": [
        [
            "Louis XVI et la Révolution",
            "\\blouis xvi et la revolution\\b"
        ]
    ],
    "louis-xiv": [
        [
            "Louis XIV",
            "^(?:\\d+ \\d+ )?louis xiv\\b"
        ],
        [
            "Vauban",
            "\\bvauban\\b"
        ],
        [
            "À la table du Roi Soleil",
            "\\btable du roi soleil\\b"
        ]
    ],
    "vikings": [
        [
            "La saga des Vikings",
            "\\bsaga des vikings\\b"
        ],
        [
            "Les Vikings et le mythe du Barbare",
            "\\bvikings? et le mythe du barbare\\b"
        ]
    ],
    "rome-antique": [
        [
            "Spartacus",
            "\\bspartacus\\b"
        ]
    ],
    "moyen-age": [
        [
            "Saint Bernard, l’art cistercien",
            "\\bsaint bernard\\b"
        ],
        [
            "L’Histoire du Livre – #1 Avant Gutenberg",
            "\\bavant gutenberg\\b"
        ],
        [
            "L’Espagne du Cid",
            "\\bespagne du cid\\b"
        ],
        [
            "Le Moyen Âge érotique",
            "\\bmoyen age erotique\\b"
        ],
        [
            "Robert Bruce et l’indépendance de l’Écosse",
            "\\brobert bruce\\b"
        ],
        [
            "Le vin, du Moyen Âge à la Renaissance",
            "\\bvin du moyen age\\b"
        ],
        [
            "Le diable au Moyen Âge",
            "\\bdiable au moyen age\\b"
        ],
        [
            "Le climat au Moyen Âge",
            "\\bclimat au moyen age\\b"
        ],
        [
            "L’écologie au Moyen Âge",
            "\\becologie au moyen age\\b"
        ],
        [
            "Rocamadour",
            "\\brocamadour\\b"
        ],
        [
            "De Bernardo Gui à Daesh",
            "\\bbernardo gui\\b"
        ],
        [
            "Paris au Moyen Âge",
            "\\bparis au moyen age\\b"
        ],
        [
            "La prostitution au Moyen Âge",
            "\\bprostitution au moyen age\\b"
        ],
        [
            "L’esclavage au Moyen Âge",
            "\\besclavage au moyen age\\b"
        ]
    ],
    "seconde-guerre-mondiale": [
        [
            "Pourquoi le SAS est devenu une légende",
            "\\bpourquoi le sas est devenu une legende\\b|\\b(?:bonus )?le sas de l italie a la victoire\\b"
        ],
        [
            "L’opération Fortitude",
            "\\boperation fortitude\\b"
        ],
        [
            "L’Empire contre-attaque",
            "^(?:bonus )?(?:l )?empire contre attaque\\b"
        ],
        [
            "De Gaulle, une certaine idée de la France",
            "\\bde gaulle une certaine idee de la france\\b"
        ],
        [
            "Hermann Goering",
            "\\bhermann (?:goering|goring)\\b"
        ],
        [
            "Le carburant du IIIe Reich",
            "\\bcarburant(?: secret)? du (?:iiie|3e|iii) reich\\b"
        ],
        [
            "La bombe d’Hitler",
            "\\bbombe d hitler\\b"
        ],
        [
            "Pologne 1930–1995",
            "\\bpologne 1930 1995\\b"
        ],
        [
            "Coca-Cola, l’histoire secrète",
            "\\bcoca cola l histoire secrete\\b"
        ],
        [
            "L’Allemagne occupée",
            "\\ballemagne occupee\\b"
        ],
        [
            "Les Brunhoff",
            "\\b(?:les )?brunhoff\\b"
        ],
        [
            "Histoire du pétrole",
            "\\bhistoire du petrole\\b"
        ],
        [
            "Histoire de l’Ukraine #3",
            "\\bhistoire de l ukraine 3\\b"
        ],
        [
            "Un vélo contre la barbarie nazie",
            "\\bvelo contre (?:la )?barbarie nazie\\b"
        ],
        [
            "La bataille de l’eau lourde",
            "\\bbataille de l eau lourde\\b"
        ],
        [
            "La course aux étoiles",
            "\\bcourse aux etoiles\\b"
        ]
    ]
}
TOPIC_EXCLUSIONS = {
    "napoleon": "\\b(?:le sceptre et la plume|la peur du peuple)\\b",
    "revolution-francaise": "\\beloge des moches\\b",
    "vikings": "\\b20 aout 1975\\b",
    "rome-antique": "\\b(?:inquisition|les borgia|torture au moyen age|charette)\\b",
    "moyen-age": "\\b(?:20 aout 1975|histoire des ninjas)\\b",
    "seconde-guerre-mondiale": "\\binvasions barbares\\b"
}
# Metadata-only snapshot verified against the publisher's Premium catalogue.
# No private feed address, GUID, description, enclosure, or playback link is stored.
PREMIUM_BY_TOPIC = {
    "napoleon": [
        "La Fille de Napoléon"
    ],
    "louis-xiv": [
        "Louis XIV, grandeur et décadence #5",
        "Louis XIV, Puissance et Gloire ? #4",
        "Louis XIV, les débuts du règne #3",
        "Louis XIV, les Frondes #2",
        "Louis XIV, situation du Royaume à sa naissance #1",
        "Vauban, précurseur de la France moderne"
    ],
    "moyen-age": [
        "Saint Bernard, l'art Cistercien - BONUS",
        "Saint Bernard, l'art Cistercien",
        "BONUS - L'Histoire du Livre - #1 Avant Gutenberg",
        "L'Histoire du Livre - #1 Avant Gutenberg",
        "L'Espagne du Cid",
        "Bonus : L'Espagne du Cid",
        "Le Moyen-Âge érotique",
        "Bonus : Le Moyen-Âge érotique",
        "Rocamadour"
    ],
    "seconde-guerre-mondiale": [
        "BONUS - Le SAS, de l'Italie à la victoire",
        "Pourquoi le SAS est devenu une légende ? — De l’Italie à la victoire",
        "Pourquoi le SAS est devenu une légende ? BONUS",
        "Pourquoi le SAS est devenu une légende ?",
        "L'opération Fortitude !",
        "BONUS - De Gaulle, une certaine idée de la France",
        "De Gaulle, une certaine idée de la France",
        "Hermann Goering, du Reich à Nuremberg - BONUS",
        "Hermann Goering, du Reich à Nuremberg",
        "BONUS - Le carburant secret du IIIè Reich",
        "Le carburant secret du IIIè Reich",
        "La bombe d'Hitler",
        "Pologne 1930 - 1995",
        "Coca-Cola, l'Histoire secrète",
        "Les Brunhoff #2 : une Famille française",
        "Les Brunhoff #1 : une Famille française",
        "L’Histoire du Pétrole #3 - Financer une idéologie",
        "Histoire de l’Ukraine #3 : Hitler ou Staline ?",
        "La Course aux étoiles"
    ]
}
PREMIUM_TITLES = {hashlib.sha256(title.encode("utf-8")).hexdigest()[:24]: title
                  for titles in PREMIUM_BY_TOPIC.values() for title in titles}

# Durées vérifiées dans les métadonnées éditeur le 1er janvier 2027, en secondes.
# Ensemble limité aux fiches Premium déjà publiées ; aucune URL privée.
PREMIUM_DURATIONS = {
    "BONUS - De Gaulle, une certaine idée de la France": 457,
    "BONUS - L'Histoire du Livre - #1 Avant Gutenberg": 1277,
    "BONUS - Le SAS, de l'Italie à la victoire": 631,
    "BONUS - Le carburant secret du IIIè Reich": 900,
    "Bonus : L'Espagne du Cid": 611,
    "Bonus : Le Moyen-Âge érotique": 898,
    "Coca-Cola, l'Histoire secrète": 3309,
    "De Gaulle, une certaine idée de la France": 4409,
    "Hermann Goering, du Reich à Nuremberg": 3268,
    "Hermann Goering, du Reich à Nuremberg - BONUS": 1201,
    "Histoire de l’Ukraine #3 : Hitler ou Staline ?": 2841,
    "L'Espagne du Cid": 3227,
    "L'Histoire du Livre - #1 Avant Gutenberg": 3501,
    "L'opération Fortitude !": 3080,
    "La Course aux étoiles": 2885,
    "La Fille de Napoléon": 2922,
    "La bombe d'Hitler": 2405,
    "Le Moyen-Âge érotique": 3500,
    "Le carburant secret du IIIè Reich": 3102,
    "Les Brunhoff #1 : une Famille française": 3007,
    "Les Brunhoff #2 : une Famille française": 2330,
    "Louis XIV, Puissance et Gloire ? #4": 4419,
    "Louis XIV, grandeur et décadence #5": 3066,
    "Louis XIV, les Frondes #2": 2749,
    "Louis XIV, les débuts du règne #3": 2556,
    "Louis XIV, situation du Royaume à sa naissance #1": 2831,
    "L’Histoire du Pétrole #3 - Financer une idéologie": 2921,
    "Pologne 1930 - 1995": 4981,
    "Pourquoi le SAS est devenu une légende ?": 3436,
    "Pourquoi le SAS est devenu une légende ? BONUS": 1450,
    "Pourquoi le SAS est devenu une légende ? — De l’Italie à la victoire": 3219,
    "Rocamadour": 3979,
    "Saint Bernard, l'art Cistercien": 3550,
    "Saint Bernard, l'art Cistercien - BONUS": 973,
    "Vauban, précurseur de la France moderne": 3795,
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
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in ("p", "li", "div"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def plain(raw):
    parser = PlainText()
    parser.feed(raw or "")
    text = " ".join("".join(parser.parts).split())
    return re.sub(r"https?://[^\s]+", "", text).strip()

PROMO_PRICE = re.compile(r"(?:\d+(?:[,.]\d+)?\s*(?:€|euros?)\s*(?:/\s*(?:mois|an|année)|par\s+(?:mois|an|année))?)", re.I)
PROMO_CONTEXT = re.compile(r"\b(?:abonnement|abonnez-vous|abonne-toi|s[’\x27]abonner|premium|offre promotionnelle)\b", re.I)
# The observed Audiomeans prefix has a parenthesized commercial explanation.
KNOWN_PROMO = re.compile(r"^\s*Attention,?\s+jusqu[’']au\s+\d{1,2}\s+\w+(?:\s+\d{4})?,?\s+l[’']abonnement\s+est\s+à\s+\d+(?:[,.]\d+)?\s*(?:€|euros?)\s*/\s*mois\s*\([^)]{0,500}\)\s*[.!–—-]?\s*", re.I)

def clean_description(raw):
    parser = PlainText()
    parser.feed(raw or "")
    parts = []
    for line in "".join(parser.parts).splitlines():
        line = re.sub(r"https?://[^\s]+", "", " ".join(line.split())).strip()
        line = KNOWN_PROMO.sub("", line)
        # Exact legacy interview preamble: remove only the commercial opening, not editorial paragraphs.
        line = re.sub(r'^Vous écoutez le podcast ["«]Les interviews Histoire["»], notre émission hebdomadaire gratuite pour tous\.\s*Abonnez-vous à ["«]Timeline 5\.000 ans d[’\x27]Histoire["»] et accédez à environ \d+ podcasts d[’\x27]1 heure pour seulement \d+(?:[,.]\d+)?\s*€\s*par mois sans pub\s*!\s*(?:Avec une nouvelle émission chaque semaine\s*:\s*)?', "", line, flags=re.I)
        # Discard only clearly promotional paragraphs; a historical price is not a promo.
        if PROMO_PRICE.search(line) and PROMO_CONTEXT.search(line):
            if re.match(r"^(?:attention[, !]|abonnez-vous|abonne-toi|profitez|offre|jusqu[’']au|l[’']abonnement|abonnement|soutenez|pour seulement|pour écouter|pour profiter)", line, re.I):
                # If mixed with editorial text, remove only the first promotional sentence.
                split = re.search(r"[!?]\s+|\.(?=\s+[A-ZÀ-Ü])", line)
                if split:
                    prefix = line[:split.end()]
                    if PROMO_PRICE.search(prefix) and PROMO_CONTEXT.search(prefix):
                        line = line[split.end():].strip()
                    else:
                        # Keep ambiguous mixed editorial text intact.
                        pass
                elif len(line) <= 320:
                    line = ""
        if line and not re.match(r"^Hébergé par Audiomeans\.", line, re.I):
            parts.append(line)
    text = "\n\n".join(parts)
    # Audiomeans appends this notice even when the description is on a single line.
    return re.sub(r"\s*Hébergé par Audiomeans\..*$", "", text, flags=re.I).strip()

def field(node, name):
    return node.findtext(name, default="").strip()

def blocked(node):
    return any(child.tag.rsplit("}", 1)[-1] == "block"
               and (child.text or "").strip().lower() in ("yes", "true", "1")
               for child in node)

def parse_duration(value):
    """RSS iTunes metadata: seconds, MM:SS or HH:MM:SS; reject invalid values."""
    value = (value or "").strip()
    if not re.fullmatch(r"\d{1,6}(?::\d{2}){0,2}", value):
        return None
    parts = [int(p) for p in value.split(":")]
    if any(p >= 60 for p in parts[1:]):
        return None
    seconds = sum(p * 60**i for i,p in enumerate(reversed(parts)))
    return seconds if 0 < seconds < 86400 else None

def duration_iso(seconds):
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return "PT" + (f"{hours}H" if hours else "") + (f"{minutes}M" if minutes else "") + (f"{secs}S" if secs else "")

def duration_label(seconds):
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return " ".join(part for part in (f"{hours} h" if hours else "", f"{minutes} min" if minutes else "", f"{secs} s" if secs else "") if part)

def duration_html(seconds):
    return f'Durée : <time datetime="{duration_iso(seconds)}">{duration_label(seconds)}</time>' if seconds else ""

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
        raw_description = field(item, "description")
        description = clean_description(raw_description)[:1600]
        if raw_description and not description:
            description = "Résumé non disponible. Retrouvez cet épisode sur Timeline Story."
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
        duration = parse_duration(field(item, "{http://www.itunes.com/dtds/podcast-1.0.dtd}duration"))
        episodes.setdefault(key, dict(id=key, title=title, description=description,
                                     date=date, link=link, duration=duration))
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

def normalize(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )).split())

def sequence_info(title):
    """Only explicit n/total markers; no guesses from dates or thematic matches."""
    before = re.match(r"^\s*(\d{1,3})\s*/\s*(\d{1,3})\s*[-–—:]?\s*(.+)$", title)
    after = re.match(r"^(.+?)\s*[-–—:]?\s+(\d{1,3})\s*/\s*(\d{1,3})(?:\s+et fin)?\s*$", title, re.I)
    if before:
        number, total, name = before.groups()
    elif after:
        name, number, total = after.groups()
    else:
        return None
    number,total = int(number),int(total)
    group = normalize(name)
    return (group,number,total) if group and 1 <= number <= total <= 100 and total >= 2 else None

def sequence_links(series, e, episodes):
    part = sequence_info(e["title"])
    if not part:
        return []
    group,number,total = part
    found = {}
    for candidate in episodes:
        other = sequence_info(candidate["title"])
        if other and other[0] == group and other[2] == total and other[1] != number:
            found.setdefault(other[1], []).append(candidate)
    return [(n, rows[0]) for n, rows in sorted(found.items()) if len(rows) == 1]

def episode_metadata(series, e):
    items = ["Accès public"]
    if e.get("duration"):
        items.append(duration_html(e["duration"]))
    part = sequence_info(e["title"])
    if part:
        items.append(f"Partie {part[1]} sur {part[2]}" if series == "5000ans" else f"Épisode {part[1]} sur {part[2]}")
    return items

def public_episode_schema(series, e):
    url = canonical(series, e["id"])
    item = {"@type":"PodcastEpisode","name":e["title"],"url":url,"isAccessibleForFree":True,
            "partOfSeries":{"@type":"PodcastSeries","name":FEEDS[series][0],"url":canonical(series)}}
    if e.get("duration"):
        item["duration"] = duration_iso(e["duration"])
    part = sequence_info(e["title"])
    if part:
        item["episodeNumber"] = part[1]
    return item

def premium_episode_schema(title):
    item = {"@type":"PodcastEpisode","name":title,"url":premium_url(title),"isAccessibleForFree":False,
            "partOfSeries":{"@type":"PodcastSeries","name":"5.000 ans d’Histoire – Premium"}}
    if PREMIUM_DURATIONS.get(title):
        item["duration"] = duration_iso(PREMIUM_DURATIONS[title])
    return item

def search_form(q="", period="", series=""):
    options = '<option value="">Toutes les périodes</option>' + "".join(
        f'<option value="{key}"{" selected" if key == period else ""}>{esc(label)}</option>'
        for key,(label,_) in PERIODS.items())
    series_options = '<option value="">Toutes les émissions</option>' + "".join(
        f'<option value="{key}"{" selected" if key == series else ""}>{esc(name)}</option>'
        for key,(name,_) in FEEDS.items())
    return f'''<form class="search-panel" action="/catalogue/recherche" method="get" role="search">
      <label class="sr-only" for="q">Sujet ou personnage historique</label>
      <input id="q" name="q" type="search" maxlength="160" placeholder="Napoléon, Vikings, Révolution…" value="{esc(q)}">
      <label class="sr-only" for="period">Période historique</label><select id="period" name="period">{options}</select>
      <label class="sr-only" for="series">Émission</label><select id="series" name="series">{series_options}</select>
      <button type="submit" class="button primary">Rechercher</button>
    </form>'''

def premium_panel():
    return '''<aside class="premium-panel"><div><p class="eyebrow gold">TIMELINE PREMIUM</p>
    <h2>Remontez le temps, sans interruption.</h2><p>Les grands récits en intégralité, sans publicité, le catalogue et les bonus réservés aux abonnés.</p></div>
    <a class="button premium" href="/premium.html">Découvrir les avantages Premium <span aria-hidden="true">→</span></a></aside>'''

STYLE = """
.premium-label{color:#f4cc78;font-weight:700}
:root{color-scheme:dark;--ink:#080f1e;--mid:#101d31;--card:#15233a;--blue:#166bf5;--light:#c8d6e8;--gold:#ffdf8a}
*{box-sizing:border-box}body{margin:0;background:var(--ink);color:#fff;font:16px/1.65 'DM Sans',system-ui,sans-serif}
a{color:inherit;text-decoration:none}a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #8cc4ff;outline-offset:3px}
header{border-bottom:1px solid #22314a;background:#0b1526}nav{max-width:1220px;margin:auto;padding:17px 30px;display:flex;align-items:center;gap:26px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:11px;margin-right:auto;font-size:19px;font-weight:700;letter-spacing:-.03em}.brand img{width:53px;height:53px;object-fit:contain}
nav>a:not(.brand){font-size:14px;color:var(--light)}nav>a:hover,footer a:hover{color:white}.nav-premium{background:var(--blue);color:white!important;padding:9px 16px;border-radius:6px}
main{width:min(1220px,100%);margin:auto;padding:40px 30px 60px}h1,h2,h3,p{margin:0}h1,h2,h3{line-height:1.16;letter-spacing:-.035em}h1{font-size:clamp(34px,5vw,64px);font-weight:750}h2{font-size:clamp(24px,3vw,34px);font-weight:700}h3{font-size:19px}
p{color:var(--light)}.eyebrow{font-size:12px;font-weight:700;letter-spacing:.13em;color:#83b8ff;margin-bottom:12px}.gold{color:var(--gold)}
.hero{padding:42px 0 34px;max-width:900px}.hero p:not(.eyebrow){font-size:19px;margin-top:16px;max-width:690px}
.search-panel{display:grid;grid-template-columns:minmax(200px,1.5fr) minmax(155px,1fr) minmax(155px,1fr) auto;gap:10px;padding:14px;background:#14223a;border:1px solid #283951;border-radius:12px;margin:10px 0 32px}
input,select,button{font:inherit}input,select{width:100%;min-width:0;background:#091425;color:white;border:1px solid #40536f;border-radius:7px;padding:13px 15px}input::placeholder{color:#a7b8d0}
.button{display:inline-flex;align-items:center;justify-content:center;gap:10px;border:0;border-radius:7px;padding:13px 20px;font-weight:700;white-space:normal;cursor:pointer;line-height:1.35;min-height:48px}
.primary{color:#fff;background:var(--blue)}.primary:hover,.nav-premium:hover{background:#0d4fd4}.secondary{border:1px solid #697b98;background:#15233a;color:white}
.sr-only{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.section-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:36px 0 18px}.section-head p{font-size:14px}
.series-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px}.series-card{display:flex;flex-direction:column;overflow:hidden;background:var(--card);border-radius:12px;border:1px solid #293d5b;transition:border-color .15s,transform .15s}.series-card:hover{border-color:#83b8ff;transform:translateY(-3px)}.series-card img{width:100%;aspect-ratio:1;display:block;object-fit:cover;background:#172b46}.series-body{padding:20px;display:flex;flex-direction:column;flex:1;gap:9px}.series-body p{font-size:14px;line-height:1.45}.series-link{font-size:14px;font-weight:700;color:#9ac8ff;margin-top:auto;padding-top:6px}
.chips{display:flex;gap:10px;flex-wrap:wrap;margin:15px 0 35px}.chip{padding:9px 16px;border:1px solid #40536f;background:#122038;border-radius:999px;font-size:14px}.chip:hover{background:#203a61;border-color:#82b5ff}
.breadcrumb{display:flex;gap:8px;align-items:center;font-size:14px;margin-bottom:24px;color:var(--light);flex-wrap:wrap}.breadcrumb a{color:#a7ccff}
.series-hero{display:grid;grid-template-columns:156px minmax(0,1fr);gap:28px;align-items:center;margin-bottom:28px}.series-hero img,.episode-cover{width:100%;aspect-ratio:1;border-radius:12px;object-fit:cover;box-shadow:0 12px 30px #0005}.series-hero p{margin-top:12px}
.episode-list{list-style:none;padding:0;margin:0;display:grid;gap:9px}.episode-row{display:flex;align-items:center;gap:16px;border:1px solid #243752;background:#111f34;padding:14px 18px;border-radius:8px}.episode-row:hover{border-color:#7bb3ff;background:#172b46}.episode-row img{width:56px;height:56px;object-fit:cover;border-radius:6px;flex:none}.episode-row .episode-text{flex:1;min-width:0}.episode-row strong{display:block;font-size:16px;line-height:1.4}.episode-row time,.episode-meta{font-size:13px;color:#b9c9de}.episode-row .excerpt{font-size:13px;margin-top:4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.arrow{color:#9ac8ff;font-size:22px}
.episode-hero{display:grid;grid-template-columns:minmax(140px,260px) minmax(0,1fr);gap:40px;align-items:center;padding:24px 0 40px}.episode-hero h1{font-size:clamp(32px,4vw,54px)}.episode-hero .episode-meta{margin-top:14px}.action-row{display:flex;flex-wrap:wrap;gap:12px;margin-top:25px}.episode-content{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(270px,1fr);gap:32px;align-items:start}.summary{padding:30px;background:var(--card);border:1px solid #2b3d58;border-radius:12px}.summary h2{margin-bottom:20px}.summary p{font-size:18px;line-height:1.8;color:#e3eaf5;overflow-wrap:anywhere;white-space:pre-line}
.premium-panel{display:flex;align-items:center;justify-content:space-between;gap:25px;margin-top:45px;padding:32px;border:1px solid #846d42;border-radius:13px;background:linear-gradient(120deg,#17263e,#1e2631)}.premium-panel h2{margin-bottom:10px}.premium-panel p:not(.eyebrow){max-width:650px}.premium{background:var(--gold);color:#172130;box-shadow:0 4px 20px #ffdf8a20}.premium:hover{background:#ffedb9}.episode-content .premium-panel{display:block;margin:0}.episode-content .premium-panel .button{margin-top:22px;width:100%}.episode-content .premium-panel h2{font-size:27px}
.pagination{display:flex;gap:12px;justify-content:center;align-items:center;flex-wrap:wrap;margin-top:25px}.notice{border:1px solid #846d42;border-radius:8px;padding:14px;margin:15px 0;color:#ffdf8a}.empty{padding:28px;background:var(--card);border-radius:10px}
footer{padding:26px 30px;border-top:1px solid #283951;color:var(--light);text-align:center;font-size:14px}footer a{margin:0 8px}
@media(max-width:900px){.series-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.search-panel{grid-template-columns:1fr 1fr}.search-panel input{grid-column:1/-1}.search-panel button{grid-column:1/-1}.episode-content{grid-template-columns:1fr}.premium-panel{align-items:flex-start;flex-direction:column}.episode-hero{grid-template-columns:180px 1fr;gap:24px}}
@media(max-width:560px){nav{padding:12px 16px;gap:12px}.brand{width:100%;font-size:18px}.brand img{height:40px;width:40px}nav>a:not(.brand){font-size:13px}main{padding:20px 16px 38px}.hero{padding:25px 0}.hero p:not(.eyebrow){font-size:16px}.search-panel{grid-template-columns:1fr;padding:10px;gap:9px}.series-grid{gap:10px}.series-body{padding:13px;gap:6px}.series-body h3{font-size:16px}.series-body p{font-size:12px}.series-link{font-size:12px}.series-hero{grid-template-columns:90px 1fr;gap:14px}.series-hero h1{font-size:30px}.episode-hero{grid-template-columns:1fr;gap:20px;padding:5px 0 24px}.episode-cover{width:160px}.episode-hero h1{font-size:34px}.action-row>.button{width:100%}.summary,.premium-panel{padding:22px}.summary p{font-size:16px}.episode-row{padding:12px;gap:11px}.episode-row img{width:44px;height:44px}.episode-row strong{font-size:14px}.section-head{display:block}.section-head p{margin-top:8px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
"""

def page(title, description, url, main, schema=None, noindex=False, premium=True, image=None):
    structured = ""
    if schema:
        value = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        structured = '<script type="application/ld+json">' + value + '</script>'
    robots = '<meta name="robots" content="noindex,follow">' if noindex else ""
    cover_meta = f'<meta property="og:image" content="{esc(ORIGIN + image)}">' if image else ""
    canonical_meta = "" if noindex else f'<link rel="canonical" href="{esc(url)}">'
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | Timeline Story</title><meta name="description" content="{esc(' '.join(description.split())[:160])}">
<link rel="icon" href="/favicon-32x32.png">{canonical_meta}{robots}{cover_meta}{structured}
<style>{STYLE}</style></head>
<body><header><nav aria-label="Navigation principale"><a class="brand" href="/"><img src="/TimelineStory.png" alt="">Timeline Story</a><a href="/podcasts.html">Podcasts</a><a href="/catalogue">Catalogue</a><a href="/catalogue/themes">Thèmes</a><a href="/premium.html" class="nav-premium">Premium</a></nav></header>
<main>{main}{premium_panel() if premium else ""}</main>
<footer><a href="/qui-sommes-nous.html">Qui sommes-nous ?</a> · <a href="/contact.html">Contact</a></footer></body></html>"""

def card(series):
    name = FEEDS[series][0]
    return f'<a class="series-card" href="/catalogue/{series}"><img src="{COVERS[series]}" alt="" width="360" height="360"><div class="series-body"><h3>{esc(name)}</h3><p>{esc(SERIES_DESC[series])}</p><span class="series-link">Explorer les épisodes →</span></div></a>'

def crumbs(series=None):
    return '<div class="breadcrumb"><a href="/catalogue">Catalogue</a>' + (f'<span aria-hidden="true">/</span><a href="/catalogue/{series}">{esc(FEEDS[series][0])}</a>' if series else "") + "</div>"

def render_index():
    items = "".join(card(s) for s in FEEDS)
    chips = "".join(f'<a class="chip" href="/catalogue/recherche?period={key}">{esc(label)}</a>' for key,(label,_) in PERIODS.items())
    body = '<section class="hero"><p class="eyebrow">TIMELINE STORY</p><h1>Explorez l’Histoire en podcasts.</h1><p>Un personnage, une époque, un événement ? Retrouvez les récits et les entretiens qui vous feront remonter le temps.</p></section>'
    body += search_form() + topic_navigation() + '<h2>Explorer par période</h2><div class="chips">' + chips + '</div><div class="section-head"><h2>Nos émissions historiques</h2></div><div class="series-grid">' + items + '</div>'
    return page("Catalogue des podcasts historiques", "Retrouvez les fiches des podcasts historiques de Timeline Story.", canonical(), body)

def date_label(date):
    if not date:
        return ""
    y,m,d = date.split("-")
    months = ("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
    return f'{int(d)} {months[int(m)-1]} {y}'

def episode_row(series, e, excerpt=False, include_cover=False):
    meta = " · ".join(([esc(FEEDS[series][0])] if include_cover else []) + episode_metadata(series,e) + ([f'<time datetime="{e["date"]}">{date_label(e["date"])}</time>'] if e["date"] else []))
    art = f'<img src="{COVERS[series]}" alt="" loading="lazy" width="56" height="56">' if include_cover else ""
    desc = f'<p class="excerpt">{esc(e["description"][:220])}{"…" if len(e["description"])>220 else ""}</p>' if excerpt else ""
    return f'<li><a class="episode-row" href="/catalogue/{series}/{e["id"]}">{art}<div class="episode-text"><div class="episode-meta">{meta}</div><strong>{esc(e["title"])}</strong>{desc}</div><span class="arrow" aria-hidden="true">→</span></a></li>'

def render_series(series, episodes):
    name = FEEDS[series][0]
    items = "".join(episode_row(series,e) for e in episodes)
    body = crumbs() + f'<section class="series-hero"><img src="{COVERS[series]}" alt="" width="200" height="200"><div><h1>{esc(name)}</h1><p>{esc(SERIES_DESC[series])}</p></div></section>'
    body += search_form(series=series) + f'<div class="section-head"><h2>Tous les épisodes</h2><p>{len(episodes)} épisodes disponibles</p></div><ul class="episode-list">{items}</ul>'
    return page(name, "Épisodes du podcast " + name, canonical(series), body,
                {"@context":"https://schema.org","@type":"PodcastSeries","name":name,"url":canonical(series),"image":ORIGIN+COVERS[series],"publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN}},image=COVERS[series])

def render_episode(series, e, episodes=()):
    name = FEEDS[series][0]
    url = canonical(series, e["id"])
    body = crumbs(series) + f'<section class="episode-hero"><img class="episode-cover" src="{COVERS[series]}" alt="{esc(name)}" width="260" height="260"><div><p class="eyebrow">{esc(name)}</p><h1>{esc(e["title"])}</h1>'
    meta = episode_metadata(series,e)
    if e["date"]:
        meta.append(f'Publié le <time datetime="{e["date"]}">{date_label(e["date"])}</time>')
    body += '<p class="episode-meta">' + ' · '.join(meta) + '</p>'
    body += f'<div class="action-row"><a class="button primary" href="{esc(e["link"] or ("/emission.html?id=" + series))}">Écouter le podcast ▶</a><a class="button secondary" href="/catalogue/{series}">Tous les épisodes</a></div></div></section>'
    body += f'<div class="episode-content"><article class="summary"><h2>À propos de cet épisode</h2><p>{esc(e["description"])}</p></article>{premium_panel()}</div>'
    schema = {"@context":"https://schema.org",**public_episode_schema(series,e),"description":e["description"],"image":ORIGIN+COVERS[series],
              "publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN},"inLanguage":"fr"}
    if e["date"]:
        schema["datePublished"] = e["date"]
    siblings = sequence_links(series,e,episodes)
    if siblings:
        body += '<div class="section-head"><h2>Autres parties de cette série</h2></div><ul class="episode-list">' + ''.join(episode_row(series,other) for _,other in siblings) + '</ul>'
        schema["mentions"] = [{"@type":"PodcastEpisode","name":other["title"],"url":canonical(series,other["id"])} for _,other in siblings]
    themes = [slug for slug in TOPICS if editorial_decision(slug,e["title"]) is True or (editorial_decision(slug,e["title"]) is None and TOPIC_PATTERNS[slug].search(normalize(e["title"])))]
    if themes:
        body += '<div class="section-head"><h2>Sur le même thème</h2></div><div class="chips">' + ''.join(f'<a class="chip" href="/catalogue/themes/{slug}">{esc(TOPICS[slug][0])}</a>' for slug in themes) + '</div>'
        schema["about"] = [{"@type":"Thing","name":TOPICS[slug][0]} for slug in themes]
    return page(e["title"], e["description"], url, body, schema, premium=False,image=COVERS[series])

def search_episodes(q, period, series, sources):
    terms = [t for t in normalize(q).split() if t not in {"le","la","les","de","du","des","d","l","un","une","et","en","sur"}]
    pattern = PERIODS[period][1] if period else None
    results = []
    for key, episodes in sources.items():
        if series and key != series:
            continue
        for e in episodes:
            title = normalize(e["title"])
            desc = normalize(e["description"])
            text = title + " " + desc
            if pattern and not re.search(pattern,text):
                continue
            if not all(term in text for term in terms):
                continue
            score = sum(3 if term in title else 1 for term in terms)
            if terms and " ".join(terms) in title:
                score += 4
            results.append((score,key,e))
    return sorted(results,key=lambda r:(r[0],r[2]["date"],r[2]["id"]),reverse=True)


def topic_url(slug=""):
    return ORIGIN + "/catalogue/themes" + ("/" + slug if slug else "")

def topic_navigation(exclude=""):
    links = "".join(f'<a class="chip" href="/catalogue/themes/{slug}">{esc(name)}</a>'
                    for slug,(name,_,_) in TOPICS.items() if slug != exclude)
    return '<section><div class="section-head"><h2>Explorer par thème</h2><a class="series-link" href="/catalogue/themes">Tous les thèmes →</a></div><div class="chips">' + links + '</div></section>'

def render_topics_index():
    items = "".join(f'<li><a class="episode-row" href="/catalogue/themes/{slug}"><div class="episode-text"><strong>{esc(name)}</strong><p class="excerpt">{esc(desc)}</p></div><span class="arrow" aria-hidden="true">→</span></a></li>'
                    for slug,(name,desc,_) in TOPICS.items())
    body = crumbs() + '<section class="hero"><p class="eyebrow">CATALOGUE THÉMATIQUE</p><h1>Les grands thèmes de l’Histoire</h1><p>Choisissez un personnage, une civilisation ou une époque. Les sélections sont actualisées à partir des résumés publics de nos podcasts.</p></section>'
    body += '<ul class="episode-list">' + items + '</ul>' + search_form()
    schema = {"@context":"https://schema.org","@type":"CollectionPage","name":"Les grands thèmes de l’Histoire","url":topic_url(),"inLanguage":"fr","mainEntity":{"@type":"ItemList","itemListElement":[{"@type":"ListItem","position":i,"name":v[0],"url":topic_url(s)} for i,(s,v) in enumerate(TOPICS.items(),1)]}}
    return page("Les grands thèmes de l’Histoire en podcasts","Explorez les podcasts de Timeline Story par personnage, époque ou grande civilisation.",topic_url(),body,schema)

def public_sources(selected=None):
    sources, unavailable = {}, []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(get_feed,key):key for key in (selected if selected is not None else FEEDS)}
        for fut in as_completed(futures):
            key = futures[fut]
            try:
                sources[key] = fut.result()
            except Exception:
                unavailable.append(key)
    return sources, unavailable


def historical_series_decision(slug, raw_title, title):
    if slug in ("louis-xiv", "moyen-age") and re.match(r"^(?:l )?histoire de france\b", title):
        if slug == "louis-xiv":
            return bool(re.search(r"\b(?:la france baroque|le siecle des lumieres|le siecle de louis xiv)\b", title))
        number = re.search(r"\b(\d{1,2})\s*/\s*37\b", raw_title)
        return bool(number and 4 <= int(number.group(1)) <= 21)
    if slug == "rome-antique" and re.match(r"^(?:le )?theatre\b", title):
        return bool(re.search(r"\b(?:la musique a rome|comedie et tragedie a rome)\b", title))
    return None

def editorial_decision(slug, raw_title):
    title = normalize(raw_title)
    if slug in TOPIC_EXCLUSIONS and re.search(TOPIC_EXCLUSIONS[slug],title):
        return False
    series = historical_series_decision(slug,raw_title,title)
    if series is not None:
        return series
    if any(re.search(pattern,title) for _,pattern in TOPIC_EDITORIAL.get(slug,[])):
        return True
    return None

def premium_key(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()[:24]

def premium_url(title):
    return ORIGIN + "/catalogue/premium/" + premium_key(title)

def premium_topic_titles(slug):
    return list(dict.fromkeys(t for t in PREMIUM_BY_TOPIC.get(slug,[]) if premium_key(t) in PREMIUM_TITLES))

def archive_references(slug, results, premium_titles):
    titles = [normalize(e["title"]) for _,_,e in results] + [normalize(t) for t in premium_titles]
    return [label for label,pattern in TOPIC_EDITORIAL.get(slug,[])
            if not any(re.search(pattern,title) for title in titles)]

def premium_row(title):
    duration = duration_html(PREMIUM_DURATIONS.get(title))
    meta = '<span class="premium-label">Premium · Réservé aux abonnés</span>' + (' · ' + duration if duration else '')
    return f'<li><a class="episode-row" href="/catalogue/premium/{premium_key(title)}"><img src="{COVERS["5000ans"]}" alt="" loading="lazy" width="56" height="56"><div class="episode-text"><div class="episode-meta">{meta}</div><strong>{esc(title)}</strong><p class="excerpt">Consulter les modalités d’accès à cette émission.</p></div><span class="arrow" aria-hidden="true">→</span></a></li>'

def render_premium_episode(title):
    url = premium_url(title)
    themes = "".join(f'<a class="chip" href="/catalogue/themes/{slug}">{esc(TOPICS[slug][0])}</a>' for slug in TOPICS if title in premium_topic_titles(slug))
    duration = duration_html(PREMIUM_DURATIONS.get(title))
    meta = '<p class="episode-meta">Réservé aux abonnés Premium' + (' · ' + duration if duration else '') + '</p>'
    body = crumbs() + f'<section class="episode-hero"><img class="episode-cover" src="{COVERS["5000ans"]}" alt="" width="260" height="260"><div><p class="eyebrow gold">TIMELINE STORY PREMIUM</p><h1>{esc(title)}</h1>{meta}<p>Cette émission figure au catalogue Premium de Timeline Story. Son écoute est réservée aux abonnés.</p><div class="action-row"><a class="button premium" href="/premium.html">Devenir abonné Premium →</a><a class="button secondary" href="/abonnement.html">Déjà abonné ? Écouter</a></div></div></section><div class="chips">{themes}</div>'
    schema = {"@context":"https://schema.org",**premium_episode_schema(title),"inLanguage":"fr","publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN},"about":[{"@type":"Thing","name":TOPICS[slug][0]} for slug in TOPICS if title in premium_topic_titles(slug)]}
    return page(title,"Émission réservée aux abonnés Timeline Story Premium.",url,body,schema,premium=False,image=COVERS["5000ans"])

def topic_episodes(slug, sources):
    pattern = TOPIC_PATTERNS[slug]
    results = []
    for key, episodes in sources.items():
        for e in episodes:
            title, desc = normalize(e["title"]), normalize(e["description"])
            decision = editorial_decision(slug,e["title"])
            if decision is False:
                continue
            title_matches, desc_matches = pattern.findall(title), pattern.findall(desc)
            if decision is True or title_matches or len(desc_matches) >= 2:
                score = (2 if decision is True else 0) + (10 if title_matches else 0) + min(3,len(desc_matches))
                results.append((score,key,e))
    return sorted(results,key=lambda r:(r[0],r[2]["date"],r[2]["id"],r[1]),reverse=True)

def render_topic(slug, sources, unavailable):
    name, desc, _ = TOPICS[slug]
    url = topic_url(slug)
    results = topic_episodes(slug,sources)
    premium_titles = premium_topic_titles(slug)
    archives = archive_references(slug,results,premium_titles)
    body = crumbs() + f'<div class="breadcrumb"><a href="/catalogue/themes">Tous les thèmes</a> / {esc(name)}</div><section class="hero"><p class="eyebrow">PODCASTS D’HISTOIRE</p><h1>{esc(name)}</h1><p>{esc(desc)}</p></section>'
    if unavailable:
        body += '<p class="notice">Certaines émissions sont temporairement indisponibles. Retrouvez les résultats accessibles ci-dessous ou réessayez plus tard.</p>'
    if premium_titles or archives:
        body += '<div class="chips">' + (f'<a class="chip premium-label" href="#episodes-premium">{len(premium_titles)} émission{"s" if len(premium_titles)!=1 else ""} Premium ↓</a>' if premium_titles else "") + (f'<a class="chip" href="#references-archives">{len(archives)} référence{"s" if len(archives)!=1 else ""} d’archives ↓</a>' if archives else "") + '</div>'
    body += f'<div class="section-head"><h2>Les épisodes du catalogue public</h2><p>{len(results)} résultat{"s" if len(results)!=1 else ""}</p></div>'
    body += '<p>Sélection éditoriale complétée par les titres et résumés publics. Les intégrales et bonus Premium figurent séparément.</p>'
    if results:
        body += '<ul class="episode-list">' + "".join(episode_row(key,e,True,True) for _,key,e in results) + '</ul>'
    else:
        body += '<div class="empty"><p>Aucun épisode correspondant pour le moment. Explorez les autres thèmes ou utilisez la recherche.</p></div>'
    if premium_titles:
        body += f'<div class="section-head" id="episodes-premium"><h2>Émissions réservées aux abonnés Premium</h2><p>{len(premium_titles)} titre{"s" if len(premium_titles)!=1 else ""}</p></div><ul class="episode-list">' + "".join(premium_row(t) for t in premium_titles) + '</ul><p><a class="button premium" href="/premium.html">Découvrir Timeline Story Premium →</a></p>'
    if archives:
        body += '<div class="section-head" id="references-archives"><h2>Autres références d’archives</h2></div><p>Ces titres ont été sélectionnés par la rédaction ; leur disponibilité et leur mode d’accès restent à confirmer.</p><ul class="episode-list">' + "".join(f'<li><div class="episode-row"><div class="episode-text"><div class="episode-meta">Accès à confirmer</div><strong>{esc(t)}</strong></div></div></li>' for t in archives) + '</ul><p><a class="series-link" href="/contact.html">Contacter Timeline Story pour retrouver un épisode →</a></p>'
    body += topic_navigation(slug) + search_form()
    schema = {"@context":"https://schema.org","@type":"CollectionPage","name":name+" – podcasts d’Histoire","description":desc,"url":url,"inLanguage":"fr","publisher":{"@type":"Organization","name":"Timeline Story","url":ORIGIN},"mainEntity":{"@type":"ItemList","numberOfItems":len(results),"itemListElement":[{"@type":"ListItem","position":i,"item":public_episode_schema(key,e)} for i,(_,key,e) in enumerate(results,1)]}}
    items = schema["mainEntity"]["itemListElement"]
    for title in premium_titles:
        items.append({"@type":"ListItem","position":len(items)+1,"item":premium_episode_schema(title)})
    schema["mainEntity"]["numberOfItems"] = len(items)
    return page(name+" – podcasts d’Histoire",desc,url,body,schema,noindex=len(items)<TOPIC_MIN_EPISODES and not unavailable)

def sitemap_topics(sources):
    root = ET.Element("{"+XML_NS+"}urlset")
    urls = [topic_url()] + [topic_url(slug) for slug in TOPICS if len(topic_episodes(slug,sources)) + len(premium_topic_titles(slug)) >= TOPIC_MIN_EPISODES] + [premium_url(t) for t in PREMIUM_TITLES.values()]
    for url in urls:
        node = ET.SubElement(root, "{"+XML_NS+"}url")
        ET.SubElement(node, "{"+XML_NS+"}loc").text = url
    return xml_doc(root)

def render_search(q, period, series, page_num):
    sources, unavailable = public_sources([series] if series else None)
    results = search_episodes(q, period, series, sources)
    per_page = 30
    pages = max(1,(len(results)+per_page-1)//per_page)
    page_num = min(max(1,page_num),pages)
    body = crumbs() + '<section class="hero"><h1>Rechercher dans le catalogue</h1><p>Retrouvez un sujet ou un personnage à partir des résumés publics des épisodes.</p></section>' + search_form(q,period,series)
    if unavailable:
        body += '<p class="notice">Certaines émissions sont temporairement indisponibles. Les résultats disponibles restent affichés.</p>'
    if period:
        body += '<p>La sélection par période repose sur les mots-clés historiques présents dans les titres et résumés.</p>'
    body += f'<div class="section-head"><h2>{len(results)} résultat{"s" if len(results)!=1 else ""}</h2><p>Page {page_num} sur {pages}</p></div>'
    if results:
        body += '<ul class="episode-list">' + "".join(episode_row(key,e,True,True) for _,key,e in results[(page_num-1)*per_page:page_num*per_page]) + '</ul>'
    else:
        body += '<div class="empty"><p>Aucun épisode trouvé. Essayez un autre mot-clé ou élargissez la période.</p></div>'
    if pages>1:
        body += '<nav class="pagination" aria-label="Pages de résultats">'
        for label,n in (("← Précédent",page_num-1),("Suivant →",page_num+1)):
            if 1<=n<=pages:
                href="/catalogue/recherche?"+urlencode({"q":q,"period":period,"series":series,"page":n})
                body += f'<a class="button secondary" href="{esc(href)}">{label}</a>'
        body += "</nav>"
    return (200 if sources else 503), page("Recherche dans le catalogue","Rechercher un épisode historique",canonical(),body,noindex=True)


def xml_doc(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)

def sitemap_index():
    root = ET.Element("{"+XML_NS+"}sitemapindex")
    for series in (*FEEDS, "themes"):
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
    if mode == "premium-episode":
        title = PREMIUM_TITLES.get(episode)
        if title is None:
            return 404, "text/plain", "Épisode introuvable"
        return 200, "text/html", render_premium_episode(title)
    if mode == "topics":
        return 200, "text/html", render_topics_index()
    if mode == "topic":
        slug = query.get("topic", [""])[0]
        if slug not in TOPICS:
            return 404, "text/plain", "Thème introuvable"
        sources, unavailable = public_sources()
        return (503 if unavailable else 200), "text/html", render_topic(slug,sources,unavailable)
    if mode == "sitemap-topics":
        sources, unavailable = public_sources()
        if unavailable:
            return 503, "text/plain", "Catalogue temporairement indisponible."
        return 200, "application/xml", sitemap_topics(sources)
    if mode == "search":
        q = query.get("q", [""])[0][:160].strip()
        period = query.get("period", [""])[0]
        if period not in PERIODS:
            period = ""
        if series not in FEEDS:
            series = ""
        try:
            page_num = int(query.get("page", ["1"])[0][:8])
        except ValueError:
            page_num = 1
        status, body = render_search(q,period,series,page_num)
        return status, "text/html", body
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
    return 200, "text/html", render_episode(series, match, episodes)

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve(False)

    def do_HEAD(self):
        self.serve(True)

    def serve(self, head_only):
        query = parse_qs(urlsplit(self.path).query)
        status, content_type, body = respond(query)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=0, s-maxage=3600, stale-while-revalidate=3600" if status == 200 and query.get("mode", [""])[0] != "search" else "no-store")
        if status == 503:
            self.send_header("Retry-After", "300")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)
