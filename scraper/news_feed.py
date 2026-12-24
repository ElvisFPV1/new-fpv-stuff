#!/usr/bin/env python3
"""Live headline list for the News tab ("Siste nytt").

Reads the RSS/Atom feeds of the drone-news sources, keeps headlines from the
last few days, tags each with a News category and writes docs/news/latest.json.
Runs every 10 minutes in GitHub Actions together with the product scraper.
No AI here: headlines stay in the source's own language, with a link.
"""
import json, os, re, sys, time, html, datetime, email.utils
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

try:
    from curl_cffi import requests as creq
except Exception:  # pragma: no cover
    creq = None
import requests

from news_tools import hot

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "news", "latest.json")
KEEP_DAYS = 7          # headlines older than this drop off the list
MAX_ITEMS = 250
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,text/html;q=0.8,*/*;q=0.5"}

# name, homepage, default category, feed candidates (first that parses wins; homepage <link rel=alternate> is tried last)
SOURCES = [
    ("Dronemagasinet", "https://www.dronemag.no/", "Norge", ["https://www.dronemag.no/feed/"]),
    ("Droneavisa", "https://droneavisa.no/", "Norge", ["https://droneavisa.no/feed/"]),
    ("Forsvarets forum", "https://www.forsvaretsforum.no/tag/droner", "Norge", []),
    ("Politiforum", "https://www.politiforum.no/emne/droner", "Norge", []),
    ("NRK", "https://www.nrk.no/", "Norge", ["https://www.nrk.no/nyheter/siste.rss", "https://www.nrk.no/toppsaker.rss"]),
    ("CUAS Hub", "https://cuashub.com/en/", "Europa", ["https://cuashub.com/en/feed/", "https://cuashub.com/feed/"]),
    ("Unmanned Airspace", "https://www.unmannedairspace.info/", "Resten av verden", ["https://www.unmannedairspace.info/feed/"]),
    ("Defense Advancement", "https://www.defenseadvancement.com/news/section/counter-uas/", "Resten av verden",
     ["https://www.defenseadvancement.com/news/section/counter-uas/feed/", "https://www.defenseadvancement.com/feed/"]),
    ("UAS Weekly", "https://uasweekly.com/", "Resten av verden", ["https://uasweekly.com/feed/"]),
    ("Defense News", "https://www.defensenews.com/unmanned/", "Resten av verden",
     ["https://www.defensenews.com/arc/outboundfeeds/rss/category/unmanned/?outputType=xml"]),
    ("DroneDJ", "https://dronedj.com/", "Resten av verden", ["https://dronedj.com/feed/"]),
    ("DroneXL", "https://dronexl.co/", "Resten av verden", ["https://dronexl.co/feed/"]),
    ("The Drone Girl", "https://www.thedronegirl.com/", "Resten av verden", ["https://www.thedronegirl.com/feed/"]),
    ("Droneblog", "https://www.droneblog.com/", "Hobby og FPV", ["https://www.droneblog.com/feed/"]),
    ("DroneLife", "https://dronelife.com/", "Resten av verden", ["https://dronelife.com/feed/"]),
    ("sUAS News", "https://www.suasnews.com/", "Resten av verden", ["https://www.suasnews.com/feed/"]),
    ("Commercial UAV News", "https://www.commercialuavnews.com/", "Resten av verden",
     ["https://www.commercialuavnews.com/rss", "https://www.commercialuavnews.com/feed"]),
    ("Unmanned Systems Technology", "https://www.unmannedsystemstechnology.com/", "Resten av verden",
     ["https://www.unmannedsystemstechnology.com/feed/"]),
    ("UAS Vision", "https://www.uasvision.com/", "Resten av verden", ["https://www.uasvision.com/feed/"]),
    ("The War Zone", "https://www.twz.com/", "Resten av verden", ["https://www.twz.com/feed"]),
    ("Breaking Defense", "https://breakingdefense.com/", "Resten av verden", ["https://breakingdefense.com/feed/"]),
    ("Oscar Liang", "https://oscarliang.com/", "Hobby og FPV", ["https://oscarliang.com/feed/"]),
    ("Dronethusiast", "https://www.dronethusiast.com/", "Hobby og FPV", ["https://www.dronethusiast.com/feed/"]),
    ("First Quadcopter", "https://www.firstquadcopter.com/", "Hobby og FPV", ["https://www.firstquadcopter.com/feed/"]),
    ("Airbuzz", "https://airbuzz.one/", "Hobby og FPV", ["https://airbuzz.one/feed/"]),
    ("Half Chrome", "https://www.halfchrome.com/", "Hobby og FPV", ["https://www.halfchrome.com/feed/"]),
    ("DroneDeploy", "https://www.dronedeploy.com/blog/", "Resten av verden", ["https://www.dronedeploy.com/blog/rss.xml"]),
    ("DJI Enterprise", "https://enterprise-insights.dji.com/blog", "Resten av verden", ["https://enterprise-insights.dji.com/blog/rss.xml"]),
    ("Skydio", "https://www.skydio.com/blog", "Resten av verden", ["https://www.skydio.com/blog/rss.xml"]),
    ("Pix4D", "https://www.pix4d.com/blog/", "Resten av verden", ["https://www.pix4d.com/blog/rss.xml", "https://www.pix4d.com/feed/"]),
    ("DIY Drones", "https://diydrones.com/", "Hobby og FPV", ["https://diydrones.com/profiles/blog/feed?xn_auth=no"]),
    ("Militarnyi", "https://militarnyi.com/en/tag/uav/", "Krigen i Ukraina",
     ["https://militarnyi.com/en/tag/uav/feed/", "https://militarnyi.com/en/feed/"]),
    ("Defense Express", "https://en.defence-ua.com/", "Krigen i Ukraina", ["https://en.defence-ua.com/rss/", "https://en.defence-ua.com/rss.xml"]),
    ("The Defender", "https://thedefender.media/en/tags/drones/", "Krigen i Ukraina", ["https://thedefender.media/en/rss/", "https://thedefender.media/en/feed/"]),
    ("AIN Defense Tech", "https://special.ain.ua/en/defense-tech/", "Krigen i Ukraina", ["https://special.ain.ua/en/feed/"]),
    ("dev.ua", "https://dev.ua/en", "Krigen i Ukraina", ["https://dev.ua/en/rss", "https://dev.ua/rss/en"]),
    ("United24 Media", "https://united24media.com/defense-tech", "Krigen i Ukraina", ["https://united24media.com/rss", "https://united24media.com/rss.xml"]),
    ("Digital State UA", "https://digitalstate.gov.ua/tags/defensetech", "Krigen i Ukraina", []),
]
# Sites without a working feed: read the list page and pick article links by URL pattern.
HTML_LISTS = {
    "Forsvarets forum": ("https://www.forsvaretsforum.no/tag/droner", r"^https://www\.forsvaretsforum\.no/(?!tag/)[^?#]+/\d+/?$"),
    "Politiforum": ("https://www.politiforum.no/emne/droner", r"^https://www\.politiforum\.no/(?!emne/)[^?#]+/\d+/?$"),
    "Militarnyi": ("https://militarnyi.com/en/tag/uav/", r"^https://militarnyi\.com/en/(news|articles|special-projects)/[^/?#]+/?$"),
    "Defense Express": ("https://en.defence-ua.com/", r"^https://en\.defence-ua\.com/(news|weapon_and_tech|industries|analysis|events)/[^/?#]+-\d+\.html$"),
    "United24 Media": ("https://united24media.com/defense-tech", r"^https://united24media\.com/(defense-tech|war-in-ukraine)/[a-z0-9-]+-\d+$"),
    "AIN Defense Tech": ("https://special.ain.ua/en/defense-tech/", r"^https://special\.ain\.ua/en/[^?#]+/[^/?#]+/?$"),
    "Digital State UA": ("https://digitalstate.gov.ua/tags/defensetech", r"^https://digitalstate\.gov\.ua/(en/)?news/[^?#]+$"),
    "CUAS Hub": ("https://cuashub.com/en/", r"^https://cuashub\.com/en/(content|news|article)[^?#]*/[^/?#]+/?$"),
    "Commercial UAV News": ("https://www.commercialuavnews.com/", r"^https://www\.commercialuavnews\.com/[a-z0-9-]+(/[a-z0-9-]+)?$"),
}
# Broad sources: keep only drone-related headlines.
DRONE_ONLY = {"Forsvarets forum", "Politiforum", "NRK", "The War Zone", "Breaking Defense", "Defense News", "dev.ua", "United24 Media", "Militarnyi",
              "Defense Express", "The Defender", "AIN Defense Tech", "Digital State UA", "Unmanned Systems Technology"}
