#!/usr/bin/env python3
"""Helpers for the AI tab. No AI and no network here.

  python3 scraper/ai_tools.py build             rebuild index.json, search.json, related.json and feed.xml from the editions
  python3 scraper/ai_tools.py check 2026-12-31  check one edition before it is published (exit code 1 = must be fixed)
  python3 scraper/ai_tools.py seen "words"      list earlier stories that match, to see if a story has been told before

Uses the functions in news_tools.py (News tab) on docs/ai/ instead of docs/news/. The editions are never changed.
"""
import collections, datetime, email.utils, html, json, os, re, sys

import news_tools as nt

nt.NEWS = AI = os.path.join(nt.ROOT, "docs", "ai")
# Must match AI_CATS in docs/index.html and CATS in ai_feed.py.
SECTIONS = ["Nye verktøy", "Chatboter og modeller", "Bilde, video og lyd", "Koding og agenter", "Kjør selv", "AI ellers"]
nt.TOPICS = [
    ("Gratis å prøve", r"\bgratis\b|uten kostnad|gratisversjon"),
    ("Mobil og Mac", r"iPhone|\biOS\b|iPad|\bMac\b|macOS|Android|Siri|Apple Intelligence"),
    ("Bilder og foto", r"\bbilde(?:r|ne|t|generator\w*|redigering\w*)?\b|\bfoto|Photoshop|Lightroom|Midjourney|Firefly|Ideogram"),
    ("Video", r"\bvideo|\bfilm|Runway|\bSora\b|\bVeo\b|Kling|Premiere|DaVinci"),
    ("Lyd og stemme", r"\blyd|\bstemme|musikk|opplesning|transkriber|ElevenLabs|Suno"),
    ("Koding", r"\bkod(?:e|ing|er)|utvikler|programmer|Codex|Claude Code|Cursor|GitHub"),
    ("Agenter", r"\bagent"),
    ("Åpne modeller", r"åpen kildekode|åpne modell|åpne vekter|Hugging Face|Ollama|lokalt|\bGGUF\b"),
    ("Kontor og søk", r"dokument|regneark|e-post|presentasjon|\bsøk(?:et|emotor)?\b|kalender|notat"),
    ("Sikkerhet og personvern", r"personvern|sikkerhet|hack|datainnbrudd|lekk|svindel|deepfake"),
    ("Lover og penger", r"milliard|rettssak|søksmål|\bEU\b|regulering|forbud|opphavsrett|børs"),
]
nt.TOPIC_RX = [(n, re.compile(p, re.I)) for n, p in nt.TOPICS]
# Words that are in every other AI headline and so don't show that two stories are about the same thing.
nt.STOP |= set("ai ki model models modell modeller modellen kunstig intelligens bruker brukere verktøy app appen google openai anthropic microsoft meta".split())


def feed(rows, limit=60):
    x = lambda s: html.escape(s, quote=True)
    items = []
    for d, sec, st in sorted(rows, key=lambda r: r[0], reverse=True)[:limit]:
        link = f"{nt.SITE}#ai/{d}/{nt.slug(st['title'])}"
        day = datetime.datetime.fromisoformat(d + "T05:00:00+00:00")
        text = "\n\n".join(st.get("paras") or []) + "\n\nKilder: " + ", ".join(l["name"] for l in st.get("links") or [])
        items.append(f"<item><title>{x(st['title'])}</title><link>{x(link)}</link><guid isPermaLink=\"true\">{x(link)}</guid>"
                     f"<pubDate>{email.utils.format_datetime(day)}</pubDate><category>{x(sec)}</category><description>{x(text)}</description></item>")
    with open(os.path.join(AI, "feed.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
                f"<title>AI-nyheter</title><link>{nt.SITE}#ai</link><description>Daglige AI-nyheter på norsk</description><language>nb</language>"
                f'<atom:link href="{nt.SITE}ai/feed.xml" rel="self" type="application/rss+xml"/>\n' + "\n".join(items) + "\n</channel></rss>\n")


nt.feed = feed


def build():
    eds = sorted(nt.load(), key=lambda e: e["date"], reverse=True)
    with open(os.path.join(AI, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"posts": [{"date": e["date"], "title": e["title"]} for e in eds]}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    nt.build()


def check(date):
    bad, warn = [], []
    ed = nt.load(date)[0]
    if re.search(r"\bE" r"MT\b", json.dumps(ed, ensure_ascii=False)):
        bad.append("A word that must never be on the website is in the text.")
    if ed.get("date") != date:
        bad.append("The date in the file does not match the file name.")
    bad += [f"Missing «{k}»." for k in ("title", "intro", "outro") if not ed.get(k)]
    order = [s["name"] for s in ed.get("sections", [])]
    if order != [n for n in SECTIONS if n in order]:
        bad.append(f"Sections must be from this list, once each and in this order: {SECTIONS}")
    old = [r for r in nt.stories(nt.load()) if r[0] < date]
    used = {l["url"].split("?")[0].rstrip("/"): (d, st["title"]) for d, _, st in old for l in st.get("links") or []}
    mine, seen, n = list(nt.stories([ed])), set(), 0
    for _, _, st in mine:
        t = st["title"]
        n += len(nt.words(nt.body(st)))
        if not st.get("paras") or not st.get("links"):
            bad.append(f"No text or no source link: {t}")
        if nt.slug(t) in seen:
            bad.append(f"Two stories with the same headline: {t}")
        seen.add(nt.slug(t))
        for l in st.get("links") or []:
            if not re.match(r"https?://", l.get("url", "")):
                bad.append(f"Bad link in: {t}")
            hit = used.get(l.get("url", "").split("?")[0].rstrip("/"))
            if hit:
                warn.append(f"Article already used {hit[0]} («{hit[1]}»): {t}")
        if st.get("image") and not st.get("imageCredit"):
            warn.append(f"Picture without credit: {t}")
    rel = nt.related(old + mine)
    warn += [f"May be told before, {r[0]}: «{r[1]}» ~ «{st['title']}»" for d, _, st in mine for r in rel.get(d + "/" + nt.slug(st["title"]), [])]
    c = collections.Counter(sec for _, sec, _ in mine)
    if c["AI ellers"] > len(mine) / 3:
        warn.append("More than a third is general AI news. The tab is mainly about tools the reader can use.")
    print(f"{date}: {len(mine)} stories, {n} words, {sum(not s.get('image') for *_, s in mine)} without picture. {dict(c)}")
    for w in warn:
        print("  NOTE ", w)
    for b in bad:
        print("  FIX  ", b)
    print("OK" if not bad else f"{len(bad)} thing(s) must be fixed")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:] or ["build"]
    if a[0] == "build":
        build()
    elif a[0] == "check" and len(a) > 1:
        sys.exit(check(a[1]))
    elif a[0] == "seen" and len(a) > 1:
        nt.seen(" ".join(a[1:]))
    else:
        sys.exit(__doc__)
