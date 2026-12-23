#!/usr/bin/env python3
"""C-UAS and camera-drone catalogue for the site (added 14 Dec 2026).

Reads every maker in pro_sources.py and writes docs/cuas.json and docs/commercial.json
in the same shape as docs/products.json. Most of these makers have no web shop, so:
  1. a shop (Shopify / WooCommerce) is read with prices when the maker has one,
  2. otherwise product pages are found in the maker's sitemap (or home-page links),
     and each page's title, picture and description are read,
  3. seed products from pro_sources.py are always included (matched to a product page).
Pages already read are reused for 3 days, so a normal run only reads the sitemaps.
Runs at most once an hour (it is called from every 10-minute run of update.yml);
pass --force to run anyway, or source keys to test a few makers.
"""
import json, os, re, sys, time, datetime, threading
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor, wait

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scrape as S  # noqa: E402  (parse_amount, clean, img_of, FALLBACK_RATES)
from pro_sources import CUAS, COMMERCIAL  # noqa: E402
import pro_curate as P  # noqa: E402  (cleaning rules)

try:
    from curl_cffi import requests as creq
except Exception:  # pragma: no cover
    creq = None
import requests

ROOT = S.ROOT
OUT = {"cuas": os.path.join(ROOT, "docs", "cuas.json"), "cam": os.path.join(ROOT, "docs", "commercial.json")}
OSLO = S.OSLO
EVERY_MIN = 55          # minutes between real runs
GLOBAL_LIMIT = 14 * 60  # seconds for the whole run
SITE_LIMIT = 150        # seconds per maker
BROWSER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pro_browser.json")
REUSE_DAYS = 3

# ---------------------------------------------------------------- http
_BAD_CERT = set()  # hosts with a broken certificate chain that browsers accept anyway