DRONE_RE = re.compile(r"\b(drone|drones|uav|uavs|uas|suas|unmanned|uncrewed|fpv|quadcopter|shahed|geran|interceptor|loitering|"
                      r"counter-uas|c-uas|counter-drone|anti-drone|robot|robotic|ugv|usv|dronebåt|drone\w*)\b", re.I)
# Topics the project leaves out (action cameras, US rules, civil delivery, deals).
SKIP_RE = re.compile(r"\b(osmo|action\s?\d|action cam|insta360|gopro|pocket\s?3|faa|fcc|part 10[78]|congress|ndaa|"
                     r"drone delivery|delivery drones?|zipline|wing aviation|manna|prime air|walmart|black friday|cyber monday|"
                     r"underwater|undersea|undervannsdrone\w*|happy holidays|posted a blog post|amazon|discount|% off|\$\d+ off|coupon)\b", re.I)
NORWAY_RE = re.compile(r"\b(norway|norwegian|norge|norsk|oslo|bergen|trondheim|stavanger|tromsø|andøya|nammo|kongsberg)\b", re.I)
NORDIC_RE = re.compile(r"\b(sweden|swedish|sverige|denmark|danish|danmark|finland|finnish|iceland|nordic|norden)\b", re.I)
UKRAINE_RE = re.compile(r"\b(ukraine|ukrainian|ukraina|ukrainsk\w*|russland|russisk\w*|kyiv|kharkiv|odesa|zaporizhzhia|donetsk|crimea|russia|russian|shahed|geran)\b", re.I)
FPV_RE = re.compile(r"\b(fpv|betaflight|inav|expresslrs|elrs|edgetx|walksnail|hdzero|goggles|tinywhoop|whoop|freestyle|"
                    r"flight controller|esc\b|vtx|radiomaster|gyro|cinewhoop)\b", re.I)
