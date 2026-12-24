#!/usr/bin/env python3
"""Helpers for the News tab. No AI and no network here.

  python3 scraper/news_tools.py build            rebuild search.json, related.json and feed.xml from the editions
  python3 scraper/news_tools.py check 2026-12-24 check one edition before it is published (exit code 1 = must be fixed)
  python3 scraper/news_tools.py seen "words"     list earlier stories that match, to see if a story has been told before

The editions themselves (docs/news/YYYY-MM-DD.json) are never changed by this script.
"""
import collections, datetime, email.utils, glob, html, json, math, os, re, sys, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEWS = os.path.join(ROOT, "docs", "news")
SITE = "https://elvisfpv1.github.io/new-fpv-stuff/"
SECTIONS = ["Norge", "Norden", "Europa", "Resten av verden", "Hobby og FPV", "Krigen i Ukraina"]

# Topics readers can browse on the News tab. Tested against headline + text.
TOPICS = [
    ("FPV-deler", r"flight ?controller|flykontroll|\bESC\b|\bVTX|videosender|\bmotor(?:en|er|ene)? (?:på|med) \d|\bKV\b|\bstator|propell|goggles|FPV-brille|Betaflight|\bINAV\b|ExpressLRS|\bELRS\b|EdgeTX|RadioMaster|Walksnail|HDZero|\bO[34]\b|gyro|LiPo|Li-ion|battericelle|kretskort|radiomottaker|termisk kamera|varmekamera"),
    ("Fiberoptikk", r"fiber(?:optisk|optikk|kabel|spole|styrt|drone|-)|optisk fiber"),
    ("Avskjæringsdroner", r"avskjæring|dronejeger|interceptor"),
    ("Dronemottiltak", r"antidrone|motdrone|mottiltak mot|dronedeteksjon|droneforsvar|C-UAS|jamm(?:e|ing)|støysend|elektronisk krigføring|Droneshield|D-Fend|radar"),
    ("KI og autonomi", r"\bKI\b|\bKI-|kunstig intelligens|autonom|maskinsyn|dronesverm|droneverm|\bsverm"),
    ("Uten GPS", r"uten GPS|GPS-uavhengig|GNSS|visuell navigasjon|optisk navigasjon|terrengnavigasjon|spoofing"),
    ("Starlink og samband", r"Starlink|satellittsamband|mesh|radiosamband|radiolink|datalink"),
    ("Bakkeroboter", r"bakkerobot|bakkedrone|\bUGV|ubemann\w+ kjøretøy"),
    ("Jetdroner", r"jetdrone|jetdrev|Geran-[345]|jetmotor"),
    ("Penger og fabrikker", r"milliard|millioner (?:kroner|dollar|euro)|fabrikk|kontrakt|investor|verdsatt"),
    ("Politi og redning", r"\bpoliti|brannvesen|redning|leteaksjon|savnet"),
]
TOPIC_RX = [(n, re.compile(p, re.I)) for n, p in TOPICS]

STOP = set("""og i på av til for med det den de som er en et å har fra ikke om men så ble blir var kan skal vil mot etter over under ved mer
enn også sin sine sitt seg nå når eller man hva hvor alle andre år være får fikk opp ut inn ned nye ny nytt første flere mange bare selv
the a an and of to in on for with is are was were be by at from as it its this that has have will says new after over into up out how why what
drone droner dronen dronene drones uav uas fpv unmanned uncrewed russland russisk russiske ukraina ukrainsk ukrainske russia russian russias ukraine ukrainian ukraines
million millioner millions hundre tusen video could would than more one first two their his her not but can now about us""".split())


def slug(title):
    """Stable link name for a story. Must match nwSlug() in docs/index.html."""
    s = title.lower().replace("æ", "ae").replace("ø", "o").replace("å", "a")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60].strip("-")


def words(text):
    return re.findall(r"[0-9a-zæøåäöüéíó][0-9a-zæøåäöüéíó-]*", text.lower())


