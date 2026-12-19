import sys, re, json
sys.path.insert(0, "scraper")
import scrape as S
SITES = sys.argv[1:]
def n_shop(base):
    tot = 0
    for p in range(1, 30):
        try:
            j = S.get(f"{base}/products.json?limit=250&page={p}", want_json=True, tries=1, timeout=20)
        except Exception as e:
            return tot if tot else f"err {str(e)[:30]}"
        k = len(j.get("products", [])) if isinstance(j, dict) else 0
        tot += k
        if k < 250: return tot
    return tot
def n_woo(base):
    try:
        r = S.creq.get(base + "/wp-json/wc/store/v1/products?per_page=1", headers=S.HEADERS, impersonate="chrome", timeout=20)
        return f"{r.status_code} total={r.headers.get('X-WP-Total')}" if r.status_code == 200 and r.text.strip().startswith("[") else f"{r.status_code}"
    except Exception as e:
        return "err " + str(e)[:30]
def n_sitemap(base):
    out = []
    for p in ("/sitemap.xml", "/sitemap_index.xml", "/robots.txt"):
        try:
            t = S.get(base + p, tries=1, timeout=20)
            locs = re.findall(r"<loc>([^<]+)</loc>|Sitemap:\s*(\S+)", t)
            out.append(f"{p}:{len(locs)} " + " ".join((a or b) for a, b in locs[:4])[:200])
        except Exception as e:
            out.append(f"{p}:err {str(e)[:25]}")
    return " | ".join(out)
for base in SITES:
    gen = ""
    try:
        t = S.get(base, tries=1, timeout=25)
        m = re.search(r'<meta name="generator" content="([^"]+)"', t)
        gen = (m.group(1) if m else "") + (" shopify" if "cdn.shopify" in t else "") + (" woo" if "woocommerce" in t else "") + (" opencart" if "route=product" in t else "") + (" magento" if "Magento" in t or "mage/" in t else "") + (" prestashop" if "prestashop" in t.lower() else "") + (" wix" if "wix.com" in t else "") + (" bigcommerce" if "bigcommerce" in t else "") + (" shopline" if "shopline" in t.lower() else "") + (" shoplazza" if "shoplazza" in t.lower() else "")+ f" len={len(t)}"
    except Exception as e:
        gen = "HOME ERR " + str(e)[:60]
    print(f"### {base}\n  home: {gen}\n  shopify: {n_shop(base)}  woo: {n_woo(base)}\n  {n_sitemap(base)}", flush=True)