EUROPE_RE = re.compile(r"\b(europe|european|eu\b|nato|easa|uk\b|britain|british|germany|german|france|french|poland|polish|"
                       r"netherlands|dutch|italy|italian|spain|spanish|estonia|latvia|lithuania|baltic|croatia|belgium|"
                       r"czech|romania|portugal|ireland|scotland|rheinmetall|hensoldt|quantum systems|helsing)\b", re.I)


def get(url, timeout=20):
    last = None
    for mod in ([creq] if creq else []) + [requests]:
        try:
            kw = {"impersonate": "chrome"} if mod is creq else {}
            r = mod.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True, **kw)
            if r.status_code == 200 and r.content:
                return r.content
            last = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
    raise RuntimeError(last or "no response")


def strip_ns(tag):
    return tag.rsplit("}", 1)[-1].lower()


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())


def parse_feed(raw):
    raw = raw.lstrip()
    if not raw.startswith(b"<"):
        raise ValueError("not xml")
    root = ET.fromstring(raw)
    if strip_ns(root.tag) not in ("rss", "feed", "rdf"):
        raise ValueError("not a feed")
    items = []
    for el in root.iter():
        if strip_ns(el.tag) not in ("item", "entry"):
            continue
        t = u = d = None
        for c in el:
            n = strip_ns(c.tag)
            if n == "title":
                t = "".join(c.itertext()).strip()
            elif n == "link":
                u = (c.get("href") if c.get("href") and c.get("rel", "alternate") == "alternate" else (c.text or "").strip()) or u
            elif n in ("pubdate", "published", "updated", "date") and not d:
                d = parse_date(c.text)
        if t and u:
            items.append({"t": html.unescape(re.sub(r"\s+", " ", t)), "u": u.strip(), "ts": d})
    return items


def discover(home):
    raw = get(home).decode("utf-8", "ignore")
    out = []
    for m in re.finditer(r"<link[^>]+>", raw, re.I):
        tag = m.group(0)
        if re.search(r"application/(rss|atom)\+xml", tag, re.I):
            h = re.search(r'href=["\']([^"\']+)', tag)
            if h:
                out.append(urljoin(home, html.unescape(h.group(1))))
    return out


def published(url):
    """Publication time from an article page (meta tags / JSON-LD), or None."""
    try:
        raw = get(url, timeout=15).decode("utf-8", "ignore")
    except Exception:
        return None
    for pat in (r'article:published_time"\s+content="([^"]+)', r'content="([^"]+)"\s+property="article:published_time',
                r'"datePublished"\s*:\s*"([^"]+)', r'<time[^>]+datetime="([^"]+)'):
        m = re.search(pat, raw)
        if m:
            ts = parse_date(m.group(1))
            if ts:
                return ts
    return None