def tokens(text):
    out = set()
    for w in re.findall(r"[0-9a-zæøåäöüéíó]+", text.lower()):
        if w in STOP or len(w) < 3 or w.isdigit():
            continue
        if len(w) > 4 and w.endswith("s"):
            w = w[:-1]
        out.add(w)
    return out


def body(st):
    return " ".join(st.get("paras") or [])


def topics(st):
    t = st["title"] + " " + body(st)
    return [n for n, rx in TOPIC_RX if rx.search(t)]


def load(date=None):
    files = [os.path.join(NEWS, date + ".json")] if date else sorted(glob.glob(os.path.join(NEWS, "20??-??-??.json")))
    return [json.load(open(f, encoding="utf-8")) for f in files]


def stories(eds):
    for ed in eds:
        for sec in ed.get("sections") or []:
            for st in sec.get("stories") or []:
                yield ed["date"], sec["name"], st


def names(text):
    """Proper names and model names: words with a capital or digit that do not start a sentence."""
    out = set()
    for m in re.finditer(r"(?<![.!?:«–] )(?<!^)\b([A-ZÆØÅ][\wæøåÆØÅ]+(?:-[\w]+)*|[\wæøå]+-?\d+[\w-]*)", text):
        w = m.group(1).lower()
        if len(w) > 2 and w not in STOP and not w.isdigit():
            out.add(re.sub(r"s$", "", w) if len(w) > 4 else w)
    return out


COMMON = set("""danmark dansk danske norge norsk norske sverige svensk svenske finland finsk finske tyskland tysk tyske polen polsk polske britisk britiske
fransk franske amerikansk amerikanske kina kinesisk kinesiske europa europeisk nato luftrommet jetdrone jetdroner jetdrevne jetdrevet starlink avskjæringsdrone
avskjæringsdroner batteribytte politiet militære dollar kroner euro gratis mener lager leverer viser hevder levert million milliard angrep angriper millioner
mini fire rett program system systems første drept henter""".split())


def related(rows, top=3, days=60):
    """Earlier stories about the same thing: a rare word in both headlines (company, model, place) plus shared names in the text."""
    sig = [names(st["title"]) | names(body(st)) for _, _, st in rows]
    head = [{w[:7] for w in tokens(st["title"]) if w not in COMMON and len(w) > 2} for _, _, st in rows]
    df = collections.Counter(w for s in sig for w in s)
    hf = collections.Counter(w for s in head for w in s)
    n = len(rows)
    lim = max(6, n * 0.02)
    idf = lambda w: math.log((n + 1) / (df[w] or 1))
    norm = [math.sqrt(sum(idf(w) ** 2 for w in s)) or 1 for s in sig]
    out = {}
    for i, (d, _, st) in enumerate(rows):
        best = []
        d0 = datetime.date.fromisoformat(d)
        pre = {w[:7] for w in sig[i]}
        for j in range(i):
            dj = rows[j][0]
            if dj >= d or (d0 - datetime.date.fromisoformat(dj)).days > days:
                continue
            shared = [w for w in head[i] & head[j] if hf[w] <= lim and w in pre]  # the shared word must also be a name
            score = sum(idf(w) ** 2 for w in sig[i] & sig[j]) / (norm[i] * norm[j])
            if shared and score >= .08:
                best.append((score, dj, rows[j][2]["title"]))
        if best:
            best.sort(reverse=True)
            out[d + "/" + slug(st["title"])] = [[x[1], x[2]] for x in sorted(best[:top], key=lambda x: x[1], reverse=True)]
    return out


