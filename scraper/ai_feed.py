#!/usr/bin/env python3
"""Live headline list for the AI tab ("Siste nytt").

Same idea as news_feed.py (which belongs to the News tab and is only imported here):
reads every source in ai_sources.json, tags each headline with a category and writes
docs/ai/latest.json. Runs every 10 minutes in GitHub Actions. No AI: headlines stay in
the source's own language, with a link.

A source needs only a name and an address. Tried in order: its own feeds, the feed the
site announces, common feed addresses, its list page, and last Google News' public feed.
"""
import datetime, html, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin, urlparse
import xml.etree.ElementTree as ET

from news_feed import ROOT, discover, get, parse_date, parse_feed, strip_ns
from news_tools import hot

SRC = os.path.join(ROOT, "scraper", "ai_sources.json")
OUT = os.path.join(ROOT, "docs", "ai", "latest.json")
KEEP_DAYS = 7
MAX_ITEMS = 300
PER_SOURCE = 20     # so one busy site doesn't fill the list

# Must match AI_CATS in docs/index.html and SECTIONS in ai_tools.py.
CATS = {"tools": "Nye verktøy", "models": "Chatboter og modeller", "media": "Bilde, video og lyd",
        "code": "Koding og agenter", "local": "Kjør selv", "other": "AI ellers"}

AI_RE = re.compile(r"\b(a\.?i\.?|ai-\w+|\w+-ai|artificial intelligence|machine learning|llms?|gpt\S*|chatgpt|openai|anthropic|claude|gemini|"
                   r"copilot|deepmind|mistral|llama|qwen|deepseek|grok|xai|midjourney|sora|veo|runway|firefly|stable diffusion|"
                   r"elevenlabs|hugging ?face|chatbots?|generative|deepfakes?|neural|agentic|agents|language models?|perplexity|cursor|ollama)\b", re.I)
SKIP_RE = re.compile(r"\b(coupons?|promo codes?|% off|\$\d+ off|black friday|cyber monday|webinar|sponsored|best deals?|deals? (of|on)|"
                     r"stocks?|shares (rise|fall|jump|slip)|horoscope|crossword|nyt connections)\b", re.I)
BUSINESS = re.compile(r"\b(raises?|funding|valuation|ipo|acqui\w+|lawsuit|sues?|sued|court|judge|regulat\w+|senate|congress|eu ai act|"
                      r"layoffs?|data cent(er|re)s?|investors?|billion|copyright|ban(s|ned)?|antitrust|earnings|chips?|tariffs?|hack(s|ed|er|ers|ing)?|breach\w*|theft|stolen|stole|fbi|privacy|complaint|class action|investigat\w+|arrests?|employees|chief|ceo)\b", re.I)
MEDIA = re.compile(r"\b(images?|photos?|photoshop|lightroom|video|film(s|making)?|movies?|music|songs?|audio|voices?|speech|dubbing|text-to-\w+|"
                   r"midjourney|sora|veo|runway|firefly|kling|luma|pika|suno|udio|elevenlabs|stable diffusion|flux|nano banana|canva|figma|"
                   r"davinci resolve|premiere|3d|animation|design(er)?)\b", re.I)
CODE = re.compile(r"\b(cod(e|er|ing)|codex|developers?|programm\w+|github|cursor|windsurf|replit|lovable|bolt|vibe.cod\w+|devin|ides?|sdk|api|"
                  r"mcp|agents?|agentic|software engineer\w*|pull requests?|terminal|cli)\b", re.I)
LOCAL = re.compile(r"\b(open.?source\w*|open.?weights?|open.?models?|local(ly)?|self.host\w*|ollama|llama\.cpp|lm studio|comfyui|gguf|quantiz\w+|"
                   r"on.device|raspberry pi|hugging ?face|qwen\S*|deepseek\S*|gemma\S*|mistral|llama)\b", re.I)
MODELS = re.compile(r"\b(chatgpt|gpt-?\S+|claude|gemini|copilot|grok|perplexity|chatbots?|assistants?|siri|alexa|language models?|llms?|"
                    r"reasoning models?|new model|frontier models?|opus|sonnet|haiku|notebooklm)\b", re.I)
TOOLS = re.compile(r"\b(show hn|launch hn|launch(es|ed)?|new (app|tool|feature)s?|(app|tool|plugin|extension)s? (for|that|to)|how to|hands.on|"
                   r"tested|i tried|rolls? out|now available|free|tips|guide)\b", re.I)


def category(src, title):
    d = src.get("cat", "other")
    if src.get("tools") or src["name"] == "Product Hunt":
        return CATS["tools"]
    if src.get("api") and re.search(r"^[\w.-]+(:| \([a-z0-9 ]+\) from) ", title):
        return CATS["local"]  # models and projects from Hugging Face and GitHub
    if BUSINESS.search(title):
        return CATS["other"]
    for key, rx in (("media", MEDIA), ("local", LOCAL), ("code", CODE), ("models", MODELS), ("tools", TOOLS)):
        if rx.search(title):
            return CATS[key]
    return CATS[d]