def html_list(name, known):
    page, pat = HTML_LISTS[name]
    raw = get(page).decode("utf-8", "ignore")
    rx = re.compile(pat)
    items, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw, re.I | re.S):
        u = urljoin(page, html.unescape(m.group(1))).split("#")[0]
        t = html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))
        t = re.sub(r"\s+", " ", t).strip()
        if not rx.match(u) or len(t) < 25 or u in seen:
            continue
        seen.add(u)
        items.append({"t": t, "u": u, "ts": None})
    items = items[:30]
    new = [it for it in items if it["u"] not in known][:15]
    for it in new:
        it["ts"] = published(it["u"])
    return items


def category(name, default, title):
    if NORWAY_RE.search(title):
        return "Norge"
    if NORDIC_RE.search(title):
        return "Norden"
    if name in ("NRK", "Forsvarets forum") and UKRAINE_RE.search(title):
        return "Krigen i Ukraina"
    if default in ("Norge",):
        return default
    if UKRAINE_RE.search(title):
        return "Krigen i Ukraina"
    if FPV_RE.search(title):
        return "Hobby og FPV"
    if EUROPE_RE.search(title):
        return "Europa"
    return default


def fetch_source(src, known=frozenset()):
    name, home, default, feeds = src
    errors = []
    tried = set()
    for attempt in (feeds, None):
        cands = attempt if attempt is not None else []
        if attempt is None:
            try:
                cands = discover(home)
            except Exception as e:  # noqa: BLE001
                errors.append(f"discover: {e}")
        for f in cands:
            if f in tried:
                continue
            tried.add(f)
            try:
                items = parse_feed(get(f))
            except Exception as e:  # noqa: BLE001
                errors.append(f"{f}: {e}")
                continue
            if items:
                return name, default, f, items, None
    if name in HTML_LISTS:
        try:
            items = html_list(name, known)
            if items:
                return name, default, HTML_LISTS[name][0] + " (page)", items, None
            errors.append("page: no article links matched")
        except Exception as e:  # noqa: BLE001
            errors.append(f"page: {e}")
    return name, default, None, [], "; ".join(errors)[-300:] or "no feed found"


def main():
    now = int(time.time())
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {"items": []}
    seen = {it["u"]: it for it in old.get("items", [])}
    nodate = set(old.get("nodate", []))  # list-page links without a date: checked once, then ignored
    status = []
    with ThreadPoolExecutor(10) as ex:
        results = list(ex.map(lambda src: fetch_source(src, frozenset(seen) | frozenset(nodate)), SOURCES))
    fresh = []
    for name, default, feed, items, err in results:
        status.append({"name": name, "ok": bool(feed), "n": len(items)})
        if err:
            print(f"[{name}] {err}", file=sys.stderr)
        else:
            print(f"[{name}] {len(items)} items from {feed}")
        for it in items:
            t = it["t"]
            if name in DRONE_ONLY and not DRONE_RE.search(t):
                continue
            if SKIP_RE.search(t):
                continue
            if name == "DIY Drones" and "/profiles/blogs/" not in it["u"]:
                continue  # the site's feed also lists profile updates and comments
            prev = seen.get(it["u"])
            if name in HTML_LISTS and not it["ts"] and not prev:
                nodate.add(it["u"])  # no publish date found: probably not an article
                continue
            ts = it["ts"] or (prev["ts"] if prev else now)
            ts = min(ts, now)
            fresh.append({"t": t, "u": it["u"], "s": name, "c": category(name, default, t), "ts": ts})
    # merge with what we had (sources that failed this run keep their headlines)
    by_url = {it["u"]: it for it in old.get("items", [])}
    for it in fresh:
        by_url[it["u"]] = it
    cutoff = now - KEEP_DAYS * 86400
    items, titles = [], set()
    for it in sorted(by_url.values(), key=lambda x: -x["ts"]):
        key = re.sub(r"\W+", "", it["t"].lower())[:80]
        if it["ts"] < cutoff or key in titles:
            continue
        titles.add(key)
        items.append(it)
    items = items[:MAX_ITEMS]
    nodate = sorted(nodate)[-600:]
    talked = hot(items, now)
    if talked == old.get("hot") and [i["u"] for i in items] == [i["u"] for i in old.get("items", [])] and nodate == old.get("nodate", []):
        print("No new headlines.")
        return
    data = {"updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": status, "hot": talked, "items": items, "nodate": nodate}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
        f.write("\n")
    print(f"Wrote {len(items)} headlines.")


if __name__ == "__main__":
    main()