def fetch(url, want_json=False, timeout=15):
    if creq is not None:
        host = urlparse(url).netloc
        try:
            r = creq.get(url, headers=S.HEADERS, impersonate="chrome", timeout=timeout, allow_redirects=True, verify=host not in _BAD_CERT)
        except Exception as e:
            if not re.search(r"SSL|certificate|TLS", str(e)) or host in _BAD_CERT:
                raise
            _BAD_CERT.add(host)  # public product pages only, nothing is sent: read them anyway
            r = creq.get(url, headers=S.HEADERS, impersonate="chrome", timeout=timeout, allow_redirects=True, verify=False)
    else:
        r = requests.get(url, headers=S.HEADERS, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    if want_json:
        return r.json()
    ct = (r.headers.get("content-type") or "").lower()
    if "pdf" in ct or "image/" in ct:
        raise RuntimeError("not a page")
    return r.text


# ---------------------------------------------------------------- words
CUAS_SUBS = [  # key, regex (title + description + url)
    ("remoteid", r"remote ?id\b|rid receiver|broadcast id|asd-stan|f3411"),
    ("acoustic", r"acoustic|microphone|sound sensor|audio sensor|акустич"),
    ("radar", r"radar|радар|\bmimo\b|doppler"),
    ("rf", r"\brf\b|radio ?frequency|spectrum|direction[- ]find|passive (rf )?detection|signal (detection|intelligence)|sigint|comint|rf sensor|rf detect|радіочаст|радиочаст|детектор|detector"),
    ("visual", r"electro[- ]?optic|\beo/?ir\b|\beo\b|infrared|thermal|camera|optronic|optical (detection|tracking)|lidar|тепловиз"),
    ("jammer", r"jamm|jamming|disrupt|inhibitor|\bew\b|electronic (warfare|attack|countermeasure)|\bdefeat (system|device)|глуш|подавит|придушувач|\bр[еэ]б\b|dronegun|drone gun|anti-drone (gun|rifle)"),
    ("interceptor", r"interceptor|intercept drone|hunter drone|drone ?hunter|kinetic drone|anti-drone drone|loitering intercept|перехоплюв|перехватчик"),
    ("shotgun", r"shotgun|shot ?shell|12 ?(ga|gauge)|cartridge|anti-drone (ammo|ammunition|round)|drone (ammo|ammunition|round)|дроб"),
    ("laser", r"laser|high[- ]energy (laser|weapon)|directed energy|\bhel\b|лазер"),
    ("microwave", r"microwave|\bhpm\b|\bhpem\b|electromagnetic pulse|мікрохв|микроволн"),
    ("40mm", r"\b40 ?mm\b|\b40 ?x ?(46|51|53)\b|\b130/40"),
    ("guns", r"cannon|\b(30|35|25|20|12[.,]7) ?mm\b|gun turret|weapon station|\brws\b|machine gun|air ?burst|smart sight|fire control|turret"),
    ("missiles", r"missile|rocket|\bapkws\b|surface-to-air|ракет"),
    ("nets", r"\bnet ?(gun|cannon|capture|launcher)|netgun|capture net|\bnets?\b.*capture|parachute|сетк|сітк"),
    ("cyber", r"takeover|take-over|take over|cyber|protocol (manipulation|exploit)|spoof|safe landing|hijack|mitigat\w* by control"),
    ("c2", r"command[- ](and|&)[- ]control|\bc2\b|\bc4i\b|battle management|c-uas (software|c2)"),
]
CUAS_SUBS = [(k, re.compile(r, re.I)) for k, r in CUAS_SUBS]
DETECT = {"radar", "acoustic", "rf", "visual", "remoteid"}
COUNTER = {"jammer", "interceptor", "shotgun", "laser", "microwave", "40mm", "guns", "missiles", "nets", "cyber"}
CUAS_TOPIC = re.compile(r"counter[- ]?(s?uas|uav|drone|rpas)|c[- ]?s?uas|anti[- ]?(drone|uav)|drone (detection|defen[cs]e|mitigation|jamm|protection|neutrali|threat|security)|"
                        r"(uas|uav|drone)s? (detect|defeat|neutrali|mitigat|jamm|intercept)|detect\w* (of )?(small )?(drones|uas|uav)|airspace security|"
                        r"remote ?id|протидр|антидрон|протидії бпла|противодейств\w* бпла|подавител|перехоплюв", re.I)
DRONE_WORD = re.compile(r"drone|\buas\b|\buav|unmanned|rpas|multicopter|multirotor|quadcopter|copter|vtol|fixed[- ]wing|aircraft|дрон|бпла|бпла|коптер", re.I)

CAM_USES = [
    ("agri", r"agricultur|spray|crop|farm|spreading|agras|plant protection|orchard"),
    ("cargo", r"delivery|cargo|logistic|heavy[- ]?lift|payload capacity of \d{2}|flycart|winch|transport"),
    ("cinema", r"cinema|cinemat|film|broadcast|hollywood|\bred (komodo|v-raptor)|alexa|cine ?lift|movie|\bx8\b"),
    ("mapping", r"mapping|survey|photogrammetr|lidar|\bgis\b|orthomosaic|\brtk\b|\bppk\b|geospatial|corridor|fixed[- ]wing|vtol"),
    ("security", r"public safety|police|first responder|law enforcement|security|surveillance|defen[cs]e|military|tactical|\bisr\b|reconnaissance|search and rescue|\bsar\b|border|patrol"),
    ("inspection", r"inspection|industrial|enterprise|infrastructure|confined space|indoor|\bdock\b|drone[- ]in[- ]a[- ]box|asset|utility|utilities|wind turbine|oil (and|&) gas|mining|power line|thermal"),
]
CAM_USES = [(k, re.compile(r, re.I)) for k, r in CAM_USES]
ACCESSORY = re.compile(r"\b(gimbals?|payloads?|zoom|repeater|digital radio|ground ?control ?station|gcs|launch(ing)? system|launcher|kit|pdb|power distribution|led|software|batter(y|ies)|propellers?|props?|charg(er|ing)|case|bag|backpack|cables?|strap|nd ?filters?|filter set|landing (gear|pad)|guard|spare|parts?|mount|holder|sticker|skin|hub|adapter|sd card|memory card|lanyard|care refresh|insurance|warranty|gift card|remote controller|controller|goggles?|t-?shirt|hat|cap|hoodie|manual|antenna|motor|arm|shell|cover|screen protector|power bank|tripod|car charger)\b", re.I)
FPV_ITEM = re.compile(r"\bfpv\b|whoop|freestyle|\bbnf\b|\bpnp\b|\brtf\b|tinyhawk|mobula|meteor|nazgul|avata|cinewhoop|toothpick|racing", re.I)
CINELIFT = re.compile(r"cine ?lift|x8\b|octo|heavy ?lift|thicc|siccario|qav-?pro|money ?shot|banggod|\bhl\b|red komodo", re.I)

BAD_PATH = re.compile(r"/(blog|blogs|news|newsroom|news-events|news-and-events|uas-incidents[\w-]*|incidents|events-and-exhibitions|exhibitions?|product-variations?|panier|boutique|mon-compte|my-account|wishlist|contact-us|referral\w*|[\w-]*-referral|webinars?|guides?|brochures?|markets?|sectors?|industries|use-cases?|glossary|customer-stories|casestudies|factsheets|white-?papers?|contracts|campaigns|"
                      r"download-center|open-role|open-roles|params|academy|press-releases?\w*|news-archive|integrations?[\w-]*|attachments|accessories|technical-documentation|buy|specs|"
                      r"knowledge\w*|learn|training|updates|announcements|the-counter-drone-zone|real-shots|comparison|compare|press|media|events?|webinars?|careers?|jobs?|about|about-us|company|contact|privacy|terms|cookie|legal|imprint|impressum|tag|tags|category|categories|author|investors?|"
                      r"support|downloads?|faq|case-stud(y|ies)|whitepapers?|login|cart|checkout|account|search|feed|wp-content|wp-json|team|leadership|partners?|history|sustainability|"
                      r"library|resources|insights|articles?|stories|story|video|videos|gallery|podcast|newsletter|sitemap|policy|policies|cdn-cgi|page/\d|publications?|awards?)(/|$)", re.I)
PRODUCT_PATH = re.compile(r"/([a-z0-9]+-)*(products?|produkte?|produits?|prodotti|productos|solutions?|systems?|portfolio|catalog(ue)?|katalog|equipment|platforms?|drones?|uas|uavs?|"
                          r"c-?uas|counter-?(uas|drone|uav)s?|anti-?drones?|capabilities|offerings?|shop|store|item|series|technology|technologies|defen[cs]e|security|"
                          r"product-category|produkcziya|produktsiya|vyroby|vyrobky|catalog)/[^?#]+", re.I)
LANG_SEG = re.compile(r"^/(de|fr|es|it|ru|uk|ua|zh|cn|zh-cn|zh-hans|zh-hant|ja|jp|ko|kr|ar|tr|pl|pt|pt-br|nl|sv|fi|da|no|nb|cs|cz|he|lt|lv|et|el|hu|ro|sk|sl|th|vi|id|ms|hi|fa)(-[a-z]{2})?(/|$)", re.I)
CAM_ONLY_BAD = re.compile(r"/(solutions?|industr(y|ies)|applications?|use-cases?|sectors?|markets?|daas|services?)(/|$)", re.I)
MODEL = re.compile(r"\d|\b[A-Z]{2,}|™|®|\b[A-Z][a-z]+[A-Z]|[A-Z]-[A-Z]")
NEWSY = re.compile(r"\b(launch(es|ed)?|announc\w*|joins?|partner(s|ship)?|opens?|supports?|deploy(s|ed)|kills?|attacks?|strikes?|halts?|demonstrat\w*|successful|wins?|awarded|contracts?|selected|unveil\w*|showcase|exhibit\w*|"
                   r"webinar|press|how to|what is|why|guide|tips|compar\w*|vs\.?|regulations?|registration|certification|academy|summit|expo|insights?|real shots|e-?book|playbook|case study|story|"
                   r"coming soon|open role|about|thank you|how we|leveraging|specifications?|archives?|work at|youtube|test|privacy|polic(y|ies)|program(me)?|safeguard|disclosure|"
                   r"buy|careers?|rentals?|research|suite|faq|videos?|downloads?|where to buy|help( center)?|data act|library|resell\w*|distribution|featured|category|drones? (in|for)|discount\w*|services?|faster|days?|show|demo|conference|events?|applications|coverage|quality|mission|\b20[12]\d\b|glossary|award\w*|footage|introduc\w*|updates?|integrat\w*|features|subscriptions?|flight ready|pick your|threats|evolving|"
                   r"slot|casino|gacor|mahjong|togel|poker)\b|[?!]", re.I)
GENERIC_WORDS = set("""a an and the for of with to in on by our your all new next gen generation
counter anti drone drones c-uas cuas uas uav uavs suas unmanned aerial aircraft system systems radar radars detection detect detector detectors
defence defense advanced precision tracking tracker airborne military national airspace bases base restricted formidable coastal surveillance
protection protect solution solutions technology technologies rf radio frequency sensor sensors remote id identification enhanced mitigation
neutralisation neutralization neutralizer jamming jammer jammers platform platforms critical infrastructure security secure through gain decision
advantage small capability capabilities airport airports prison prisons maritime portable handheld tactical mobile fixed vehicle vehicle-mounted
integrated layered multi-sensor multi sensor software intelligence intelligent offshore dismounted capabilities cuxs about coastline aerial threat perimeter kontakt defeat how we deliver
specifications autonomy classification vehicles vessels marketplace media library thank you hardware golden leveraging daas aerospace vip passive
road pipeline monitoring wildfire prevention response assets careers targeting precision fire data link extension power line radio make
lidar photogrammetry construction reconnaissance survey surveys dam mine mines quarries mining information policy vulnerability disclosure official website website
law enforcement energy prison prisons compounds border borders ports port universities university stadiums stadium
utilities oil gas corporations corporate executives executive government governments infrastructures special forces public venues venue
home archives archive panier boutique compte mon my wishlist contact us portfolio accueil download downloads brochure brochures markets market
resources bio page flight portal slider vertical account guides guide reports report referral webinars compliance monitor your airspace traffic
management violations database city trailer fixed site portable kit kits sectors sector industry industries deep strike force readiness persistent overview c2 c4i fleet management powered ai-powered command control 3d counter-uas counter-drone counter-uav anti-drone anti-uav c-uas ai autonomous mitigation effector effectors interceptor interceptors laser
weapon weapons smart gps camera cameras video mapping lidar inspection thermal survey surveying professional industrial enterprise commercial
consumer mini compact foldable beginner kids toy remote-control control controlled quadcopter quadcopters multirotor vtol fixed-wing hybrid
heavy lift heavy-lift delivery cargo agriculture agricultural spraying sprayer police public safety first responder responders isr long range
long-range endurance hd 4k 8k series family product products range kit kits station stations dock docking box hangar""".split())

PLURAL_CAT = re.compile(r"\b(drones|solutions|services|systems for|products|applications|industries|uavs|radars|sensors|jammers|technologies|inhibitors|platforms|series)\b", re.I)
START_BAD = re.compile(r"^(the |our |your |how |why |what |when |get |discover|explore|meet |introducing|order |shop |buy |learn|protect|stop |keep |detect,|beyond |rising |smart and|looking|share |"
                       r"customi[sz]e|launch|fully|ndaa|great things|more than|built |american|us-compliant|blue uas|drone (detection|services|delivery|mapping|solutions|as a)|"
                       r"(counter|anti)-?\s?(uas|drone|uav)s? (for|solutions|systems for)|coastal|critical|airport|prison|military|police|maritime|border|vip )", re.I)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def product_name(name, url, maker, mode, kind, subs_ok=False):
    """A product-like name for a discovered page, or None."""
    n = re.sub(r"\s+", " ", re.sub(r"[\u3164\u2800\u200b-\u200d\ufeff]", " ", name or "")).strip(" -|·")
    w = n.split()
    if len(w) >= 2 and len(w) % 2 == 0 and " ".join(w[:len(w)//2]).lower() == " ".join(w[len(w)//2:]).lower():
        n = " ".join(w[:len(w)//2])
    if re.fullmatch(r"(?:\S ){3,}\S", n):  # "L e m u r s", "P D 4 B - M"
        n = n.replace(" ", "")
    n = re.split(r"(?<=\w)\.\s|:\s|\s[–—|]\s", n)[0].strip()
    first = re.split(r"[\s(]", maker)[0]
    if len(first) >= 3:
        n = re.sub(r"\s*[-|–]\s*" + re.escape(first) + r"\b.*$", "", n, flags=re.I).strip() or n
    if "_" in n or re.search(r"removebg|\.(jpe?g|png|webp)$|^\d+\s?kg$|\d{3,4}x\d{3,4}", n, re.I) or re.fullmatch(r"[a-z0-9]+([.-][a-z0-9]+)+", n):
        return None
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    slug = re.sub(r"\.(html?|php|aspx?)$", "", slug)
    codes = [t.upper() for t in re.split(r"[-_]", slug) if re.match(r"^([a-z]{1,4}\d|\d+[a-z])", t, re.I) and len(t) <= 10]
    bad = (not n or GENERIC_TITLE.match(n) or len(n.split()) > 8 or NEWSY.search(n) or NEWSY.search(re.sub(r"([a-z])([A-Z])", r"\1 \2", n)) or START_BAD.search(n) or CJK.search(n)
           or NORM(n) == NORM(maker) or NORM(n) in NORM(maker) or (PLURAL_CAT.search(n) and not re.search(r"\d", n))
           or (len(n.split()) > 6 and not re.search(r"\d", n)) or len(n) < 3
           or (len(n.split()) >= 3 and n.upper() == n and not re.search(r"\d", n))
           or all(re.sub(r"[^\w-]", "", t.lower()) in GENERIC_WORDS or not re.sub(r"[^\w-]", "", t) for t in re.sub(r"([a-z])([A-Z])", r"\1 \2", n).split()))
    words = [t for t in re.split(r"[-_]", slug) if t]
    if bad and not codes and kind in ("s", "f") and 1 <= len(words) <= 3 and not all(w.lower() in GENERIC_WORDS for w in words) \
            and len("".join(words)) >= 3 and re.search(r"[a-z]{2}", slug, re.I) and len(slug) <= 30 \
            and not NEWSY.search(" ".join(words)) and not BAD_PATH.search("/" + slug + "/"):
        n, bad = " ".join(w.upper() if len(w) <= 3 or re.search(r"\d", w) else w.capitalize() for w in words), False
        return n if mode == "cuas" or MODEL.search(n) else None
    if bad:
        if not codes:
            return None
        n = " ".join(codes)
    if codes and not any(NORM(c) in NORM(n) for c in codes):
        n = codes[0] + (" " + n if len(n.split()) <= 4 and not bad else "")
    if len(n) < 3 or re.fullmatch(r"[\d\W]+", n) or any(len(t) > 18 and not re.search(r"[a-z][A-Z]", t) for t in n.split()):
        return None
    if MODEL.search(n):
        return n
    if mode == "cuas" and kind == "s" and (subs_ok or len(n.split()) <= 3):
        return n
    # a specialist's page whose heading is a slogan: the page address names the product (/rakurai -> RAKURAI)
    if mode == "cuas" and kind == "s" and 1 <= len(words) <= 2 and not all(w.lower() in GENERIC_WORDS for w in words) and 3 <= len("".join(words)) <= 20 \
            and not NEWSY.search(" ".join(words)) and not BAD_PATH.search("/" + slug + "/") and not GENERIC_TITLE.match(" ".join(words)):
        return " ".join(w.upper() if len(w) <= 8 else w.capitalize() for w in words)
    return None


GENERIC_TITLE = re.compile(r"^(home|homepage|products?|solutions?|systems?|shop|store|catalog(ue)?|all products|technology|technologies|c-?uas|counter[- ]uas|counter[- ]drone|anti[- ]drone|"
                           r"defen[cs]e|security|capabilities|portfolio|drones?|uas|uav|page not found|404|not found|services?|industries|applications?|overview|introduction|index|untitled)$", re.I)
SKIP_SM = re.compile(r"post|blog|news|tag|categor|author|event|media|press|career|job|attachment|image|video|faq|glossary|webinar|landing|case|resource|story|insight|article|wpml|lang-", re.I)
PREFER_SM = re.compile(r"product|solution|system|page|portfolio|catalog|shop|item|drone|uas", re.I)


def match_subs(text):
    return [k for k, rx in CUAS_SUBS if rx.search(text)]


RID_RX = re.compile(r"receiv|scanner|detect|sensor|monitor|listen|identif\w* (of )?drones", re.I)
RID_TX = re.compile(r"beacon|transmitter|broadcast module|for (any|your) drone|snap-?on|mini 4g|\bmodule\b|tracker for", re.I)


def cuas_classify(name, desc, url, seed_cats=None):
    if seed_cats:
        subs = list(seed_cats)  # set by hand: the page's own marketing text only adds wrong types
    else:
        t = f"{name} || {url.replace('-', ' ').replace('_', ' ')}"
        subs = match_subs(t)                      # name and url first
        if not subs:
            subs = match_subs(desc)[:3]           # then the description
    if "remoteid" in subs and not (seed_cats and "remoteid" in seed_cats) and (RID_TX.search(name) or not RID_RX.search(f"{name} {desc}")):
        subs.remove("remoteid")  # Remote ID senders are not counter-drone products
    cs = []
    if any(s in DETECT for s in subs):
        cs.append("detect")
    if any(s in COUNTER for s in subs):
        cs.append("counter")
    if "c2" in subs:
        cs.append("c2")
    sub = [s for s in subs if s != "c2"]
    return cs, sub


def cam_classify(name, desc, seed=None):
    if seed:
        return seed
    t1 = name
    uses = [k for k, rx in CAM_USES if rx.search(t1)] or [k for k, rx in CAM_USES if rx.search(desc)][:2]
    return uses or ["consumer"]


WEIGHT = re.compile(r"(?:weigh\w*|take-?off weight|\bmtow\b|max\.? takeoff|mass)\D{0,25}?(\d+(?:[.,]\d+)?)\s?(kg|g)\b", re.I)


def cam_size(name, desc, uses):
    t = f"{name} {desc}"
    if re.search(r"(under|below|less than|sub)[- ]?250 ?g|\b2[0-4]\d ?g\b|<\s?250 ?g|249 ?g", t, re.I):
        return "mini"
    m = WEIGHT.search(t)
    if m:
        v = float(m.group(1).replace(",", "."))
        kg = v / 1000 if m.group(2).lower() == "g" else v
        if 0.03 < kg < 2000:
            return "mini" if kg < 0.25 else "small" if kg < 2 else "medium" if kg < 9 else "large" if kg < 25 else "xl"
    if re.search(r"\b(mini|nano|neo|flip|pocket|x1\b)", name, re.I):
        return "mini"
    if re.search(r"agras|spray\w*|heavy[- ]lift", name, re.I):
        return "xl"
    return None


# ---------------------------------------------------------------- pages
def page_info(url, html_text):
    soup = BeautifulSoup(html_text, "lxml")
    def meta(*names):
        for n in names:
            t = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if t and t.get("content"):
                return S.clean(t["content"])
        return ""
    title = meta("og:title", "twitter:title") or S.clean(soup.title.get_text() if soup.title else "")
    h1 = soup.find("h1")
    h1 = S.clean(h1.get_text(" ")) if h1 else ""
    site = meta("og:site_name")
    desc = meta("og:description", "description", "twitter:description")
    if len(desc) < 60:
        ps = [S.clean(p.get_text(" ")) for p in soup.find_all("p")[:12]]
        desc = (desc + " " + " ".join(p for p in ps if len(p) > 60)[:600]).strip()
    img = meta("og:image", "og:image:url", "twitter:image", "twitter:image:src")
    if img:
        img = urljoin(url, img)
    else:
        main = soup.find("main") or soup
        im = main.find("img")
        img = S.img_of(im, url) if im else ""
    ogtype = meta("og:type").lower()
    date = meta("article:published_time", "product:published_time")
    price, cur = None, None
    for s in soup.find_all("script", type="application/ld+json")[:6]:
        try:
            d = json.loads(s.string or s.get_text() or "")
        except Exception:
            continue
        for x in (d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []):
            if isinstance(x, dict) and x.get("@type") == "Product":
                o = x.get("offers") or {}
                o = o[0] if isinstance(o, list) and o else o
                if isinstance(o, dict) and (o.get("price") or o.get("lowPrice")):
                    price = S.parse_amount(o.get("price") or o.get("lowPrice"), o.get("priceCurrency") or "USD")
                    cur = o.get("priceCurrency")
    # name: h1 when it is short, else the title without the site name
    parts = [p.strip() for p in re.split(r"\s+[|–—·:]\s+|\s+-\s+", title) if p.strip()]
    sn = (site or "").lower()
    parts = [p for p in parts if p.lower() != sn and not (sn and p.lower() in sn)] or parts
    name = h1 if 3 <= len(h1) <= 70 and not GENERIC_TITLE.match(h1) else (parts[0] if parts else h1)
    return {"name": name[:120], "desc": desc[:400], "img": img, "date": date[:25] if date else "", "price": price, "cur": cur, "article": ogtype == "article"}


# ---------------------------------------------------------------- discovery
LOC = re.compile(r"<url>(.*?)</url>", re.S | re.I)
SMAP = re.compile(r"<sitemap>(.*?)</sitemap>", re.S | re.I)
TAG = lambda t, s: (re.search(rf"<{t}>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{t}>", s, re.S | re.I) or [None, ""])[1].strip()


def sitemap_urls(base, deadline):
    roots = []
    try:
        rob = fetch(base + "/robots.txt", timeout=10)
        roots = [l.split(":", 1)[1].strip() for l in rob.splitlines() if l.lower().startswith("sitemap:")]
    except Exception:
        pass
    roots = roots[:3] or [base + "/sitemap.xml", base + "/sitemap_index.xml", base + "/wp-sitemap.xml"]
    out, seen, queue, n = {}, set(), list(roots), 0
    while queue and n < 7 and time.time() < deadline:
        sm = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm); n += 1
        try:
            xml = fetch(sm, timeout=15)
        except Exception:
            continue
        if "<urlset" not in xml and "<sitemapindex" not in xml:
            continue
        kids = [(TAG("loc", b), TAG("lastmod", b)) for b in SMAP.findall(xml)]
        if kids:
            kids = [k for k in kids if k[0] and not SKIP_SM.search(k[0].rsplit("/", 1)[-1])]
            kids.sort(key=lambda k: (not PREFER_SM.search(k[0].rsplit("/", 1)[-1]), LANG_SEG.search(urlparse(k[0]).path) is not None))
            queue.extend(k[0] for k in kids[:6])
        for b in LOC.findall(xml):
            loc = TAG("loc", b)
            if loc:
                out[loc] = TAG("lastmod", b)[:10]
        if len(out) > 20000:
            break
    if roots and not out:
        raise RuntimeError("no sitemap")
    return out


def home_links(base, url):
    out = {}
    for u in {url, base + "/"}:
        try:
            soup = BeautifulSoup(fetch(u), "lxml")
        except Exception:
            continue
        for a in soup.find_all("a", href=True):
            h = urljoin(u, a["href"]).split("#")[0].split("?")[0]
            if urlparse(h).netloc.replace("www.", "") == urlparse(base).netloc.replace("www.", ""):
                out.setdefault(h, "")
    if not out:
        raise RuntimeError("home page not readable")
    return out


HUB = re.compile(r"/(products?|solutions?|systems?|counter|c-?uas|cuas|anti-?drones?|drones?|defen[cs]e|portfolio|catalog\w*|technolog\w*|capabilit\w*|uas|uav|equipment|platforms?|shop|store|effectors?|sensors?|detection|mitigation|produ\w*|offer\w*)", re.I)


def crawl_links(base, url, mode, kind, deadline):
    """Links on the home page and on up to 10 product/solution overview pages."""
    host = urlparse(base).netloc.replace("www.", "")
    out = {}
    def harvest(u, html_text):
        found = []
        for a in BeautifulSoup(html_text, "lxml").find_all("a", href=True):
            h = urljoin(u, a["href"]).split("#")[0].split("?")[0]
            if urlparse(h).netloc.replace("www.", "") == host:
                out.setdefault(h, ""); found.append(h)
        return found
    hubs, ok = [], False
    for u in dict.fromkeys([url, base + "/"]):
        try:
            hubs += harvest(u, fetch(u)); ok = True
        except Exception:
            pass
    if not ok:
        raise RuntimeError("home page not readable")
    slug_rx = SLUG_CUAS if mode == "cuas" else SLUG_CAM
    hubs = [h for h in dict.fromkeys(hubs) if 0 < urlparse(h).path.rstrip("/").count("/") <= 3 and HUB.search(urlparse(h).path)
            and not BAD_PATH.search(urlparse(h).path + "/") and (kind != "b" or slug_rx.search(urlparse(h).path))]
    hubs.sort(key=lambda h: (LANG_SEG.search(urlparse(h).path) is not None, urlparse(h).path.count("/")))
    for h in hubs[:10]:
        if time.time() > deadline:
            break
        try:
            harvest(h, fetch(h))
        except Exception:
            pass
    return out


SLUG_CUAS = re.compile(r"counter|c-?uas|cuas|anti-?drone|drone|uas\b|uav|jamm|intercept|laser|hpm|microwave|radar|rf-|remote-?id|detect|defeat|shield|dome|sentry|guard", re.I)
SLUG_CAM = re.compile(r"drone|uav|uas\b|copter|vtol|multirotor|multicopter|aircraft|mapping|lidar", re.I)


def product_like(u, base, kind, mode):
    p = urlparse(u)
    if p.netloc.replace("www.", "") != urlparse(base).netloc.replace("www.", ""):
        return False
    path = p.path.rstrip("/")
    if not path or path.count("/") > 5 or BAD_PATH.search(path + "/") or re.search(r"\.(pdf|jpe?g|png|gif|zip|xml|mp4|svg)$", path, re.I):
        return False
    slug = path.rsplit("/", 1)[-1]
    if len(slug) < 3:
        return False
    if mode == "cam" and CAM_ONLY_BAD.search(path + "/"):
        return False
    if len([t for t in re.split(r"[-_]", slug) if t]) > 6:  # long slugs are articles
        return False
    if kind == "b":
        return bool((SLUG_CUAS if mode == "cuas" else SLUG_CAM).search(path))
    return bool(PRODUCT_PATH.search(path) or (mode == "cuas" and SLUG_CUAS.search(slug)) or (mode == "cam" and SLUG_CAM.search(slug)))


NORM = lambda s: re.sub(r"[^a-z0-9]", "", s.lower().replace("ö", "o").replace("ü", "u").replace("ş", "s").replace("ı", "i"))


def resolve_seed(name, cands):
    words = [NORM(w) for w in re.split(r"[\s/]+", name) if NORM(w)]
    words = [w for w in words if w not in ("the", "system", "dji") and (len(w) >= 2 or w.isdigit())] or words
    hits = []
    for u in cands:
        slug = NORM(urlparse(u).path.rstrip("/").rsplit("/", 1)[-1])
        if all(w in slug for w in words):
            hits.append(u)
    if not hits:  # whole path
        for u in cands:
            path = NORM(urlparse(u).path)
            if all(w in path for w in words):
                hits.append(u)
    hits.sort(key=lambda u: (LANG_SEG.search(urlparse(u).path) is not None, len(u)))
    return hits[0] if hits else None


# ---------------------------------------------------------------- shops
def shop_items(base, mode, kind, cur_hint):
    """Shopify / WooCommerce: real products with prices."""
    out = []
    try:
        j = fetch(base + "/products.json?limit=250", want_json=True)
        prods = sorted(j.get("products", []), key=lambda p: p.get("created_at") or "", reverse=True)
        for p in prods:
            v = (p.get("variants") or [{}])[0]
            imgs = p.get("images") or []
            img = imgs[0]["src"] + ("&" if "?" in imgs[0]["src"] else "?") + "width=500" if imgs else ""
            desc = BeautifulSoup(p.get("body_html") or "", "lxml").get_text(" ")[:400]
            out.append({"n": S.clean(p["title"]), "u": f"{base}/products/{p['handle']}", "pr": S.parse_amount(v.get("price"), cur_hint),
                        "c": cur_hint, "img": img, "d": p.get("created_at") or p.get("published_at"), "x": S.clean(desc),
                        "pt": (p.get("product_type") or "") + " " + " ".join(p.get("tags") or [])})
        if out:
            return out, "shopify"
    except Exception:
        pass
    try:
        j = fetch(base + "/wp-json/wc/store/v1/products?orderby=date&order=desc&per_page=100", want_json=True)
        if isinstance(j, list):
            for p in j:
                pr = p.get("prices") or {}
                mu = pr.get("currency_minor_unit"); mu = 2 if mu in (None, "") else int(mu)
                val = pr.get("price")
                imgs = p.get("images") or []
                out.append({"n": S.clean(BeautifulSoup(p.get("name", ""), "lxml").get_text()), "u": p.get("permalink"),
                            "pr": float(val) / 10 ** mu if val not in (None, "") else None, "c": pr.get("currency_code") or cur_hint,
                            "img": (imgs[0].get("thumbnail") or imgs[0].get("src")) if imgs else "",
                            "d": None, "x": S.clean(BeautifulSoup(p.get("short_description") or "", "lxml").get_text(" "))[:400],
                            "pt": " ".join(c.get("name", "") for c in p.get("categories") or [])})
            if out:
                return out, "woo"
    except Exception:
        pass
    return [], None


CUR_OF = {"China": "USD", "United States": "USD", "United Kingdom": "GBP", "Germany": "EUR", "France": "EUR", "Netherlands": "EUR", "Switzerland": "CHF",
          "Canada": "CAD", "Australia": "AUD", "Norway": "NOK", "Japan": "JPY", "India": "INR", "Russia": "RUB", "Ukraine": "UAH"}


# ---------------------------------------------------------------- pictures and pages from a search engine
LOGO = re.compile(r"logo|favicon|placeholder|default[-_]?(image|og|share)|og[-_]default|social[-_]share", re.I)


def image_find(q, must=None):
    """First image result (Bing thumbnail) that really is about the product. Bing sometimes answers GitHub's servers with
    pictures that have nothing to do with the question, so the result's title or page address must name the product
    (every word of its name) or the search words in q; otherwise the card shows a plain symbol instead of a wrong picture."""
    try:
        t = fetch("https://www.bing.com/images/search?q=" + requests.utils.quote(q) + "&form=HDRSC2&first=1&setlang=en", timeout=12)
    except Exception:
        return ""
    return S.pick_image(t, must or q)


def web_find(base, q):
    """A product page on the maker's own site, from a web search."""
    host = urlparse(base).netloc.replace("www.", "")
    from urllib.parse import unquote, parse_qs
    import base64
    urls = []
    try:
        t = fetch("https://html.duckduckgo.com/html/?q=" + requests.utils.quote(f"site:{host} {q}"), timeout=12)
        urls += [unquote(m.group(1)) for m in re.finditer(r'uddg=([^&"]+)', t)]
    except Exception:
        pass
    if not urls:
        try:
            t = fetch("https://www.bing.com/search?q=" + requests.utils.quote(f"site:{host} {q}") + "&setlang=en", timeout=12)
            for m in re.finditer(r'<h2[^>]*><a[^>]+href="(https?://[^"]+)"', t):
                u = m.group(1).replace("&amp;", "&")
                if "bing.com/ck/" in u:
                    try:
                        enc = parse_qs(urlparse(u).query).get("u", [""])[0][2:]
                        u = base64.urlsafe_b64decode(enc + "=" * (-len(enc) % 4)).decode()
                    except Exception:
                        continue
                urls.append(u)
        except Exception:
            pass
    for u in urls:
        if urlparse(u).netloc.replace("www.", "") == host and urlparse(u).path.strip("/") and not BAD_PATH.search(urlparse(u).path + "/"):
            return u.split("#")[0]
    return None


DEBUG = {}
SEED_TYPES = {m: {pre + s[0]: {sd.split("|")[0]: sd.split("|")[1].split(",") for sd in s[5]} for s in lst}
              for m, pre, lst in (("cuas", "x-", CUAS), ("cam", "d-", COMMERCIAL))}
PICS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pro_pictures.json")  # "maker|product" -> picture, for makers without one
OVR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pro_overrides.json")


def _nu(u):
    p = urlparse(u or "")
    return (p.netloc.replace("www.", "") + p.path).rstrip("/").lower() + ("#" + p.fragment if p.fragment else "")


def apply_overrides(mode, items, sources, old_items=()):
    """Hand corrections from pro_overrides.json: drop, fix and add products."""
    try:
        ov = json.load(open(OVR_FILE, encoding="utf-8"))
    except Exception:
        return items
    pref = "x-" if mode == "cuas" else "d-"
    old = {it["u"]: it for it in old_items}
    adds = {}  # hand-added products win over the same product found by the crawler
    for a in ov.get("add", []):
        if a.get("mode", "cuas") == mode:
            adds.setdefault(pref + a["maker"], []).append((_nu(a["u"]), P.canon(a["u"]), P.core(a["n"])))
    items = [it for it in items if not any(_nu(it["u"]) != n and (P.canon(it["u"]) == c or P.core(it["n"]) == k) for n, c, k in adds.get(it["s"], []))]
    mine = {n for lst in adds.values() for n, _, _ in lst}
    for it in items:
        if _nu(it["u"]) in mine:  # added by hand: never counts as "missing" from the maker's site
            it.pop("mt", None)
    ex = [_nu(x) for x in ov.get("exclude", [])]
    items = [it for it in items if not any(_nu(it["u"]).startswith(e) for e in ex)]
    drop = {_nu(x) for x in ov.get("drop", [])}  # exact pages only (prefix-safe)
    items = [it for it in items if _nu(it["u"]) not in drop]
    fixes = {_nu(k): v for k, v in ov.get("fix", {}).items()}
    cn = {s["k"]: s.get("cn") for s in sources}
    today = datetime.datetime.now(OSLO).date().isoformat()
    def types(it, sub):
        if mode == "cuas":
            cs = (["detect"] if any(x in DETECT for x in sub) else []) + (["counter"] if any(x in COUNTER for x in sub) else []) + (["c2"] if "c2" in sub else [])
            it.update(sub=[x for x in sub if x != "c2"], cs=cs, c2=cs[0] if cs else "c2")
        else:
            it.update(cs=sub, c2=sub[0])
    items = P.curate(mode, items, sources, SEED_TYPES[mode], types)

    def picture(it, q):
        o = old.get(it["u"]) or {}
        if o.get("imq") == q and o.get("img"):
            it["img"], it["imq"], it["ims"] = o["img"], q, 1
            return
        im = image_find(q)
        if im:
            it["img"], it["imq"], it["ims"] = im, q, 1
    for it in items:
        f = fixes.get(_nu(it["u"]))
        if not f:
            continue
        for k in ("n", "img", "x", "sz", "pr", "c", "nok"):
            if f.get(k):
                it[k] = f[k]
        if f.get("img"):  # a hand-picked picture is not an image-search guess
            it.pop("ims", None)
            it.pop("imq", None)
        if f.get("sub") or f.get("cs"):
            types(it, f.get("sub") or f.get("cs"))
        if f.get("img_q"):
            picture(it, f["img_q"])
    have = {_nu(it["u"]) for it in items}
    for a in ov.get("add", []):
        if a.get("mode", "cuas") != mode or _nu(a["u"]) in have:
            continue
        o = old.get(a["u"]) or {}
        it = {"n": a["n"], "u": a["u"], "pr": a.get("pr"), "c": a.get("c", "USD"), "nok": a.get("nok"), "img": a.get("img") or o.get("img", ""),
              "d": None, "x": a.get("x", ""), "s": pref + a["maker"], "cn": cn.get(pref + a["maker"]) or a.get("cn", ""), "f": o.get("f") or today}
        types(it, a.get("sub") or a.get("cs") or ["consumer"])
        if a.get("sz"):
            it["sz"] = a["sz"]
        if not it["img"] and a.get("img_q"):
            picture(it, a["img_q"])
        items.append(it)
    try:
        pics = json.load(open(PICS, encoding="utf-8"))
    except Exception:
        pics = {}
    for it in items:
        p = pics.get(it["s"] + "|" + it["n"])
        if p and (it.get("ims") or it.get("home") or not it.get("img")):  # a picture chosen by eye
            it["img"], it["ims"], it["imv"] = p, 1, 1
        elif it.get("ims") and not it.get("imv") and not it.get("imq"):  # an unchecked guess from before the check existed
            it["img"] = ""
            it.pop("ims")
    return items
try:
    BROWSER_PAGES = json.load(open(BROWSER, encoding="utf-8"))
except Exception:
    BROWSER_PAGES = {}


# ---------------------------------------------------------------- one maker
def read_maker(src, mode, prev):
    key, name, url, country, kind, seeds = src
    t_end = time.time() + SITE_LIMIT
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    if kind != "x":  # the site may have moved to another domain (mydefence.dk -> mydefence.com)
        try:
            r = (creq.get(url, headers=S.HEADERS, impersonate="chrome", timeout=15, allow_redirects=True) if creq else requests.get(url, headers=S.HEADERS, timeout=15))
            fu = urlparse(str(r.url))
            if r.status_code == 200 and fu.netloc and fu.netloc.replace("www.", "") != urlparse(url).netloc.replace("www.", ""):
                base, url = f"{fu.scheme}://{fu.netloc}", str(r.url)
        except Exception:
            pass
    today = datetime.datetime.now(OSLO).date().isoformat()
    items, err, how = [], None, ""
    old = {it["u"]: it for it in prev}
    lim = 80 if kind in ("s", "f") else 30  # whole catalogues from makers (earlier 30/20/12)

    dbg = DEBUG.setdefault(key, {"rej": []})

    def keep(it):
        if it["u"] and it["n"] and it["u"] not in {x["u"] for x in items} and NORM(it["n"]) not in {NORM(x["n"]) for x in items}:
            items.append(it)

    def finish(it, seed_cats=None, seed_size=None):
        nm, desc, u = it["n"], it.get("x", ""), it["u"]
        if mode == "cuas":
            cs, sub = cuas_classify(nm, desc, u, seed_cats)
            if not cs:
                return None
            it.update(c2=cs[0], cs=cs, sub=sub)
        else:
            uses = cam_classify(nm, desc, seed_cats)
            it.update(c2=uses[0], cs=uses, sz=seed_size or cam_size(nm, desc, uses))
        it["s"] = "x-" + key if mode == "cuas" else "d-" + key
        it["cn"] = country
        return it

    bp = {pg["u"]: pg for pg in BROWSER_PAGES.get(key, [])}

    def asread(o):  # an earlier item with the name it had on the page (pro_curate may have renamed it)
        o = {k: v for k, v in o.items() if k != "mt"}
        o["n"] = o.pop("n1", None) or o["n"]
        return o

    def read_page(u, lastmod=""):
        if u in bp:
            g = bp[u]
            nm = g.get("h") if 3 <= len(g.get("h") or "") <= 70 and not GENERIC_TITLE.match(g.get("h") or "") else (re.split(r"\s+[|–—·:]\s+|\s+-\s+", g.get("o") or g.get("t") or "")[0])
            return {"n": nm, "u": u, "pr": None, "c": CUR_OF.get(country, "USD"), "img": g.get("i") or "", "d": None, "x": g.get("d") or "",
                    "rd": today, "lm": "", "art": g.get("ty") == "article"}
        o = old.get(u)
        if o and o.get("rd") and (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(o["rd"])).days < REUSE_DAYS:
            return asread(o)
        if time.time() > t_end:
            return asread(o) if o else None
        try:
            info = page_info(u, fetch(u))
        except Exception:
            return asread(o) if o else None
        return {"n": info["name"], "u": u, "pr": info["price"], "c": info["cur"] or CUR_OF.get(country, "USD"), "img": info["img"],
                "d": info["date"] or None, "x": info["desc"], "rd": today, "lm": lastmod, "art": info["article"]}

    # 1. shop
    shop, how = ([], None) if kind == "x" else shop_items(base, mode, kind, CUR_OF.get(country, "USD"))
    for p in shop:
        t = f"{p['n']} {p.get('pt', '')}"
        if mode == "cam":
            if ACCESSORY.search(p["n"]) or (kind == "f" and not CINELIFT.search(p["n"])) or (kind != "f" and FPV_ITEM.search(p["n"])):
                continue
            if not (DRONE_WORD.search(t) or re.search(r"\b(evo|anafi|zino|atom|x8|hover|mavic|skydio)\b", p["n"], re.I)):
                continue
            if p["pr"] is not None and p["pr"] < 40:
                continue
        else:
            if not (CUAS_TOPIC.search(f"{p['n']} {p.get('x', '')}") or (set(match_subs(p["n"])) & (COUNTER - {"guns"})) or re.search(r"detect|direction find|детектор", p["n"], re.I)):
                continue
        p.pop("pt", None)
        it = finish(dict(p, f=None))
        if it:
            keep(it)
        if len(items) >= 150:
            break

    # 2. product pages from the sitemap / home page
    cands = {}
    if kind != "x" and time.time() < t_end:
        try:
            cands = sitemap_urls(base, t_end - 20); how = how or "sitemap"
        except Exception as e:
            err = str(e)
        try:
            for u, lm in crawl_links(base, url, mode, kind, t_end - 40).items():
                cands.setdefault(u, lm)
            how = how or "links"; err = None if cands else err
        except Exception as e:
            err = f"{err or ''} {e}".strip()
    for pg in BROWSER_PAGES.get(key, []):  # pages read with a real browser (sites that block GitHub)
        cands.setdefault(pg["u"], "")
    pl = {u: lm for u, lm in cands.items() if product_like(u, base, kind, mode)}
    if kind in ("s", "f") and len(cands) <= 120:  # small site: every page may be a product (the name and text checks decide)
        host = urlparse(base).netloc.replace("www.", "")
        for u, lm in cands.items():
            pth = urlparse(u).path.rstrip("/")
            if (urlparse(u).netloc.replace("www.", "") == host and pth and pth.count("/") <= 3 and not BAD_PATH.search(pth + "/")
                    and not re.search(r"\.(pdf|jpe?g|png|gif|zip|xml|mp4|svg)$", pth, re.I) and len(pth.rsplit("/", 1)[-1].split("-")) <= 6
                    and not (mode == "cam" and CAM_ONLY_BAD.search(pth + "/"))):
                pl.setdefault(u, lm)
    paths = {urlparse(u).path.rstrip("/") for u in pl}
    leaf = {q for q in paths if q.count("/") >= 2 and re.search(r"\d", q.rsplit("/", 1)[-1])}  # e.g. /products/r20 -> skip /products/r20/specs
    pl = {u: lm for u, lm in pl.items() if not any(urlparse(u).path.rstrip("/").startswith(q + "/") for q in leaf)}
    en = {u: lm for u, lm in pl.items() if not LANG_SEG.search(urlparse(u).path)}
    if en:
        pl = en

    dbg.update(cands=len(cands), pl=len(pl), sample=[urlparse(u).path for u in list(pl)[:12]])

    # 3. seeds
    for sd in seeds:
        parts = sd.split("|")
        sname, cats = parts[0], parts[1].split(",")
        ssize = parts[2] if mode == "cam" and len(parts) > 2 and not parts[2].startswith("http") else None
        surl = next((p for p in parts[2:] if p.startswith("http")), None)
        pool = list(pl) + [c for c in cands if c not in pl and not BAD_PATH.search(urlparse(c).path + "/") and not LANG_SEG.search(urlparse(c).path)
                            and len(urlparse(c).path.rstrip("/").rsplit("/", 1)[-1].split("-")) <= 6]
        u = surl or resolve_seed(sname, pool) or None
        fits = lambda x: any(w in NORM(urlparse(x).path) for w in (NORM(w) for w in re.split(r"[\s/]+", sname)) if len(w) >= 3)
        if not u:  # the page found on an earlier run, so the link doesn't jump around from hour to hour
            u = next((x["u"] for x in prev if (x.get("n1") or x["n"]) == sname and not x.get("home") and fits(x["u"])), None)
        if not u and time.time() < t_end:
            u = web_find(base, f"{name} {sname}")
            if u and not fits(u):  # a search hit that isn't about this product
                u = None
        it = read_page(u) if u else None
        if it is None:
            it = {"n": sname, "u": u or url, "pr": None, "c": CUR_OF.get(country, "USD"), "img": "", "d": None, "x": "", "rd": None}
        it["n"] = sname
        if not u:
            it["u"] = url.rstrip("/") + "/#" + re.sub(r"[^a-z0-9]+", "-", sname.lower()).strip("-")
            it["home"] = True
        it = finish(it, cats, ssize)
        if it:
            keep(it)

    # 4. newest product pages not yet listed
    pending = []
    order = sorted(pl.items(), key=lambda kv: (bool(PRODUCT_PATH.search(urlparse(kv[0]).path)) or bool(re.search(r"\d", urlparse(kv[0]).path.rsplit("/", 1)[-1])), kv[1] or ""), reverse=True)
    added = 0
    for u, lm in order:
        if added >= lim or time.time() > t_end:
            break
        if u in {x["u"] for x in items} or P.canon(u) in {P.canon(x["u"]) for x in items}:
            continue
        it = read_page(u, lm)
        dbg["read"] = dbg.get("read", 0) + 1
        if not it or not it["n"] or (it.get("art") and re.search(r"/20\d\d/|/\d{4}-\d\d|/(post|article|blog|news)", u)):
            dbg["rej"].append(("nopage/article", u[-50:]))
            continue
        subs_ok = bool(set(match_subs(it["n"])) & (COUNTER | DETECT))
        nm = product_name(it["n"], u, name, mode, kind, subs_ok)
        if not nm:
            dbg["rej"].append(("name", it["n"][:50]))
            continue
        it["n"] = nm
        if NORM(nm) in {NORM(x["n"]) for x in items}:
            continue
        text = f"{it['n']} {it.get('x', '')} {u}"
        if mode == "cuas":
            if kind == "b" and not CUAS_TOPIC.search(text):
                dbg["rej"].append(("topic", nm)); continue
            if kind != "b" and not (CUAS_TOPIC.search(text) or DRONE_WORD.search(text)
                                    or (kind == "s" and PRODUCT_PATH.search(urlparse(u).path) and MODEL.search(nm))):  # a specialist's product page
                dbg["rej"].append(("topic", nm)); continue
        else:
            spec_page = kind == "s" and MODEL.search(it["n"]) and re.search(r"/(products?|uavs?|uas|drones?|aircraft|platforms?|systems?|series|copters?)/", urlparse(u).path, re.I)
            if ACCESSORY.search(it["n"]) or not (DRONE_WORD.search(text) or spec_page) or (re.search(r"camera|lidar|sensor|module|scanner|\bixm\b|\bilx\b|\bqube\b|ground station|gcs", it["n"], re.I) and not re.search(r"drone|uav|copter", it["n"], re.I)):
                dbg["rej"].append(("cam-acc", nm)); continue
            if kind == "f" and not CINELIFT.search(text):
                continue
            if kind != "f" and FPV_ITEM.search(it["n"]):
                continue
        it2 = finish(dict(it))
        if it2:
            keep(it2); added += 1
        elif mode == "cuas" and kind == "s":
            pending.append(it)
        else:
            dbg["rej"].append(("class", nm))

    if pending:  # a specialist's product with no type words: give it the maker's usual types
        from collections import Counter
        top = [k for k, _ in Counter(x for it in items for x in it.get("sub", []) if x != "remoteid").most_common(2)]
        if not top:  # nothing classified yet: what the maker's pages talk about most
            top = [k for k, _ in Counter(x for it in pending for x in match_subs(f"{it['n']} {it.get('x', '')}") if x not in ("remoteid", "c2")).most_common(2)]
        for it in pending[:60]:
            if top and MODEL.search(it["n"]) and not re.search(r"\b(uav|uas|helicopter|engine|aircraft|airframe|drone)s?\b", it["n"], re.I):
                it2 = finish(dict(it), top)
                if it2:
                    keep(it2)
    for it in items:
        o = old.get(it["u"]) or {}
        if (not it.get("img") or LOGO.search(it["img"])) and o.get("img") and o.get("imv"):
            it["img"], it["ims"], it["imv"] = o["img"], 1, 1
    for it in items:
        if (not it.get("img") or LOGO.search(it["img"])) and time.time() < t_end + 30:
            im = image_find(f"{name} {it['n']}" + (" drone" if mode == "cam" else ""), re.split(r"[\s(]", name)[0] + " " + it["n"])
            if im:
                it["img"], it["ims"], it["imv"] = im, 1, 1
    if not items and not err:
        err = "no products found"
    for it in items:
        it["f"] = (old.get(it["u"]) or {}).get("f") or today
    return items, (err if not items else None), how


# ---------------------------------------------------------------- main
def run_mode(mode, only, rates, deadline):
    srcs = CUAS if mode == "cuas" else COMMERCIAL
    pref = "x-" if mode == "cuas" else "d-"
    try:
        old = json.load(open(OUT[mode], encoding="utf-8"))
    except Exception:
        old = {}
    prev_by = {}
    for it in old.get("items", []):
        prev_by.setdefault(it["s"], []).append(it)
    today = datetime.datetime.now(OSLO).date().isoformat()
    since = old.get("since") or today
    todo = [s for s in srcs if not only or s[0] in only]
    results = {}
    ex = ThreadPoolExecutor(max_workers=28)
    futs = {ex.submit(read_maker, s, mode, prev_by.get(pref + s[0], [])): s for s in todo}
    done, _ = wait(futs, timeout=max(30, deadline - time.time()))
    for f, s in futs.items():
        if f in done and not f.exception():
            results[s[0]] = f.result()
        else:
            results[s[0]] = ([], "timeout" if f not in done else str(f.exception())[:200], "")
    ex.shutdown(wait=False, cancel_futures=True)
    items, report = [], []
    seen_first = old.get("seen") or {}  # "maker|name" -> day first seen, also for products that come and go
    fkey = lambda it: it["s"] + "|" + P.core(it.get("n1") or it["n"])
    days = lambda d: (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(d)).days
    for it in old.get("items", []):
        if it.get("f"):
            seen_first[fkey(it)] = min(it["f"], seen_first.get(fkey(it), it["f"]))
    for s in srcs:
        k = s[0]
        if k in results:
            res, err, how = results[k]
        else:
            res, err, how = [], "not run", ""
        # Slow sites answer only partly on some runs: products that were there before stay for a week before they go.
        got = {P.canon(x["u"]) for x in res} | {P.core(x["n"]) for x in res}
        for o in prev_by.get(pref + k, []):
            if P.canon(o["u"]) in got or P.core(o.get("n1") or o["n"]) in got or P.core(o["n"]) in got:
                continue
            o = dict(o)
            o["mt"] = o.get("mt") or today
            if days(o["mt"]) <= 7:
                res = res + [o]
        print(f"{mode} {k:16s} {len(res):3d} {how or '':8s} {err or ''}")
        report.append({"k": pref + k, "name": s[1], "url": s[2], "cn": s[3], "ok": bool(res) and not err, "count": len(res), "error": err})
        for it in res:
            c = (it.get("c") or "USD").upper()
            it["nok"] = round(it["pr"] * rates[c]) if it.get("pr") and c in rates else None
            items.append(it)
    seen, uniq = set(), []
    for it in items:
        if it["u"] not in seen:
            seen.add(it["u"]); uniq.append(it)
    uniq = apply_overrides(mode, uniq, report, old.get("items", []))
    nok_fill(uniq, rates)
    for it in uniq:
        it["f"] = min(it.get("f") or today, seen_first.get(fkey(it), today))
        seen_first[fkey(it)] = it["f"]
    english(uniq)
    backfill_firstseen(uniq, since, {it["u"] for it in old.get("items", [])})
    from collections import Counter
    batch = Counter((it["s"], (it.get("d") or "")[:10]) for it in uniq if it.get("d"))
    for it in uniq:  # three or more pages dated the same day: the maker rebuilt the site, it didn't launch them all at once
        if it.get("d") and batch[(it["s"], it["d"][:10])] >= 3:
            it["d"] = None
    for it in uniq:  # launch date: store/page date, else first seen
        d = it.get("d")
        if d and re.match(r"\d{4}-\d\d-\d\d", d):
            it["d"] = d[:10] + "T12:00:00Z" if len(d) == 10 else d
            it["dq"] = "store"
        else:
            it["d"] = None
    data = {"since": since, "updated": datetime.datetime.now(OSLO).strftime("%Y-%m-%d %H:%M"),
            "updatedUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rates": {k: round(v, 4) for k, v in rates.items()}, "sources": report, "items": uniq,
            "seen": {k: v for k, v in seen_first.items() if k not in {fkey(it) for it in uniq}}}
    ok = [r for r in report if r["ok"]]
    print(f"{mode}: {len(uniq)} items, {len(ok)}/{len(report)} makers")
    if len(uniq) < 20 and not only:
        print(mode, "too few items - keeping the previous file")
        return
    with open(OUT[mode], "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))


def english(items):
    """Names still in Ukrainian or Russian are translated like the FPV list (the original stays in n0)."""
    todo = [it for it in items if S.CYR.search(it["n"])]
    for it in todo[:20]:
        en = S.machine_translate(it["n"])
        if en:
            it["n0"], it["n"] = it["n"], en


BACKFILL_UNTIL = "2026-12-23"  # until this day, products of slow sites got a new "first seen" date when they came back


def backfill_firstseen(items, since, old_urls):
    """Undated products that arrive in bulk (a maker's catalogue read in full for the first time) are old products, not launches:
    give them the list's start date, which the site shows as 'date unknown'."""
    from collections import defaultdict
    new = defaultdict(list)
    for it in items:
        if it.get("d"):
            continue
        if it.get("f") and since < it["f"] and it["f"] <= BACKFILL_UNTIL:
            it["f"] = since
        elif it["u"] not in old_urls and it.get("f") and it["f"] > since:
            new[it["s"]].append(it)
    for lst in new.values():
        if len(lst) > 5:
            for it in lst:
                it["f"] = since


def nok_fill(items, rates):
    """Hand-added products with a price but no NOK yet."""
    for it in items:
        c = (it.get("c") or "USD").upper()
        if it.get("pr") and it.get("nok") is None and c in rates:
            it["nok"] = round(it["pr"] * rates[c])


def main_overrides():
    """Apply pro_overrides.json to the current lists (no maker sites are read)."""
    for mode in ("cuas", "cam"):
        try:
            d = json.load(open(OUT[mode], encoding="utf-8"))
        except Exception:
            continue
        d["items"] = apply_overrides(mode, d["items"], d["sources"], d["items"])
        nok_fill(d["items"], d.get("rates") or {})
        backfill_firstseen(d["items"], d.get("since") or "2026-12-14", {it["u"] for it in d["items"]})
        json.dump(d, open(OUT[mode], "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        print(mode, len(d["items"]), "after hand corrections")


def main():
    args = sys.argv[1:]
    force = "--force" in args
    only = {a for a in args if not a.startswith("--")}
    if "--overrides" in args:
        main_overrides()
        return
    if not force and not only:
        try:
            last = json.load(open(OUT["cuas"], encoding="utf-8")).get("updatedUtc", "")
            age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)).total_seconds() / 60
            if age < EVERY_MIN:
                print(f"C-UAS / camera drones read {int(age)} min ago - next read after {EVERY_MIN} min. Applying hand corrections only.")
                main_overrides()
                return
        except Exception:
            pass
    rates = dict(S.FALLBACK_RATES)
    rates.update({"CHF": 12.5, "JPY": 0.07, "INR": 0.12})
    try:
        rates.update(json.load(open(os.path.join(ROOT, "docs", "products.json"), encoding="utf-8")).get("rates", {}))
    except Exception:
        pass
    t0 = time.time()
    run_mode("cuas", only, rates, t0 + GLOBAL_LIMIT * 0.55)
    run_mode("cam", only, rates, time.time() + max(120, GLOBAL_LIMIT - (time.time() - t0)))
    print(f"done in {int(time.time() - t0)} s")
    if os.environ.get("PRO_DEBUG"):
        json.dump(DEBUG, open(os.path.join(ROOT, "docs", "pro-debug.json"), "w"), ensure_ascii=False, indent=0)
    sys.stdout.flush()
    os._exit(0)  # don't wait for slow page reads still running in the background


if __name__ == "__main__":
    main()