def wanted(src, t):
    return len(t) >= 8 and not SKIP_RE.search(t) and (not src.get("ai_only") or bool(AI_RE.search(t)))


def clean(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(t or "")))).strip()


def taglines(raw):
    """Product Hunt: the title is only the product's name, the text says what it does."""
    out = {}
    for el in ET.fromstring(raw.lstrip()).iter():
        if strip_ns(el.tag) not in ("item", "entry"):
            continue
        u = x = ""
        for c in el:
            n = strip_ns(c.tag)
            if n == "link":
                u = c.get("href") or (c.text or "").strip() or u
            elif n in ("content", "summary", "description"):
                m = re.search(r"<p>(.*?)</p>", c.text or "", re.S)
                x = x or clean(m.group(1) if m else c.text)
        out[u] = x[:110]
    return out


def article(url):
    """(title, time) from an article page."""
    try:
        raw = get(url, timeout=12).decode("utf-8", "ignore")
    except Exception:
        return None, None
    t = None
    for pat in (r'<meta[^>]+property=["\']og:title["\'][^>]+content="([^"]+)"', r'<meta[^>]+content="([^"]+)"[^>]+property=["\']og:title["\']',
                r"<title[^>]*>(.*?)</title>"):
        m = re.search(pat, raw, re.I | re.S)
        if m:
            t = re.sub(r"\s+[|\\–—-]\s+(Anthropic|Runway|ElevenLabs|Stanford HAI|AI Magazine|Futurepedia|Future Tools|Toolify)\b.*$", "", clean(m.group(1)))
            t = re.sub(r"^Future Tools - ", "", t)
            break
    ts = None
    for pat in (r'article:published_time"\s+content="([^"]+)', r'content="([^"]+)"\s+property="article:published_time',
                r'\\?"(?:datePublished|publishedOn|publishedAt|published_at)\\?"\s*:\s*\\?"([^"\\]+)', r'<time[^>]+datetime="([^"]+)'):
        m = re.search(pat, raw, re.I)
        ts = parse_date(m.group(1)) if m else None
        if ts:
            break
    if not ts:
        m = re.search(r">\s*(?:Published\s+)?((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}, 20\d\d)", raw)
        if m:
            try:
                d = datetime.datetime.strptime(re.sub(r"^(\w{3})\w*\.?", r"\1", m.group(1)), "%b %d, %Y")
                ts = int(d.replace(hour=8, tzinfo=datetime.timezone.utc).timestamp())
            except ValueError:
                pass
    return t, ts


def page_list(src, known):
    page, rx = src["page"], re.compile(src["link"])
    raw = get(page).decode("utf-8", "ignore")
    urls = []
    for m in re.finditer(r'href=["\']([^"\']+)["\']', raw):
        u = urljoin(page, html.unescape(m.group(1))).split("#")[0].split("?")[0]
        if rx.match(u) and u not in urls:
            urls.append(u)
    urls = urls[:40]
    if not urls:
        raise RuntimeError("no links matched")
    if src.get("tools"):  # directories have no dates: a tool counts from the day it is first seen; the first read only takes stock
        first = not any(u.startswith("https://" + urlparse(page).netloc) for u in known)
        new = [] if first else [u for u in urls if u not in known][:6]
        items = [{"t": article(u)[0], "u": u, "ts": int(time.time())} for u in new]
        got = [i for i in items if i["t"]]
        return got, [u for u in urls if u not in new] + [i["u"] for i in got]
    items, dead = [], []
    for u in [u for u in urls if u not in known][:8]:
        t, ts = article(u)
        if t and ts:
            items.append({"t": t, "u": u, "ts": ts})
        elif t:
            dead.append(u)  # no date: probably not an article
    return items, dead


def api(src):
    now = time.time()
    if src["api"] == "github":
        since = time.strftime("%Y-%m-%d", time.gmtime(now - 14 * 86400))
        out = []
        for topic in ("artificial-intelligence", "ai", "llm"):
            d = json.loads(get(f"https://api.github.com/search/repositories?q=topic:{topic}+created:%3E{since}+stars:%3E300&sort=stars&per_page=10"))
            out += [{"t": f"{r['name']}: {clean(r.get('description'))[:120]}", "u": r["html_url"], "ts": parse_date(r["created_at"])}
                    for r in d.get("items", []) if r.get("description") and r["description"].isascii()]
        return out
    d = json.loads(get("https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=40"))
    return [{"t": f"{m['id'].split('/')[-1]} ({(m.get('pipeline_tag') or 'model').replace('-', ' ')}) from {m['id'].split('/')[0]}",
             "u": "https://huggingface.co/" + m["id"], "ts": parse_date(m.get("createdAt"))}
            for m in d if m.get("likes", 0) >= 100 and now - (parse_date(m.get("createdAt")) or 0) < KEEP_DAYS * 86400][:8]