def dump(name, data):
    path = os.path.join(NEWS, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    return os.path.getsize(path)


def feed(rows, limit=60):
    def x(s):
        return html.escape(s, quote=True)

    items = []
    for d, sec, st in sorted(rows, key=lambda r: r[0], reverse=True)[:limit]:
        link = f"{SITE}#news/{d}/{slug(st['title'])}"
        day = datetime.datetime.fromisoformat(d + "T05:00:00+00:00")
        src = ", ".join(l["name"] for l in st.get("links") or [])
        text = "\n\n".join(st.get("paras") or []) + (f"\n\nKilder: {src}" if src else "")
        items.append(f"<item><title>{x(st['title'])}</title><link>{x(link)}</link><guid isPermaLink=\"true\">{x(link)}</guid>"
                     f"<pubDate>{email.utils.format_datetime(day)}</pubDate><category>{x(sec)}</category><description>{x(text)}</description></item>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
           f"<title>Dronenyheter</title><link>{SITE}#news</link><description>Daglige dronenyheter på norsk</description><language>nb</language>"
           f'<atom:link href="{SITE}news/feed.xml" rel="self" type="application/rss+xml"/>\n' + "\n".join(items) + "\n</channel></rss>\n")
    with open(os.path.join(NEWS, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(xml)


def build():
    rows = list(stories(load()))
    idx = []
    for d, sec, st in rows:
        text = body(st)
        head = set(words(st["title"]))
        bag = sorted({w for w in words(text) if len(w) > 2 and w not in STOP} - head)
        first = (st.get("paras") or [""])[0]
        idx.append({"d": d, "c": sec, "t": st["title"], "x": first[:170].rsplit(" ", 1)[0] + "…" if len(first) > 170 else first,
                    "g": topics(st), "s": [l["name"] for l in st.get("links") or []], "w": " ".join(bag)})
    idx.reverse()
    a = dump("search.json", {"topics": [n for n, _ in TOPICS], "items": idx})
    rel = related(rows)
    b = dump("related.json", rel)
    feed(rows)
    print(f"{len(idx)} stories indexed ({a // 1024} KB), {len(rel)} with earlier coverage ({b // 1024} KB), feed.xml written")


SKIP = re.compile(r"\b(Osmo|Insta360|GoPro|action-?kamera\w*|undervannsdrone\w*|dronelevering\w*|pakkelevering\w*|FAA|FCC)\b", re.I)


def check(date):
    bad, warn = [], []
    ed = load(date)[0]
    raw = open(os.path.join(NEWS, date + ".json"), encoding="utf-8").read()
    if re.search(r"\bE" r"MT\b", raw):
        bad.append("The name of the audio show is in the text. It must never be on the website.")
    if ed.get("date") != date:
        bad.append("The date in the file does not match the file name.")
    for k in ("title", "intro", "outro"):
        if not ed.get(k):
            bad.append(f"Missing «{k}».")
    order = [s["name"] for s in ed.get("sections", [])]
    for n in order:
        if n not in SECTIONS:
            bad.append(f"Unknown section «{n}».")
    if len(order) != len(set(order)):
        bad.append("The same section is listed twice.")
    old = [r for r in stories(load()) if r[0] < date]
    urls = {}
    for d, _, st in old:
        for l in st.get("links") or []:
            urls.setdefault(l["url"].split("?")[0].rstrip("/"), (d, st["title"]))
    mine = list(stories([ed]))
    seen = set()
    n = noimg = 0
    for _, sec, st in mine:
        t = st["title"]
        n += len(words(body(st)))
        if not st.get("paras"):
            bad.append(f"No text: {t}")
        if not st.get("links"):
            bad.append(f"No source link: {t}")
        if slug(t) in seen:
            bad.append(f"Two stories with the same headline: {t}")
        seen.add(slug(t))
        for l in st.get("links") or []:
            if not l.get("url", "").startswith("https://") and not l.get("url", "").startswith("http://"):
                bad.append(f"Bad link in: {t}")
            hit = urls.get(l.get("url", "").split("?")[0].rstrip("/"))
            if hit:
                warn.append(f"Article already used {hit[0]} («{hit[1]}»). Keep «{t}» only if it tells something new.")
        if not st.get("image"):
            noimg += 1
        elif not st.get("imageCredit"):
            warn.append(f"Picture without credit: {t}")
        if SKIP.search(t):
            warn.append(f"Looks like a topic the project leaves out: {t}")
    rel = related(old + mine)
    for d, _, st in mine:
        for r in rel.get(d + "/" + slug(st["title"]), []):
            warn.append(f"May be told before, {r[0]}: «{r[1]}» ~ «{st['title']}»")
    if n < 2400:
        warn.append(f"Only {n} words. Aim for 3000–6000 when there is enough real news (never pad).")
    tags = collections.Counter(g for *_, st in mine for g in topics(st))
    if not tags["FPV-deler"]:
        warn.append("No story about FPV parts or components. Look at Oscar Liang, dev.ua, Militarnyi and The Defender once more.")
    print(f"{date}: {len(mine)} stories, {n} words, about {round(n / 160)} min reading, {noimg} without picture. Topics: {dict(tags)}")
    for w in warn:
        print("  NOTE ", w)
    for b in bad:
        print("  FIX  ", b)
    idx = json.load(open(os.path.join(NEWS, "index.json"), encoding="utf-8"))["posts"]
    dates = [p["date"] for p in idx]
    have = {e["date"] for e in load()}
    if len(dates) != len(set(dates)) or set(dates) != have:
        bad.append("index")
        print("  FIX   index.json does not list exactly the editions in docs/news:", sorted(set(dates) ^ have))
    print("OK" if not bad else f"{len(bad)} thing(s) must be fixed")
    return 1 if bad else 0


def seen(q):
    want = tokens(q)
    hits = []
    for d, sec, st in stories(load()):
        have = tokens(st["title"] + " " + body(st))
        k = len(want & have)
        if k:
            hits.append((k / max(1, len(want)), d, sec, st["title"]))
    hits.sort(reverse=True)
    for h in hits[:8]:
        if h[0] >= .5:
            print(f"{h[0]:.0%}  {h[1]}  [{h[2]}] {h[3]}")
    if not hits or hits[0][0] < .5:
        print("Not told before.")


# ---- «Mest omtalt»: headlines from several sources about the same event ----
def hot(items, now, hours=72, top=5):
    items = [it for it in items if it["ts"] > now - hours * 3600]
    sig = [tokens(it["t"]) for it in items]
    df = collections.Counter(w for s in sig for w in s)
    n = max(len(items), 1)
    idf = {w: math.log((n + 1) / c) for w, c in df.items()}
    norm = [math.sqrt(sum(idf[w] ** 2 for w in s)) or 1 for s in sig]

    def sim(i, j):
        common = sig[i] & sig[j]
        return sum(idf[w] ** 2 for w in common) / (norm[i] * norm[j]) if len(common) >= 2 else 0

    groups = []  # a headline must be close to the group's average, so chains of loosely related stories don't form
    for i in sorted(range(len(items)), key=lambda i: items[i]["ts"]):
        best, bs = None, .24
        for g in groups:
            s = sum(sim(i, j) for j in g) / len(g)
            if s > bs:
                best, bs = g, s
        if best is None:
            groups.append([i])
        else:
            best.append(i)
    out = []
    for g in groups:
        src = {}
        for i in sorted(g, key=lambda i: -items[i]["ts"]):
            src.setdefault(items[i]["s"], items[i])
        if len(src) < 2:
            continue
        L = list(src.values())
        out.append({"t": L[0]["t"], "c": collections.Counter(x["c"] for x in L).most_common(1)[0][0], "ts": L[0]["ts"],
                    "l": [{"s": x["s"], "u": x["u"]} for x in L]})
    out.sort(key=lambda x: (-len(x["l"]), -x["ts"]))
    return out[:top]


if __name__ == "__main__":
    a = sys.argv[1:] or ["build"]
    if a[0] == "build":
        build()
    elif a[0] == "check" and len(a) > 1:
        sys.exit(check(a[1]))
    elif a[0] == "seen" and len(a) > 1:
        seen(" ".join(a[1:]))
    else:
        sys.exit(__doc__)
