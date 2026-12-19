import sys, re, collections
sys.path.insert(0, "scraper")
import scrape as S
SM = sys.argv[1:]
for sm in SM:
    urls = S._sitemap_urls(sm, ".")
    pats = collections.Counter(re.sub(r"[^/]+$", "*", re.sub(r"https?://[^/]+", "", u))[:40] for u in urls)
    print(f"### {sm}: {len(urls)}\n   {pats.most_common(8)}\n   " + "\n   ".join(urls[:3] + urls[len(urls)//2:len(urls)//2+3]), flush=True)
    if urls:
        cand = [u for u in urls if re.search(r"product|/p/|/item|-p\d|prod|goods|\.html$", u)] or urls[len(urls)//2:]
        for u in cand[:2]:
            try:
                r = S.page_product(u, "USD"); print("   PAGE", r)
            except Exception as e:
                print("   PAGE ERR", u, e)
