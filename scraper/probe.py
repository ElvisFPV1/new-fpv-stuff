import sys, json
sys.path.insert(0, "scraper")
import scrape as S
L = json.load(open("scraper/blocked.json"))
for mode, key, url, kind in L:
    out = []
    for prof in ("chrome",):
        try:
            r = S.creq.get(url, headers=S.HEADERS, impersonate=prof, timeout=20, allow_redirects=True)
            t = r.text
            out.append(f"{r.status_code} -> {str(r.url)[:60]} len={len(t)} title={t[t.find('<title>')+7:t.find('</title>')][:50]!r} cf={'cf-chl' in t or 'Just a moment' in t}")
        except Exception as e:
            out.append("ERR " + str(e)[:90])
    print(f"{key:14s} {url:40s} {' | '.join(out)}", flush=True)