def fetch(src, known):
    """name, how it was read, items, links to remember, error"""
    errs, tried, extra = [], set(), []
    if src.get("api"):
        try:
            extra = api(src)
        except Exception as e:  # noqa: BLE001
            errs.append(f"api: {e}")
        if not src.get("feeds"):
            return src, "api" if extra or not errs else None, extra, [], "; ".join(errs)

    def feeds():
        yield from src.get("feeds", [])
        if src.get("page"):
            return
        try:
            yield from discover(src["url"])
        except Exception as e:  # noqa: BLE001
            errs.append(f"discover: {e}")
        base = src["url"].rstrip("/")
        yield from (base + "/feed/", base + "/rss.xml", base + "/feed.xml")
    for f in feeds():
        if f in tried or "/comments/" in f:
            continue
        tried.add(f)
        try:
            raw = get(f, timeout=15)
            items = parse_feed(raw)
            if not items:
                continue
            for it in items:
                it["t"] = clean(it["t"])
            if src.get("tagline"):
                tl = taglines(raw)
                for it in items:
                    if tl.get(it["u"]):
                        it["t"] += ": " + tl[it["u"]]
            return src, f, items + extra, [], None
        except Exception as e:  # noqa: BLE001
            errs.append(f"{f}: {e}")
    if src.get("page"):
        try:
            items, dead = page_list(src, known)
            return src, src["page"] + " (page)", items, dead, None
        except Exception as e:  # noqa: BLE001
            errs.append(f"page: {e}")
    if not src.get("tools"):
        p = urlparse(src["url"])
        host = p.netloc.removeprefix("www.")
        g = f"https://news.google.com/rss/search?q={quote(f"site:{src.get('google', host)} AI when:{KEEP_DAYS}d")}&hl=en-US&gl=US&ceid=US:en"
        try:
            items = parse_feed(get(g))
            for it in items:
                it["t"] = re.sub(r"\s+-\s+[^-]{2,40}$", "", clean(it["t"]))
            if items:
                return src, "Google News", items + extra, [], None
        except Exception as e:  # noqa: BLE001
            errs.append(f"google: {e}")
    return src, None, extra, [], "; ".join(errs)[-400:] or "nothing found"


def main():
    now = int(time.time())
    sources = json.load(open(SRC, encoding="utf-8"))["sources"]
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {}
    by = {s["name"]: s for s in sources}
    # earlier headlines go through today's rules again, so a changed rule or a removed source works at once
    prev = {it["u"]: {**it, "t": re.sub(r"^Future Tools - ", "", it["t"]), "c": category(by[it["s"]], it["t"])} for it in old.get("items", []) if it["s"] in by and wanted(by[it["s"]], it["t"])}
    nodate = list(old.get("nodate", []))
    known = frozenset(prev) | frozenset(nodate)
    with ThreadPoolExecutor(16) as ex:
        results = list(ex.map(lambda s: fetch(s, known), sources))
    status = []
    for src, how, items, dead, err in results:
        name = src["name"]
        status.append({"name": name, "url": src["url"], "ok": bool(how)})
        print(f"[{name}] {len(items)} from {how}" if how else f"[{name}] FAILED {err}")
        nodate += [u for u in dead if u not in known]
        n = 0
        for it in sorted(items, key=lambda x: -(x["ts"] or 0)):
            t = it["t"]
            if not wanted(src, t):
                continue
            was = prev.get(it["u"])
            ts = min(it["ts"] or (was["ts"] if was else now), now)
            if ts < now - KEEP_DAYS * 86400:
                if how and how.endswith("(page)") and it["u"] not in known:
                    nodate.append(it["u"])  # old article: don't open it again on every run
                continue
            n += 1
            if n > src.get("max", PER_SOURCE):
                break
            prev[it["u"]] = {"t": t, "u": it["u"], "s": name, "c": category(src, t), "ts": ts}
    items, titles = [], set()
    for it in sorted(prev.values(), key=lambda x: -x["ts"]):
        key = re.sub(r"\W+", "", it["t"].lower())[:80]
        if it["ts"] < now - KEEP_DAYS * 86400 or key in titles:
            continue
        titles.add(key)
        items.append(it)
    items = items[:MAX_ITEMS]
    if not items:
        sys.exit("No headlines at all, keeping the old list.")
    nodate = nodate[-2500:]
    talked = hot([i for i in items if i["s"] not in ("GitHub", "Hugging Face", "Product Hunt")], now)
    if (talked, items, nodate, status) == tuple(old.get(k) for k in ("hot", "items", "nodate", "sources")):
        print("No new headlines.")
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "sources": status, "hot": talked,
                   "items": items, "nodate": nodate}, f, ensure_ascii=False, indent=0)
        f.write("\n")
    print(f"Wrote {len(items)} headlines from {sum(s['ok'] for s in status)} of {len(status)} sources.")


if __name__ == "__main__":
    main()
