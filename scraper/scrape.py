#!/usr/bin/env python3
"""NEW FPV STUFF - daily scraper.

Fetches the newest FPV products from every source, converts prices to NOK
(Norges Bank daily rates) and writes docs/products.json for the site.
Runs in GitHub Actions once a day; can also be run locally:
    pip install requests beautifulsoup4 lxml curl_cffi
    python scraper/scrape.py
"""
import csv, io, json, os, re, sys, time, datetime, traceback
from urllib.parse import urljoin, urlparse, quote, quote_plus, unquote
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as creq  # browser-like TLS, gets past more bot walls
except Exception:  # pragma: no cover
    creq = None
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "products.json")
OSLO = ZoneInfo("Europe/Oslo")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9,nb;q=0.8",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7"}

# key, name, page url, currency, max items, strategy
SOURCES = [
    ("elefun", "Elefun", "https://www.elefun.no/nyheter?type=Fpv", "NOK", 120, "elefun"),
    ("getfpv", "GetFPV", "https://www.getfpv.com/new-arrivals-1.html?product_list_limit=100", "USD", 100, "html"),
    ("getfpv_p2", "GetFPV", "https://www.getfpv.com/new-arrivals-1.html?product_list_limit=100&p=2", "USD", 100, "html"),
    ("pyrodrone", "Pyrodrone", "https://pyrodrone.com/collections/new-products", "USD", 40, "shopify"),
    ("racedayquads", "RaceDayQuads", "https://www.racedayquads.com/collections/new-products", "USD", 40, "shopify"),
    ("newbeedrone", "NewBeeDrone", "https://newbeedrone.com/collections/all-new-arrivals", "USD", 40, "shopify"),
    ("rotorriot", "Rotor Riot", "https://rotorriot.com/products", "USD", 40, "shopify"),
    ("rotorvillage", "RotorVillage", "https://rotorvillage.ca/categories?sort=newest", "CAD", 40, "bigcommerce"),
    ("fpv24", "FPV24", "https://www.fpv24.com/en/", "EUR", 30, "html"),
    ("hobbyrc", "HobbyRC", "https://www.hobbyrc.co.uk/newproducts", "GBP", 40, "html"),
    ("hobbyrc_fpv", "HobbyRC", "https://www.hobbyrc.co.uk/fpv", "GBP", 20, "html"),
    ("unmanned", "Unmanned Tech", "https://www.unmannedtechshop.co.uk/collections/new-arrivals", "GBP", 40, "shopify"),
    ("banggood", "Banggood", "https://www.banggood.com/Wholesale-FPV-System-c-2734.html", "USD", 30, "html"),
    ("aliexpress", "AliExpress", "https://www.aliexpress.com/w/wholesale-fpv.html?sortType=create_desc", "USD", 20, "html"),
    ("betafpv", "BETAFPV", "https://betafpv.com/", "USD", 3000, "shopify"),
    ("iflight", "iFlight", "https://shop.iflight.com/", "USD", 3000, "sitemap"),
    ("phaser", "Phaser FPV", "https://phaserfpv.com.au/collections/new-fpv-products", "AUD", 40, "shopify"),
    # manufacturers and more shops: platform auto-detected, newest products first
    ("tbs", "Team BlackSheep", "https://www.team-blacksheep.com/", "USD", 3000, "sitemap"),
    ("rushfpv", "RUSHFPV", "https://rushfpv.net/", "USD", 3000, "auto"),
    ("foxeer", "Foxeer", "https://www.foxeer.com/new-arrival-t-57", "USD", 400, "foxeer"),
    ("hglrc", "HGLRC", "https://www.hglrc.com/", "USD", 3000, "auto"),
    ("speedybee", "SpeedyBee", "https://www.speedybee.com/", "USD", 3000, "sitemap"),
    ("darwinfpv", "DarwinFPV", "https://www.darwinfpv.com/", "USD", 3000, "auto"),
    ("dji", "DJI", "https://store.dji.com/no", "EUR", 30, "dji"),
    ("caddx", "CaddxFPV", "https://caddxfpv.com/", "USD", 3000, "auto"),
    ("hdzero", "HDZero", "https://www.hd-zero.com/shop", "USD", 3000, "sitemap"),
    ("hdzero_us", "HDZero", "https://www.hdzero.us/", "USD", 3000, "auto"),
    ("runcam", "RunCam", "https://www.runcam.com/", "USD", 3000, "auto"),
    ("emax", "EMAX USA", "https://shop.emax-usa.com/", "USD", 3000, "shopify"),
    ("fatshark", "Fat Shark", "https://www.fatshark.com/shop", "USD", 3000, "sitemap"),
    ("immersionrc", "ImmersionRC", "https://www.immersionrc.com/", "USD", 3000, "auto"),  # site under maintenance Dec 2026
    ("matek", "Matek", "https://www.mateksys.com/", "USD", 3000, "wpapi"),
    ("siyi", "SIYI", "https://shop.siyi.biz/", "USD", 3000, "sitemap"),
    ("flywoo", "Flywoo", "https://flywoo.net/", "USD", 3000, "sitemap"),
    ("flymod", "Flymod", "https://flymod.net/", "UAH", 20, "auto"),
    ("fpvua", "FPVUA", "https://fpvua.com/", "UAH", 20, "auto"),
    ("fpvkit", "FPVkit", "https://fpvkit.com.ua/", "UAH", 20, "auto"),
    ("rcstore", "RC-Store", "https://rc-store.com.ua/", "UAH", 20, "auto"),
    ("hobbyt", "Hobbyt", "https://hobbyt.com.ua/", "UAH", 20, "auto"),
    ("flasharmy", "FlashArmy", "https://flasharmy.com.ua/", "UAH", 20, "auto"),
    ("inkas", "INKAS", "https://shop.inkas.ua/", "UAH", 20, "auto"),
    ("peakfpv", "PeakFPV", "https://peakfpv.com/shop/", "USD", 3000, "woo"),
    ("truerc", "TrueRC", "https://truerc.com/shop-c2", "USD", 3000, "prestashop"),
    ("s603700", "603700", "https://www.603700fpv.com.ua/catalog", "UAH", 3000, "wix603700"),
    # Ukrainian makers and shops (added 6 Dec 2026): platform auto-detected, one quick try each
    ("drono", "Drono", "https://drono.store/new-products", "UAH", 200, "static"),  # didn't answer GitHub; newest list kept by hand
    ("aspiryn", "Аспірин", "https://aspiryn.com.ua", "UAH", 3000, "ua_auto"),
    ("babai", "БАБАЙ", "https://babai.com.ua", "UAH", 3000, "ua_auto"),
    ("itlspectrum", "ІТЛ Спектрум", "https://itl-spectrum.com/", "UAH", 3000, "html"),
    ("ovatech", "ТОВ ОВА ТЕХ", "https://ova-tech.com/", "UAH", 3000, "html"),
    ("dronebud", "ЧДБ", "https://dronebud.pro/shop/cat/virobi-cherkasidronbud", "UAH", 3000, "weblium"),
    ("aeronetix", "Aeronetix", "https://aeronetix.net/ua/product_list?sort=-date_created", "UAH", 3000, "html"),
    ("air3f", "AIR3F", "https://air3f.com.ua", "UAH", 3000, "ua_auto"),
    ("ariadna", "Ariadna", "https://bavovna.team", "UAH", 3000, "ua_auto"),
    ("bloomtech", "Bloomtech", "https://bloomtech.com.ua", "UAH", 3000, "ua_auto"),
    ("dronefpvracer", "Drone FPV Racer", "https://www.drone-fpv-racer.com/en/501-new-products", "EUR", 200, "static"),  # blocks GitHub; newest list kept by hand
    ("eachine", "Eachine", "https://www.eachine.com/", "USD", 3000, "sitemap"),
    ("geprc", "GEPRC", "https://geprc.com/", "USD", 3000, "static"),
    ("akktek", "AKK", "https://www.akktek.com/products.html", "USD", 200, "static"),
    ("bluebird", "BlueBird Tech", "https://www.blue-bird.tech/en/category/products/", "USD", 200, "static"),
    ("bravetech", "Brave technics", "https://bravetechnics.market/ua", "UAH", 3000, "ua_auto"),
    ("carrier", "Carrier Electronics", "https://carrier.in.ua/shop", "UAH", 3000, "weblium"),
    ("contradrone", "Contra-drone", "https://contra-drone.com.ua", "UAH", 3000, "ua_auto"),
    ("dec1", "DEC1", "https://spot.dec1rnd.com/", "UAH", 3000, "html"),
    ("difly", "DiFly", "https://difly.net/ua", "UAH", 3000, "ua_auto"),
    ("droneframes", "DRONE FRAMES", "https://drone-frames.com.ua", "UAH", 3000, "ua_auto"),
    ("fiberform", "FiberForm", "https://www.fiberform.com.ua/products-and-services/", "UAH", 3000, "html"),
    ("flytex", "Flytex", "https://flytex.pro", "UAH", 3000, "ua_auto"),
    ("ftsystems", "FT", "https://ft.systems", "UAH", 3000, "ua_auto"),
    ("inlab", "Intelligent Lab", "https://inlab.kyiv.ua", "UAH", 3000, "ua_auto"),
    ("ismcomp", "ISM Components", "https://ismcomponents.com", "UAH", 3000, "ua_auto"),
    ("karadag", "KARA DAG", "https://karadagtech.com", "UAH", 3000, "ua_auto"),
    ("kiwi", "Kiwi", "https://kiwidrone.com.ua", "USD", 3000, "static"),
    ("kseonics", "Kseonics Technology", "https://kseonics-smart.com.ua/ua/product_list?sort=-date_created", "UAH", 3000, "html"),
    ("metalwings", "Metal Wings", "https://metal-wings.com/ua/product_list?sort=-date_created", "UAH", 3000, "html"),
    ("motorg", "motor-g", "https://motor-g.com", "UAH", 3000, "ua_auto"),
    ("odv", "ODV", "https://odv.com.ua", "UAH", 3000, "ua_auto"),
    ("propua", "PROP UA", "https://prom.ua/ua/c3954652-prop.html", "UAH", 3000, "ua_auto"),
    ("radion", "Radion", "https://radion.com.ua", "UAH", 3000, "ua_auto"),
    ("scream", "Scream Industries", "https://scream-industries.com", "UAH", 3000, "ua_auto"),
    ("seekuav", "Seek UAV", "https://seekuav.com", "UAH", 3000, "ua_auto"),
    ("sezam", "Sezam video", "https://sezam.video", "UAH", 3000, "ua_auto"),
    ("stingbee", "Stingbee", "https://stingbee.com.ua/stingbee-products?sort=p.date_added&order=DESC&limit=100", "UAH", 3000, "html"),
    ("udc", "UDC", "https://udc.net.ua", "UAH", 3000, "ua_auto"),
    ("victory", "Victory solutions", "https://victory-solutions.com.ua/products", "UAH", 3000, "html"),
    ("vidik", "VIDIK", "https://micro-wave.com.ua/products/vidik", "UAH", 3000, "ua_auto"),
    ("vyriy", "VYRIY", "https://vyriy.com/", "UAH", 3000, "static"),
    ("xrush4", "XRush4", "https://xrush4.tech", "UAH", 3000, "ua_auto"),
    # Russian shops and makers (added 12 Dec 2026), shown under the "Orcs" region on the site
    ("beastfpv", "BEASTFPV", "https://beastfpv.ru/category/new/", "RUB", 30, "css"),
    ("fnsmart", "FNSmart", "https://fnsmart.ru/", "RUB", 30, "css"),
    ("coptertime", "CopterTime", "https://coptertime.ru/novelty/", "RUB", 30, "ua_auto"),
    ("mydrone", "MyDrone", "https://mydrone.ru/", "RUB", 30, "css"),
    ("partsfpv", "PartsFPV", "https://partsfpv.ru/novoe-na-sayte/", "RUB", 30, "ua_auto"),
    ("dronedron", "DroneDron", "https://dronedron.ru/shop/", "RUB", 30, "ua_auto"),
    ("quadrostore", "Quadro-Store", "https://quadro-store.ru/fpv-shop/", "RUB", 30, "ua_auto"),
    ("dronesrussia", "Drones-Russia", "https://drones-russia.ru/catalog/quadcopters/tip_priminenie-fpv/", "RUB", 20, "css"),
    ("dronesrussia_g", "Drones-Russia", "https://drones-russia.ru/catalog/fpv-glasses/", "RUB", 15, "css"),
    ("dronesrussia_j", "Drones-Russia", "https://drones-russia.ru/catalog/podavitel-dronov/", "RUB", 20, "css"),
    ("dronesrussia_v", "Drones-Russia", "https://drones-russia.ru/catalog/reb-na-avto/", "RUB", 15, "css"),
    ("djirus", "DJI-Rus", "https://dji-rus.ru/seriya-fpv-dji/", "RUB", 200, "static"),  # resets GitHub's connections; kept by hand
    ("airshop", "Airshop", "https://www.airshop.ru/collection/novinki", "RUB", 40, "ua_auto"),
    ("djistor", "DJIstor", "https://djistor.ru/all/kvadrokoptery-fpv/?sort_by=timestamp&sort_order=desc", "RUB", 30, "css"),
]
# sources that feed another source's listing (shown as one store)
ALIAS = {"getfpv_p2": "getfpv", "hobbyrc_fpv": "hobbyrc", "hdzero_us": "hdzero",
         "dronesrussia_g": "dronesrussia", "dronesrussia_j": "dronesrussia", "dronesrussia_v": "dronesrussia"}

# Ukrainian sources: the site has a button to show or hide them
UA_KEYS = {"drono", "flymod", "fpvua", "fpvkit", "rcstore", "hobbyt", "flasharmy", "inkas", "s603700", "aspiryn", "babai", "itlspectrum", "ovatech", "dronebud", "aeronetix", "air3f", "ariadna", "bloomtech", "bluebird", "bravetech", "carrier", "contradrone", "dec1", "difly", "droneframes", "fiberform", "flytex", "ftsystems", "inlab", "ismcomp", "karadag", "kiwi", "kseonics", "metalwings", "motorg", "odv", "propua", "radion", "scream", "seekuav", "sezam", "stingbee", "udc", "victory", "vidik", "vyriy", "xrush4"}
# Russian sources: the "Orcs" region on the site
RU_KEYS = {"djirus", "airshop", "beastfpv", "fnsmart", "coptertime", "mydrone", "partsfpv", "dronedron", "quadrostore",
           "dronesrussia", "dronesrussia_g", "dronesrussia_j", "dronesrussia_v", "djistor"}

FALLBACK_RATES = {"NOK": 1.0, "USD": 10.0, "EUR": 11.0, "GBP": 13.0, "CAD": 7.0, "AUD": 6.5, "UAH": 0.24, "CNY": 1.4, "RUB": 0.13}


# ---------------------------------------------------------------- http
def get(url, want_json=False, tries=3, timeout=40):
    last = None
    for attempt in range(tries):
        try:
            if creq is not None:
                prof = ["chrome", "safari", "firefox"][attempt % 3]
                r = creq.get(url, headers=HEADERS, impersonate=prof, timeout=timeout)
            else:
                r = requests.get(url, headers=HEADERS, timeout=timeout)
            if r.status_code == 200:
                return r.json() if want_json else r.text
            last = f"HTTP {r.status_code}"
        except Exception as e:  # network, json
            last = f"{type(e).__name__}: {e}"[:200]
        if attempt + 1 < tries:
            time.sleep(2 + attempt * 3)
    raise RuntimeError(last or "failed")


# ---------------------------------------------------------------- money
def rates_nok():
    """NOK per 1 unit of currency, from Norges Bank (fallback: open.er-api.com)."""
    rates = dict(FALLBACK_RATES)
    src = "fallback"
    try:
        txt = get("https://data.norges-bank.no/api/data/EXR/B.USD+EUR+GBP+CAD+AUD.NOK.SP"
                  "?format=csv&lastNObservations=1&locale=en")
        delim = ";" if txt.count(";") > txt.count(",") else ","
        rows = list(csv.DictReader(io.StringIO(txt), delimiter=delim))
        got = {}
        for row in rows:
            cur = row.get("BASE_CUR")
            val = (row.get("OBS_VALUE") or "").replace(",", ".")
            mult = int(row.get("UNIT_MULT") or 0)
            if cur and val:
                got[cur] = float(val) / (10 ** mult)
        if len(got) >= 3:
            rates.update(got); src = "Norges Bank"
    except Exception as e:
        print("Norges Bank rates failed:", e)
    try:  # UAH etc. (and backup for the rest)
        j = get("https://open.er-api.com/v6/latest/NOK", want_json=True)
        for c in FALLBACK_RATES:
            if c != "NOK" and j["rates"].get(c) and (src == "fallback" or c not in ("USD", "EUR", "GBP", "CAD", "AUD")):
                rates[c] = 1 / j["rates"][c]
        if src == "fallback":
            src = "open.er-api.com"
    except Exception as e2:
        print("backup rates failed:", e2)
    return rates, src


NUM = re.compile(r"\d[\d.,\s\u00a0\u202f']*")
SEP = "\u2063"  # put between the texts of two page elements, so a model number is never read as part of the price next to it
# "1 549", "19.459", "1,039.99", "415" - a space or dot only counts inside a number in front of exactly three digits
_N = r"(?:\d{1,3}(?:[\s.,'\u00a0\u202f]\d{3})+(?!\d)|\d+)(?:[.,]\d{1,2}(?!\d))?"
PRICE_RE = re.compile(
    r"((?:\bkr|\bNOK|US\s?\$|C\$|CA\$|A\$|AU\$|\$|£|€|\bEUR|\bGBP|\bUSD|\bCAD|\bAUD)[\s\u2063]*" + _N + r"(?:,-)?"
    r"|(?<![\d.,])" + _N + r"[\s\u2063]*(?:kr\b|NOK|€|EUR|£|,-|грн|₴|UAH|₽|руб|RUB))", re.I)


def parse_amount(s, cur):
    """'kr 19.459,-' -> 19459.0, '$1,039.99' -> 1039.99, '499,90 €' -> 499.9"""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    m = NUM.search(str(s).replace(",-", "").replace(SEP, " "))
    if not m:
        return None
    t = re.sub(r"[\s  ']", "", m.group(0)).strip(".,")
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(",", ".")
    elif "," in t:
        parts = t.split(",")
        t = t.replace(",", ".") if len(parts) == 2 and len(parts[1]) in (1, 2) else t.replace(",", "")
    elif "." in t:
        parts = t.split(".")
        if len(parts) > 2 or (len(parts[1]) == 3 and cur in ("NOK", "EUR", "RUB")):
            t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if 0 < v < 500000 else None


# ---------------------------------------------------------------- helpers
def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def img_of(tag, base):
    if tag is None:
        return ""
    for attr in ("data-src", "data-original", "data-lazy-src", "data-srcset", "srcset", "data-image", "src"):
        v = tag.get(attr)
        if not v or v.startswith("data:"):
            continue
        v = v.split(",")[0].strip().split(" ")[0]
        if v and not v.endswith(".svg"):
            return urljoin(base, v)
    return ""


def item(name, url, price, cur, image, date=None):
    return {"n": clean(name)[:200], "u": url, "pr": price, "c": cur, "img": image or "", "d": date}


# ---------------------------------------------------------------- strategies
NOT_AIR = re.compile(r"\b(rc ?cars?|cars?|trucks?|crawlers?|buggy|buggies|boats?|ships?|submarines?|underwater|rovers?)\b", re.I)


def shopify_all(base, pages=20):
    """Every product in a Shopify store, newest first (products.json, 250 per page)."""
    prods = []
    for pg in range(1, pages + 1):
        j = get(f"{base}/products.json?limit=250&page={pg}", want_json=True, tries=2)
        got = j.get("products", []) if isinstance(j, dict) else []
        prods += got
        if len(got) < 250:
            break
    return sorted(prods, key=lambda p: p.get("created_at") or p.get("published_at") or "", reverse=True)


def shopify(src):
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    prods = []
    if lim > 250:  # a maker: the whole catalogue
        prods = shopify_all(base)
    else:
        try:
            j = get(url.rstrip("/") + f"/products.json?limit={min(lim, 250)}", want_json=True)
            prods = j.get("products", [])
        except Exception:
            prods = []
        if not prods:  # collection missing: newest products of the whole store
            j = get(base + "/products.json?limit=250", want_json=True)
            prods = sorted(j.get("products", []), key=lambda p: p.get("created_at") or "", reverse=True)
    out = []
    for p in prods:
        if NOT_AIR.search(p.get("product_type") or ""):  # RC cars, boats and the like
            continue
        imgs = p.get("images") or []
        img = imgs[0]["src"] if imgs else ""
        if img:
            img += ("&" if "?" in img else "?") + "width=500"
        v = (p.get("variants") or [{}])[0]
        it = item(p["title"], f"{base}/products/{p['handle']}", parse_amount(v.get("price"), cur),
                  cur, img, p.get("created_at") or p.get("published_at") or None)
        stock = [x.get("available") for x in p.get("variants") or []]
        if stock and all(a is False for a in stock):  # every version sold out ("available" missing = not known)
            it["oos"] = 1
        it["desc"] = BeautifulSoup(p.get("body_html") or "", "lxml").get_text(" ")[:1500] + " " + " ".join(p.get("tags") or [])
        out.append(it)
        if len(out) >= lim:
            break
    if not out:
        raise RuntimeError("no products in products.json")
    return out


def woo(src):
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    api = base + "/wp-json/wc/store/v1/products"
    params = f"?orderby=date&order=desc&per_page={min(lim, 100)}"
    try:
        m = re.search(r"/product-category/([^/]+)", url)
        if m:
            cats = get(base + "/wp-json/wc/store/v1/products/categories?per_page=100", want_json=True)
            cid = next((c["id"] for c in cats if c.get("slug") == m.group(1)), None)
            if cid:
                params += f"&category={cid}"
        j = get(api + params, want_json=True)
        pg = 1
        while lim > 100 and len(j) == 100 * pg and pg < 30:  # a maker: the whole catalogue
            pg += 1
            j += get(api + params + f"&page={pg}", want_json=True)
    except Exception:
        return html(src)
    out = []
    for p in j[:lim]:
        pr = p.get("prices") or {}
        mu = pr.get("currency_minor_unit")
        mu = 2 if mu in (None, "") else int(mu)  # UAH shops often use 0 decimals
        val = pr.get("price")
        price = float(val) / (10 ** mu) if val not in (None, "") else None
        c = pr.get("currency_code") or cur
        imgs = p.get("images") or []
        img = imgs[0].get("thumbnail") or imgs[0].get("src") if imgs else ""
        it = item(BeautifulSoup(p.get("name", ""), "lxml").get_text(), p.get("permalink"), price, c, img)
        if p.get("is_in_stock") is False:
            it["oos"] = 1
        it["desc"] = BeautifulSoup((p.get("short_description") or "") + " " + (p.get("description") or ""), "lxml").get_text(" ")[:1500]
        out.append(it)
    if not out:
        return html(src)
    return out


def jsonld_products(soup, base, cur):
    out = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop(0)
            if isinstance(d, list):
                stack.extend(d); continue
            if not isinstance(d, dict):
                continue
            if "@graph" in d:
                stack.extend(d["@graph"])
            if d.get("@type") == "ItemList":
                for el in d.get("itemListElement", []):
                    stack.append(el.get("item", el) if isinstance(el, dict) else el)
            if d.get("@type") == "Product" and d.get("name") and d.get("url"):
                offers = d.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = offers.get("price") or offers.get("lowPrice")
                im = d.get("image")
                if isinstance(im, list):
                    im = im[0] if im else ""
                if isinstance(im, dict):
                    im = im.get("url", "")
                out.append(item(d["name"], urljoin(base, d["url"]), parse_amount(price, cur),
                                offers.get("priceCurrency") or cur, urljoin(base, im or "")))
    return out


BAD_HREF = re.compile(r"(cdn-cgi|cart|login|account|wishlist|compare|javascript:|mailto:|#|/blogs?/|/pages?/|/search|facebook|instagram|youtube)", re.I)


def html_cards(soup, base, cur, lim):
    """Heuristic: every price on the page sits in a product card with an image and a link."""
    host = urlparse(base).netloc.replace("www.", "")
    seen, out = set(), []
    for node in soup.find_all(string=PRICE_RE):
        if node.parent and node.parent.name in ("script", "style", "option", "title"):
            continue
        card = node.parent
        for _ in range(8):
            if card is None:
                break
            if card.find("img") and card.find("a", href=True):
                break
            card = card.parent
        if card is None or not card.find("img"):
            continue
        links = [a for a in card.find_all("a", href=True)
                 if not BAD_HREF.search(a["href"]) and host in urlparse(urljoin(base, a["href"])).netloc]
        if not links:
            continue
        hrefs = {urljoin(base, a["href"]).split("?")[0] for a in links}
        if len(hrefs) > 6:  # climbed too far: a whole grid, not a card
            continue
        best = next((a for a in links if a.find(["h2", "h3", "h4"]) or a.find_parent(["h2", "h3", "h4"])), None) \
            or next((a for a in links if a.find("img")), None) or links[0]
        href = urljoin(base, best["href"])
        key = href.split("?")[0]
        if key in seen:
            continue
        name = ""
        for h in card.select("h2, h3, h4, [class*=product-title], [class*=product-name], [class*=product_name], .name, .title"):
            t = clean(h.get_text(" "))
            if 4 <= len(t) <= 200 and not PRICE_RE.fullmatch(t):
                name = t; break
        for a in ([] if name else links):
            t = clean(a.get("title") or a.get_text(" "))
            if len(t) > len(name) and not PRICE_RE.fullmatch(t):
                name = t
        im = card.find("img")
        if len(name) < 4:
            name = clean((im.get("alt") if im else "") or "")
        name = re.sub(r"^(show details for|view details for|details for)\s+", "", PRICE_RE.sub("", name), flags=re.I).strip(" -|")
        if len(name) < 4 or re.fullmatch(r"(add to cart|buy now|view|details|sold out|new|sale)", name, re.I):
            continue
        prices = [p for p in (parse_amount(m.group(0), cur) for m in PRICE_RE.finditer(card.get_text(SEP))) if p]
        seen.add(key)
        out.append(item(name, href, min(prices) if prices else None, cur, img_of(im, base)))
        if len(out) >= lim:
            break
    return out


FPV_BRANDS = re.compile(r"\b(betafpv|iflight|geprc|happymodel|radiomaster|emax|foxeer|caddx|runcam|speedybee|flywoo|t-?motor|tbs|walksnail|hdzero|jumper|skyzone|fat ?shark|gemfan|hqprop|axisflying|diatone|rcinpower|sequre|holybro|matek|darwinfpv|hglrc|flycolor|brotherhobby|xing|tattu|cnhl|gnb|dji o[34]|avata|orqa|rushfpv|truerc|lumenier|eachine|xf c-|rate o4|ratel|zeus)\b", re.I)
LINK_PATTERNS = {"banggood": r"-p-\d+\.html", "aliexpress": r"/item/\d+\.html",
                 # Ukrainian makers without a regular shop: their product page links
                 "ovatech": r"/(?:fpv_|grab|remote_)[a-z0-9_]+/?$", "bluebird": r"blue-bird\.tech/produkcziya/[^/]+/?$",
                 "itlspectrum": r"/project/[^/?#]+$", "victory": r"/products/\d+$", "dec1": r"/(?:vtx|vrx)d1[^/]*/?$", "vyriy": r"vyriy\.com/(?:drone|products)/[^/]+/?$|^/(?:drone|products)/[^/]+/?$",
                 "fiberform": r"fiberform\.com\.ua/(?:plate|carbon|square|[^/]*(?:frame|tube|stand|%D1%80%D0%B0%D0%BC|рама|трубк|стійк))[^/]*/?$",
                 "metalwings": r"/p\d+-[^/]+\.html", "aeronetix": r"/p\d+-[^/]+\.html", "kseonics": r"/p\d+-[^/]+\.html"}


def link_cards(soup, base, cur, lim, pattern):
    """Fallback when prices are filled in by JavaScript: product links with a picture."""
    seen, out = set(), []
    for a in soup.find_all("a", href=re.compile(pattern)):
        href = urljoin(base, a["href"]).split("?")[0]
        if href in seen:
            continue
        box = a
        for _ in range(4):
            if box.find("img"):
                break
            box = box.parent
        im = box.find("img") if box else None
        cands = [clean(x.get("title") or x.get_text(" ")) for x in soup.find_all("a", href=True)
                 if urljoin(base, x["href"]).split("?")[0] == href]
        cands = [c for c in cands if c and not re.search(r"new user|bonus|reviews?$|% off|^(view details|quick view|learn more|shop now|buy now)$", c, re.I)]
        raw = max(cands, key=len) if cands else clean(im.get("alt") if im else "")
        name = re.split(r"\s+(?:regular price|sale price|price)\b", raw, flags=re.I)[0]
        name = re.sub(r"\s*\b(out of stock|sold out|quick view|view details|pre-?order|new)\b\s*$", "", name, flags=re.I).strip(" -|")
        if len(name) < 4:
            continue
        seen.add(href)
        prices = [p for p in (parse_amount(m.group(0), cur) for m in PRICE_RE.finditer((box.get_text(SEP) if box else "") + SEP + raw)) if p]
        out.append(item(name, href, min(prices) if prices else None, cur, img_of(im, base)))
        if len(out) >= lim:
            break
    return out


def html(src, page=None):
    key, name, url, cur, lim, _ = src
    page = page if page is not None else get(url)
    soup = BeautifulSoup(page, "lxml")
    res = jsonld_products(soup, url, cur)
    if len(res) < 4:
        res = html_cards(soup, url, cur, lim)
    if len(res) < 4:
        pat = LINK_PATTERNS.get(key, r"/product-page/[^/?#]+$|-g-\d+$|/products?/[^/?#]+/?$|-p-\d+\.html")
        more = link_cards(soup, url, cur, lim, pat)
        if len(more) > len(res):
            res = more
    if key in ("aliexpress", "banggood"):
        res = [r for r in res if FPV_BRANDS.search(r["n"])]
    if not res:
        raise RuntimeError("no product cards found")
    return res[:lim]


def elefun(src):
    """Elefun lists products as table rows: tr.category_prod_bg."""
    key, name, url, cur, lim, _ = src
    soup = BeautifulSoup(get(url), "lxml")
    out, seen = [], set()
    for row in soup.select("tr.category_prod_bg"):
        links = [a for a in row.find_all("a", href=True) if "/vare-" in a["href"]]
        if not links:
            continue
        href = urljoin("https://www.elefun.no/", re.sub(r"^(\.\./)+", "", links[0]["href"]))
        if href in seen:
            continue
        nm = ""
        for a in links:
            t = clean(a.get_text(" "))
            if len(t) > len(nm) and t.lower() not in ("nyhet!", "overvåk", "se deleliste", "kjøp"):
                nm = t
        pe = row.select_one(".category_price_current") or row.select_one(".category_pricing")
        price = parse_amount(pe.get_text(" "), "NOK") if pe else None
        im = row.find("img")
        img = urljoin("https://www.elefun.no/", re.sub(r"^(\.\./)+", "", im.get("src") or "")) if im and im.get("src") else ""
        if nm:
            seen.add(href)
            it = item(nm, href, price, "NOK", img)
            de = row.select_one(".category_description")
            it["desc"] = clean(de.get_text(" ")) if de else ""
            out.append(it)
        if len(out) >= lim:
            break
    if not out:
        raise RuntimeError("no Elefun product rows found")
    return out


def iflight_home(src):
    key, name, url, cur, lim, _ = src
    soup = BeautifulSoup(get(url), "lxml")
    out, seen = [], set()
    for badge in soup.find_all("a", href=True, string=re.compile(r"^\s*New\s*$")):
        href = urljoin(url, badge["href"]).split("?")[0]
        if href in seen or not re.search(r"-Pro\d+", href, re.I):
            continue
        card = badge
        for _ in range(6):
            if card.parent is None:
                break
            card = card.parent
            if card.find("img") and len(clean(card.get_text(" "))) > 12:
                break
        names = [clean(a.get_text(" ")) for a in card.find_all("a", href=True)
                 if urljoin(url, a["href"]).split("?")[0] == href]
        names = [n for n in names if n.lower() != "new"]
        nm = max(names, key=len) if names else clean((card.find("img") or {}).get("alt", ""))
        if len(nm) < 4:
            continue
        prices = [p for p in (parse_amount(m.group(0), cur) for m in PRICE_RE.finditer(card.get_text(SEP))) if p]
        seen.add(href)
        out.append(item(nm, href, min(prices) if prices else None, cur, img_of(card.find("img"), url)))
        if len(out) >= lim:
            break
    if not out:
        raise RuntimeError("no New badges found")
    return out


def auto(src):
    """Unknown platform: try Shopify JSON, then WooCommerce Store API, then the page itself."""
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    errs = []
    try:
        j = get(base + "/products.json?limit=250", want_json=True, tries=1)
        if j.get("products"):
            return shopify((key, name, base + "/collections/all-products-none", cur, lim, "shopify"))
    except Exception as e:
        errs.append(f"shopify:{e}")
    try:
        j = get(base + f"/wp-json/wc/store/v1/products?orderby=date&order=desc&per_page={min(lim, 100)}", want_json=True, tries=1)
        if isinstance(j, list) and j:
            return woo((key, name, base + "/", cur, lim, "woo"))
    except Exception as e:
        errs.append(f"woo:{e}")
    try:
        return html(src)
    except Exception as e:
        errs.append(f"html:{e}")
    raise RuntimeError("; ".join(errs)[:280])


def _uniq(out, lim):
    seen, res = set(), []
    for it in out:
        if it["u"] and it["u"] not in seen and it["n"]:
            seen.add(it["u"]); res.append(it)
    if not res:
        raise RuntimeError("no product cards found")
    return res[:lim]


def bigcommerce(src):
    """BigCommerce Stencil listing (RotorVillage): article.card"""
    key, name, url, cur, lim, _ = src
    soup = BeautifulSoup(get(url), "lxml")
    out = []
    for c in soup.select("article.card"):
        a = c.select_one(".card-title a") or c.select_one("a[href]")
        if not a:
            continue
        pr = c.select_one("[data-product-price-without-tax]") or c.select_one(".price--withoutTax")
        out.append(item(a.get_text(), urljoin(url, a.get("href")), parse_amount(pr.get_text() if pr else None, cur),
                        cur, img_of(c.select_one("img"), url)))
    return _uniq(out, lim)


def magento(src):
    """Magento 1 category grid (AKK): li.item with .product-name / .price-box"""
    key, name, url, cur, lim, _ = src
    soup = BeautifulSoup(get(url), "lxml")
    out = []
    for li in soup.select(".products-grid li.item, .products-list li.item"):
        a = li.select_one(".product-name a")
        if not a:
            continue
        pr = (li.select_one(".special-price .price") or li.select_one(".regular-price .price")
              or li.select_one(".price-box .price"))
        out.append(item(a.get("title") or a.get_text(), urljoin(url, a.get("href")),
                        parse_amount(pr.get_text() if pr else None, cur), cur, img_of(li.select_one("img"), url)))
    return _uniq(out, lim)


def prestashop(src):
    """PrestaShop category sorted by date added (TrueRC): .js-product-miniature"""
    key, name, url, cur, lim, _ = src
    if lim > 100:  # a maker: every page of the category, 100 per page
        out, pg = [], 1
        while pg < 30:
            try:
                res = prestashop((key, name, url + ("&" if "?" in url else "?") + f"resultsPerPage=100&page={pg}", cur, 100, "prestashop"))
            except Exception:
                if out:
                    break  # past the last page
                raise
            new = [r for r in res if r["u"] not in {o["u"] for o in out}]
            out += new
            if not new:  # some servers ignore resultsPerPage, so go on until a page brings nothing new
                break
            pg += 1
        return out[:lim]
    page = url + ("&" if "?" in url else "?") + "order=product.date_add.desc"
    raw = get(page)
    if raw.lstrip().startswith("{"):  # PrestaShop answers JSON when the Accept header allows it
        try:
            raw = json.loads(raw).get("rendered_products") or raw
        except Exception:
            pass
    soup = BeautifulSoup(raw, "lxml")
    cards = soup.select(".js-product-miniature")
    if not cards:  # lxml can give up on very deep markup; the stdlib parser is more forgiving
        soup = BeautifulSoup(raw, "html.parser")
        cards = soup.select(".js-product-miniature")
    out = []
    for c in cards:
        a = c.select_one(".product-name a") or c.select_one(".product-title a") or c.select_one("a[href]")
        if not a:
            continue
        pr = c.select_one(".price")
        out.append(item(a.get("title") or a.get_text(), a.get("href", "").split("#")[0],
                        parse_amount(pr.get_text() if pr else None, cur), cur, img_of(c.select_one("img"), url)))
    if not out:
        try:
            return html(src)
        except Exception:
            t = clean(soup.title.get_text()) if soup.title else ""
            head = clean(re.sub(r"<[^>]+>", " ", raw[:3000]))[:80]
            raise RuntimeError(f"no product cards (page {len(raw)} bytes, miniature x{raw.count('js-product-miniature')}, "
                               f"title '{t[:40]}', start '{head}')")
    return _uniq(out, lim)


# DJI Store series that are FPV gear: Avata 360/2/1, O4/O3 air units, DJI FPV, Digital FPV System
DJI_CODES = ["101.204.308", "101.204.304", "101.204.301", "101.204.305", "101.204.306", "101.205.301", "101.205.302"]
DJI_SKIP = re.compile(r"micro ?sd|lexar|sandisk|kingston|samsung|care refresh|charging hub|car charger", re.I)


def dji(src):
    """DJI Store (Norway) JSON list API, one call per FPV series, newest first. Prices in EUR."""
    key, name, url, cur, lim, _ = src
    api = "https://store.dji.com/api/ec-cms/pages/list/camera-drones/products"
    out, errs = [], []
    for code in DJI_CODES:
        try:
            j = get(f"{api}?tab=101&country=no&language=en&currency={cur}&sort=newest&category={quote_plus('101=' + code)}",
                    want_json=True, tries=2)
        except Exception as e:
            errs.append(str(e)); continue
        for p in (j.get("data") or {}).get("items") or []:
            if DJI_SKIP.search(p.get("title") or ""):
                continue
            imgs = p.get("coverImages") or {}
            img = imgs.get("medium") or imgs.get("small") or imgs.get("origin") or ""
            if img.startswith("//"):
                img = "https:" + img
            pc = p.get("priceCents")
            out.append(item(p.get("title"), f"https://store.dji.com/no/product/{p.get('slug')}",
                            pc / 100 if pc else None, cur, img))
    if not out and errs:
        raise RuntimeError(errs[0])
    return _uniq(out, lim)


def wix603700(src):
    """603700 (Wix site, Ukrainian maker): product repeater on /catalog and on each category page.
    Only the first items of a page are in the server HTML, so every category page is read too."""
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    first = get(url)
    pages, out = [first], []
    cats = re.findall(r'href="(%s/catalog/[a-z0-9\-]+)"' % re.escape(base), first)
    for c in dict.fromkeys(cats):
        if "discontinued" in c:
            continue
        try:
            pages.append(get(c, tries=2))
        except Exception:
            pass
    for raw in pages:
        soup = BeautifulSoup(raw, "lxml")
        for li in soup.select(".wixui-repeater [role=listitem]"):
            a = li.select_one("h2 a[href]")
            if not a:
                continue
            txt = li.get_text(" ")
            m = re.search(r"(?<![\d.,])(\d{1,3}(?:[\s  ]\d{3})*)\s*грн", txt)
            out.append(item(a.get_text().replace("\u2060", ""), urljoin(base, a["href"]),
                            parse_amount(m.group(1), cur) if m else None, cur, img_of(li.select_one("img"), base)))
    return _uniq(out, lim)


def ua_auto(src):
    """Like auto(), but one short try per step so 50+ small sites don't slow the whole run."""
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    errs = []
    try:
        j = get(base + "/products.json?limit=250", want_json=True, tries=1, timeout=20)
        if isinstance(j, dict) and j.get("products"):
            return shopify((key, name, base + "/collections/all-products-none", cur, lim, "shopify"))
    except Exception as e:
        errs.append(f"shopify:{e}"[:80])
    try:
        j = get(base + f"/wp-json/wc/store/v1/products?orderby=date&order=desc&per_page={min(lim, 100)}", want_json=True, tries=1, timeout=20)
        if isinstance(j, list) and j:
            return woo((key, name, base + "/", cur, lim, "woo"))
    except Exception as e:
        errs.append(f"woo:{e}"[:80])
    res = []
    try:
        res = html(src, get(url, tries=1, timeout=25))
    except Exception as e:
        errs.append(f"html:{e}"[:120])
    if lim > 100 and len(res) < 15:  # a maker with a small front page: its sitemap usually lists every product
        host = re.escape(urlparse(base).netloc)
        try:
            more = sitemap(src, ([base + "/sitemap.xml"], rf"//{host}/(?:[a-z]{{2}}/)?(?:[^/?#]+/)?[^/?#]+/?$", 20, True))
            if len(more) > len(res):
                return more
        except Exception as e:
            errs.append(f"sitemap:{e}"[:80])
    if res:
        return res
    raise RuntimeError("; ".join(errs)[:280])


def weblium(src):
    """Weblium sites (ЧДБ, Carrier): the shop page carries every product as JSON in the HTML."""
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    t = get(url)
    found, dec = {}, json.JSONDecoder()
    for mv in re.finditer(r'"variant"\s*:\s*\{', t):
        depth, i = 0, mv.start()
        while i >= 0:  # walk back to the "{" that opens this product object
            ch = t[i]
            if ch == "}":
                depth += 1
            elif ch == "{":
                if depth == 0:
                    break
                depth -= 1
            i -= 1
        try:
            o, _end = dec.raw_decode(t, i)
        except Exception:
            continue
        if not (isinstance(o, dict) and o.get("slug") and o.get("name") and isinstance(o.get("variant"), dict)):
            continue
        pv = o.get("preview") or {}
        img = pv.get("image_url") or pv.get("url") or ""
        if img.startswith("//"):
            img = "https:" + img
        amt = o["variant"].get("amount")
        it = item(o["name"], f"{base}/shop/{o['slug']}", amt / 100 if amt else None, cur, img, o.get("created_at"))
        found.setdefault(o["slug"], it)
    out = sorted(found.values(), key=lambda r: r["d"] or "", reverse=True)
    return _uniq(out, lim)


# shops whose cards put the ₽ sign in its own element: card, name, price, picture
CSS_CARDS = {
    "beastfpv": (".new-items__item", ".new-items__name", ".new-items__price", "a img"),
    "fnsmart": (".product-tile", "a:not(.product-tile__image)", ".product-tile__price", "img"),
    "mydrone": (".ut2-gl__item", "a.product-title", ".ty-price-num", "img.ty-pict"),
    "djistor": (".ut2-gl__item", "a.product-title", ".ty-price-num", "img.ty-pict"),
    "dronesrussia": (".catalog-block__item", "a.switcher-title", ".price__new-val", "img"),
}


def css(src):
    """Product cards read with fixed CSS selectors (CSS_CARDS)."""
    key, name, url, cur, lim, _ = src
    card_s, name_s, price_s, img_s = CSS_CARDS[ALIAS.get(key, key)]
    soup = BeautifulSoup(get(url), "lxml")
    out = []
    for c in soup.select(card_s):
        a = c.select_one(name_s)
        link = a if a is not None and a.get("href") else c.find("a", href=re.compile(r"/[^/?#]{4,}/?$"))
        if link is None:
            continue
        im = c.select_one(img_s)
        nm = clean(a.get_text(" ")) if a is not None else ""
        if len(nm) < 4:
            nm = clean((im.get("alt") or im.get("title") or "") if im else "")
        pe = c.select_one(price_s)
        out.append(item(nm, urljoin(url, link["href"]).split("?")[0], parse_amount(pe.get_text(" ") if pe else None, cur),
                        cur, img_of(im, url)))
    return _uniq(out, lim)


def static_list(src):
    """Sites that block GitHub's servers (BlueBird: HTTP 403, AKK: Cloudflare check): their catalogue is kept by hand in scraper/<key>.json."""
    j = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), src[0] + ".json"), encoding="utf-8"))
    return [item(n, path if path.startswith("http") else j["base"] + path, pr, src[3], (im if im.startswith("http") else j["img"] + quote(im)) if im else "", d + "T00:00:00Z" if d else None) for n, path, pr, d, im in j["items"]]


# sitemap strategy: product links from the maker's sitemap, details from each product page.
# key -> (sitemap urls, product-url regex, pages to read per run)
SITEMAPS = {
    "tbs": (["https://www.team-blacksheep.com/sitemap.xml"], r"/product/(?:tbs|ethix)[-_][^/]+$", 200),  # their own products, not the other brands they sell
    "iflight": (["https://shop.iflight.com/sitemap.xml"], r"(?i)-pro\d+/?$|route=product/product&product_id=\d+", 200),
    "speedybee": (["https://www.speedybee.com/xmlsitemap.php?type=products&page=1"], r"speedybee\.com/[^/?#]+/$", 150),
    "hdzero": (["https://www.hd-zero.com/store-products-sitemap.xml"], r"/product-page/", 150),
    "fatshark": (["https://www.fatshark.com/store-products-sitemap.xml"], r"/product-page/", 150),
    "siyi": (["LIST:https://shop.siyi.biz/products/?page={page}"], r"/products/[a-z0-9-]+$", 150),  # the sitemap is out of date
    "flywoo": (["https://flywoo.net/sitemap_products_1.xml"], r"/products/[^/]+$", 200),
    "eachine": (["LIST:https://www.eachine.com/" + c + ".html?{page}" for c in ("FPV-Racing-Drone-c-2", "FPV-Goggles-c-11", "FPV-Monitor-c-12", "FPV-Camera-c-14", "FPV-System-c-10")],
                r"-p-\d+\.html$", 100),  # its FPV categories only (Eachine also sells toys and RC cars)
}
_PREV_CACHE = None


def _prev_items():
    global _PREV_CACHE
    if _PREV_CACHE is None:
        try:
            _PREV_CACHE = {it["u"]: it for it in json.load(open(OUT, encoding="utf-8")).get("items", [])}
        except Exception:
            _PREV_CACHE = {}
    return _PREV_CACHE


def _sitemap_urls(sm, pat, depth=0):
    """All page urls in a sitemap (follows sitemap indexes, reads .gz).
    "LIST:<url with {page}>" instead reads a paged product list and takes the links that match pat."""
    if sm.startswith("LIST:"):
        out = []
        for pg in range(1, 40):
            u = sm[5:].format(page=pg)
            try:
                soup = BeautifulSoup(get(u, tries=2), "lxml")
            except Exception:
                break
            found = [urljoin(u, a["href"]).split("?")[0] for a in soup.find_all("a", href=True)]
            new = [x for x in dict.fromkeys(found) if re.search(pat, x) and x not in out]
            if not new:
                break
            out += new
        return out
    try:
        if sm.endswith(".gz"):
            import gzip
            r = creq.get(sm, headers=HEADERS, impersonate="chrome", timeout=40) if creq else requests.get(sm, headers=HEADERS, timeout=40)
            t = gzip.decompress(r.content).decode("utf-8", "replace")
        else:
            t = get(sm, tries=2)
    except Exception:
        return []
    locs = [x.replace("&amp;", "&").strip() for x in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", t)]
    if "<sitemapindex" in t and depth < 2:
        out = []
        for l in locs:
            if re.search(r"product|goods|item|store|catalog|sitemap", l, re.I) and not re.search(r"blog|post|page_|pages-|collection|categor|article|tag", l, re.I):
                out += _sitemap_urls(l, pat, depth + 1)
        return out
    return [l for l in locs if re.search(pat, l)]


def page_product(u, cur):
    """Name, picture and price from one product page: JSON-LD Product, else og/meta tags."""
    t = get(u, tries=2, timeout=30)
    soup = BeautifulSoup(t, "lxml")
    name = img = ""; price = None; c = cur; oos = False
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop(0)
            if isinstance(d, list):
                stack.extend(d); continue
            if not isinstance(d, dict):
                continue
            stack.extend(d.get("@graph", []))
            ty = d.get("@type")
            if ty == "Product" or (isinstance(ty, list) and "Product" in ty) or ty == "ProductGroup":
                name = name or d.get("name") or ""
                im = d.get("image")
                if isinstance(im, list):
                    im = im[0] if im else ""
                if isinstance(im, dict):
                    im = im.get("url") or im.get("contentUrl") or ""
                img = img or (im or "")
                offers = d.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                if price is None and isinstance(offers, dict):
                    price = parse_amount(offers.get("price") or offers.get("lowPrice"), cur)
                    c = offers.get("priceCurrency") or c
                    oos = bool(re.search(r"OutOfStock|SoldOut|Discontinued", str(offers.get("availability") or "")))
    meta = lambda *ks: next((m.get("content") for k in ks for m in [soup.find("meta", attrs={"property": k}) or soup.find("meta", attrs={"name": k})] if m and m.get("content")), "")
    name = name or meta("og:title") or (soup.title.get_text() if soup.title else "")
    name = re.sub(r"\s*[|–-]\s*[^|–-]{2,40}$", "", clean(name)) if not soup.find("script", type="application/ld+json") else clean(name)
    img = img or meta("og:image", "twitter:image")
    if price is None:
        price = parse_amount(meta("product:price:amount", "og:price:amount"), cur)
        c = meta("product:price:currency", "og:price:currency") or c
    if not name:
        raise RuntimeError("no name")
    it = item(name, u, price, (c or cur).upper(), urljoin(u, img) if img else "")
    if oos:
        it["oos"] = 1
    # a product page: JSON-LD or microdata Product, og:type product, or a price tag
    it["_ld"] = bool(re.search(r'"@type"\s*:\s*"Product|itemtype="https?://schema\.org/Product|og:type"\s+content="product|product:price:amount|itemprop="price"', t, re.I))
    return it


REFRESH = 10  # known product pages read again per source and run


def sitemap(src, conf=None):
    key, name, url, cur, lim, _ = src
    sms, pat, per_run, need_ld = ((conf or SITEMAPS[key]) + (False,))[:4]
    urls = []
    for sm in sms:
        urls += _sitemap_urls(sm, pat)
    urls = list(dict.fromkeys(u.split("#")[0] for u in urls))[:lim]
    if not urls:
        raise RuntimeError("no product urls in sitemap")
    prev = _prev_items()
    out, todo, known = [], [], {}
    for u in urls:
        o = prev.get(u)
        if o and o.get("s") == ALIAS.get(key, key) and o.get("img"):
            known[u] = item(o.get("n0") or o["n"], u, o.get("pr"), o.get("c") or cur, o.get("img"), o.get("d") if o.get("dq") == "store" else None)
            if o.get("oos"):
                known[u]["oos"] = 1
            out.append(known[u])
        else:
            todo.append(u)
    if len(todo) > per_run:  # the rest in later runs; start somewhere new each run so pages that aren't products don't block the others
        k = (int(time.time() // 600) * per_run) % len(todo)
        todo = (todo[k:] + todo[:k])[:per_run]
    errs = []
    def one(u):
        try:
            return page_product(u, cur)
        except Exception as e:
            errs.append(str(e)[:40])
            return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        got = [r for r in ex.map(one, todo) if r]
    keep = [r for r in got if r.pop("_ld", True) or not need_ld]
    out += keep
    # Known products are read again a few at a time, so prices and stock stay right (before 24 Dec 2026 they were read once and never again).
    ks = list(known)
    k = (int(time.time() // 600) * REFRESH) % len(ks) if ks else 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        again = [r for r in ex.map(one, (ks[k:] + ks[:k])[:REFRESH]) if r]
    for r in again:
        o = known[r["u"]]
        if r["pr"] and r["c"] == o["c"]:
            o["pr"] = r["pr"]
        if r["pr"] or r.get("oos"):  # a page that shows neither (a block page, an empty shell) says nothing about stock
            o.pop("oos", None)
            if r.get("oos"):
                o["oos"] = 1
    print(f"  {key}: {len(urls)} product pages in sitemap, {len(todo)} read this run: {len(keep)} products, "
          f"{len(got) - len(keep)} not product pages (e.g. {[r['n'][:30] for r in got if r not in keep][:2]}), {len(errs)} failed {errs[:2]}")
    if not out:
        raise RuntimeError("no product pages could be read")
    return out


# WordPress sites without a shop: products are posts of their own type, read through the WordPress API.
WP_TYPES = {"matek": "portfolio"}


def wpapi(src):
    key, name, url, cur, lim, _ = src
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    out = []
    for pg in range(1, 20):
        j = get(f"{base}/?rest_route=/wp/v2/{WP_TYPES[key]}&per_page=100&page={pg}&_embed=wp:featuredmedia", want_json=True, tries=2)
        if not isinstance(j, list) or not j:
            break
        for p in j:
            n = BeautifulSoup((p.get("title") or {}).get("rendered", ""), "lxml").get_text()
            if re.search(r"\(EOL\)|discontinued", n, re.I):  # end of life
                continue
            media = ((p.get("_embedded") or {}).get("wp:featuredmedia") or [{}])[0] or {}
            img = ((media.get("media_details") or {}).get("sizes") or {}).get("medium_large", {}).get("source_url") or media.get("source_url") or ""
            out.append(item(n, p.get("link"), None, cur, img, (p.get("date_gmt") or p.get("date") or "")[:19] + "Z" if p.get("date") else None))
        if len(j) < 100:
            break
    if not out:
        raise RuntimeError("no products from the WordPress API")
    return out[:lim]


FOXEER_CATS = ("new-arrival-t-57 fpv-t-58 action-cam-t-46 fpv-cam-t-40 hi-res-t-47 racing-t-48 full-weather-t-49 night-fly-t-51 "
               "classic-t-50 zoom-t-55 flight-controller-t-78 esc-t-79 vtx-vrx-t-80 elrs-t-75 others-t-82 accessory-t-6 hd-cam-parts-t-70 "
               "t-rex-parts-t-62 predator-parts-t-63 toothless-parts-t-64 cat-parts-t-65 falkor-parts-t-66 razer-parts-t-67 arrow-parts-t-68 "
               "periphery-t-60 clearance-t-59").split()  # airsoft-t-61 left out


def foxeer(src):
    """The whole Foxeer catalogue. Pictures are lazy-loaded (a spinner gif in src), so take whichever
    attribute points at /upload/; the upload folder (goods/YYYY-MM-DD) is the launch date."""
    key, name, url, cur, lim, _ = src
    base = "https://www.foxeer.com"

    def pic(im):
        if im is None:
            return ""
        for v in im.attrs.values():
            v = " ".join(v) if isinstance(v, list) else str(v)
            m = re.search(r"(?:https?:)?//[^\s\"',]*?/upload/[^\s\"',]+|/upload/[^\s\"',]+", v)
            if m:
                return urljoin(base, m.group(0).replace("//upload/", "/upload/"))
        return ""

    def cat(c):
        out = []
        for pg in range(1, 30):
            try:
                soup = BeautifulSoup(get(f"{base}/{c}?page={pg}"), "lxml")
            except Exception:
                break
            cards = soup.select("li.product-item")
            new = 0
            for li in cards:
                a = li.select_one("h3 a[href], .product-name a[href]") or li.find("a", href=re.compile(r"-g-\d+"))
                if not a:
                    continue
                u = urljoin(base, a["href"]).split("?")[0]
                if any(o["u"] == u for o in out):
                    continue
                new += 1
                img = pic(li.find("img"))
                m = re.search(r"/goods/(\d{4}-\d\d-\d\d)/", img)
                pe = li.select_one(".price ins") or li.select_one(".price")
                out.append(item(a.get_text(" "), u, parse_amount(pe.get_text(" ") if pe else None, cur), cur, img,
                                m.group(1) + "T00:00:00Z" if m else None))
            if not cards or not new:
                break
        return out

    with ThreadPoolExecutor(max_workers=6) as ex:
        lists = list(ex.map(cat, FOXEER_CATS))
    out, seen = [], set()
    for lst in lists:
        for r in lst:
            if r["u"] not in seen:
                seen.add(r["u"]); out.append(r)
    if not out:
        raise RuntimeError("no product cards found")
    return out[:lim]


STRATS = {"static": static_list, "foxeer": foxeer, "sitemap": sitemap, "wpapi": wpapi, "css": css, "auto": auto, "shopify": shopify, "woo": woo, "html": html, "elefun": elefun, "iflight_home": iflight_home,
          "bigcommerce": bigcommerce, "magento": magento, "prestashop": prestashop, "dji": dji,
          "wix603700": wix603700, "ua_auto": ua_auto, "weblium": weblium}


def run(src):
    key = src[0]
    t0 = time.time()
    try:
        try:
            res = STRATS[src[5]](src)
        except Exception:
            if src[5] == "shopify":  # some Shopify stores lock products.json
                res = html(src)
            else:
                raise
        return key, res, None, time.time() - t0
    except Exception as e:
        return key, [], f"{type(e).__name__}: {e}"[:300], time.time() - t0


BUCKETS = [("433", 0.3, 0.5), ("900", 0.8, 1.0), ("1.3", 1.0, 1.4), ("1.6", 1.4, 1.9), ("2.1", 1.9, 2.3),
           ("2.4", 2.3, 2.6), ("3.3", 3.0, 3.5), ("3.8", 3.5, 4.2), ("4.4", 4.2, 4.7), ("4.9", 4.7, 5.3),
           ("5.8", 5.3, 6.0), ("6.2", 6.0, 7.2), ("7.5", 7.2, 8.0), ("8.5", 8.0, 9.6)]


def _bucket(ghz):
    for k, lo, hi in BUCKETS:
        if lo <= ghz < hi:
            return k
    return None


def bands(text, strict=False):
    """strict (descriptions): a bare "g" is too often grams, so require GHz/MHz."""
    t = (text or "").lower().replace(",", ".")
    g = r"ghz" if strict else r"g(?:hz)?"
    t = re.sub(r"\b5g8\b", "5.8g", t)
    t = re.sub(r"\b2g4\b", "2.4g", t)
    found = []
    # ranges like 1.7g-2.2g, 4.9g~6g
    for a, b2 in re.findall(r"\b(\d(?:\.\d+)?)\s*(?:g(?:hz)?)?\s*[-~–]\s*(\d(?:\.\d+)?)\s*" + g + r"\b", t):
        lo, hi = float(a), float(b2)
        if 0.3 <= lo < hi <= 9.6:
            for k, blo, bhi in BUCKETS:
                if blo < hi and bhi > lo:
                    found.append(k)
    for v in re.findall(r"\b(\d(?:\.\d+)?)\s*" + g + r"\b", t):
        k = _bucket(float(v))
        if k:
            found.append(k)
    for v in re.findall(r"\b(\d{3,4})\s*mhz\b", t):
        k = _bucket(int(v) / 1000)
        if k:
            found.append(k)
    if re.search(r"\b(868|915)\b", t):
        found.append("900")
    if re.search(r"dual[- ]?band|gemini|xrossband", t) and re.search(r"elrs|expresslrs|receiver|crsf|tx module", t):
        found += ["2.4", "900"]
    out = []
    for k in found:
        if k not in out:
            out.append(k)
    return out


def power_mw(text):
    t = (text or "").lower()
    vals = []
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(mw|w)\b", t):
        v = float(num) * (1 if unit == "mw" else 1000)
        if 1 <= v <= 15000:
            vals.append(v)
    vals += [float(n) for n in re.findall(r"\bpa(\d{2,4})\b", t) if 10 <= int(n) <= 2000]
    return int(max(vals)) if vals else None


def specs(r):
    name, desc = r["n"], r.pop("desc", "") or ""
    fb = bands(name) or bands(desc[:800], strict=True)
    pw = power_mw(name) or power_mw(desc[:800])
    if fb:
        r["fb"] = fb
    if pw:
        r["pw"] = pw


def iso_utc(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_date(v):
    """Shopify '2026-12-01T20:42:04-08:00' -> UTC ISO; None if unusable."""
    try:
        dt = datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return iso_utc(dt)
    except Exception:
        return None


def image_date(url):
    """Upload time of the product picture (HTTP Last-Modified), used as launch date when the store gives none."""
    if not url:
        return None
    m = re.search(r"[?&]v=(1[6-9]\d{8})\b", url)  # Shopify CDN version = upload unix time
    if m:
        return iso_utc(datetime.datetime.fromtimestamp(int(m.group(1)), datetime.timezone.utc))
    try:
        if creq is not None:
            r = creq.head(url, headers=HEADERS, impersonate="chrome", timeout=15, allow_redirects=True)
        else:
            r = requests.head(url, headers=HEADERS, timeout=15, allow_redirects=True)
        lm = r.headers.get("Last-Modified") or r.headers.get("last-modified")
        if lm:
            from email.utils import parsedate_to_datetime
            return iso_utc(parsedate_to_datetime(lm))
    except Exception:
        pass
    return None


def add_launch_dates(items, prev):
    """d = launch date on the source: store date, else picture upload time; dq says which (store/image)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    todo = []
    for r in items:
        d = norm_date(r.get("d")) if r.get("d") else None
        if d:
            r["d"], r["dq"] = d, "store"
            continue
        r.pop("d", None)
        old = prev.get(r["u"]) or {}
        if old.get("d") and old.get("dq") in ("store", "image"):
            r["d"], r["dq"] = old["d"], old["dq"]
        else:
            todo.append(r)
    with ThreadPoolExecutor(max_workers=16) as ex:
        dates = list(ex.map(lambda r: image_date(r.get("img")), todo))
    by_src = {}
    for r, d in zip(todo, dates):
        by_src.setdefault(r["s"], []).append((r, d))
    for src, pairs in by_src.items():
        got = [(r, d) for r, d in pairs if d]
        # servers that stamp every file with "now" tell us nothing
        fresh = [d for _, d in got if now - datetime.datetime.fromisoformat(d.replace("Z", "+00:00")) < datetime.timedelta(hours=3)]
        if len(got) >= 3 and len(fresh) > 0.6 * len(got):
            print(f"  {src}: image dates look generated, ignoring")
            continue
        for r, d in got:
            dt = datetime.datetime.fromisoformat(d.replace("Z", "+00:00"))
            if datetime.datetime(2015, 1, 1, tzinfo=datetime.timezone.utc) < dt <= now + datetime.timedelta(days=1):
                r["d"], r["dq"] = d, "image"
    n = {}
    for r in items:
        n[r.get("dq", "seen")] = n.get(r.get("dq", "seen"), 0) + 1
    print("launch dates:", n)


def tidy_name(r, skey, names):
    n = re.sub(r"^\s*[\[【](?:flash sale|beta test|hot|new|pre-?order)[\]】]\s*", "", r["n"], flags=re.I)
    if skey == "banggood":  # Banggood answers in the visitor's language; the URL slug is always English
        m = re.search(r"/([^/]+)-p-\d+\.html", r["u"])
        if m:
            slug = m.group(1)
            for a, b in (("-or-", "/"), ("-and-", " & "), ("_", "."), ("+", "x"), ("-", " ")):
                slug = slug.replace(a, b)
            n = re.sub(r"\s+", " ", slug).strip()
    n = re.sub(r"^(?:\d\s+){2,}", "", n)  # rating/badge digits glued in front (FPVUA)
    # button / label text glued to names on Ukrainian sites
    n = re.sub(r"^\s*(?:\+\s+|(?:Детальніше|Докладніше|Подробнее|Детальнее|Купити|More|Details)\s*:?\s*)", "", n, flags=re.I)
    n = re.sub(r"\s*(?:Артикул|Код товару|SKU)\s*:.*$", "", n, flags=re.I)
    n = re.sub(r"\s+\d[\d\s]*[.,]\d{2}\s*(?:грн\.?|₴)?$", "", n)  # price glued to the end
    if not n.strip() or re.fullmatch(r"(?:Детальніше|Докладніше|Подробнее|Купити|More|Details)\W*", n.strip(), re.I):
        slug = re.sub(r"\.html?$", "", r["u"].rstrip("/").rsplit("/", 1)[-1])
        if slug and not slug.isdigit():
            n = re.sub(r"[-_]+", " ", unquote(slug)).strip().title()
    words = n.split()
    half = len(words) // 2
    if half >= 2 and " ".join(words[:half]).lower() in " ".join(words[half:]).lower():  # name printed twice
        n = " ".join(words[half:]) if len(" ".join(words[half:])) >= len(" ".join(words[:half])) else " ".join(words[:half])
    return n.strip()


JUNK = re.compile(r"zigbee|sonoff|tuya|ewelink|розумн\w* (автомат|розетка)|автомат .*wi-?fi|інвертор|tourniquet|турнікет|foot warmer|insole|gas spray|tactical medicine|first aid"
                  r"|подводн|underwater|катер\b|лодк|\bboat\b|радиоуправляем\w* машин|\brc car\b|автомодел"
                  # 3D printers and their supplies (not drone gear)
                  r"|bambu ?lab|\bfilament|філамент|филамент|3d[- ]?printers?\b|3d-?принтер|\bextruder|экструдер|екструдер|hot ?end\b|хотэнд|build plate|\bnozzles?\b|makerbot|walkie-?talkie"
                  # RC cars and other things on wheels, returned goods, test entries in a store's own system
                  r"|yikong|traction hobby|turbo racing (?:c\d|\d)|\btruggy|\bbuggy\b|rock crawler|monster truck|\b1[:/](?:5|6|7|8|10|12|14|16|18|24|28|64|76)\b.*\b(?:car|truck|rtr|scale|rc)\b"
                  # vehicle trackers, farm navigation and mobile-phone boosters from the general radio shops
                  r"|teltonika|bitrek|wialon|\btrimble\b|teejet|agroline|fuel (?:level|consumption)|\btractor|towed equipment|gps (?:monitoring|tracker)|eurolink|hicom|cel-fi|hitech dcs"
                  r"|(?<![.\d])[234]g\b.*(?:repeater|booster|amplifier|signal)|\bgsm\b|repeater installation|gift card|\bbanner\b"
                  r"|^(?:оборудование для fpv|fpv-комплекты готовые|fpv-дроны и комплекты|цифровой видеопротокол$|зарядка для аккумуляторов$)"  # category tiles
                  r"|price difference|make up the difference|free shipping info|enjoy the fun of play"
                  r"|\(return\)|testing of paid|тестування прод|\btest product|item customi[sz]ation|special order link|free gps tracking"
                  r"|creality|prusa|anycubic|elegoo|flashforge|\bqidi\b|\bresin\b|фотополимер", re.I)
FLASHARMY_KEEP = re.compile(r"drone|дрон|fpv|detector|детектор|chuika|чуйка|antenna|антен|reconnaissance|розвідк|mhz|ghz|arrakis|dzyha", re.I)


RU_SKIP = re.compile(r"mavic|dji (mini|air|neo|osmo|pocket|rc\b)|\b(mini [2-5]|air 3s?|neo 2?|matrice)\b|huawei|ускоритель|accelerator", re.I)


def junk(r, skey, names):
    n = r["n"]
    if skey in RU_KEYS and RU_SKIP.search(n):
        return True
    if JUNK.search(n) or n.strip().lower() == names.get(skey, "").lower():
        return True
    if len(n.strip()) < 3 or re.match(r"(технічні|технические|характеристики|детальніше|докладніше|подробнее)\b", n.strip(), re.I):
        return True
    known = skey in LINK_PATTERNS and re.search(LINK_PATTERNS[skey], r["u"])  # a product page we were told to read
    if r.get("pr") is None and len(n.split()) <= 2 and not re.search(r"\d", n) and not known:  # category tiles
        return True
    if skey == "flasharmy" and (not FLASHARMY_KEEP.search(n) or (len(n.split()) <= 3 and not re.search(r"\d", n) and n.lower().endswith("s"))):
        return True
    return False


# ---------------------------------------------------------------- English names
CYR = re.compile(r"[А-Яа-яЇїІіЄєҐґЁё]")
TR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "translations.json")
NO_WORDS = {"mottaker": "receiver", "sender": "transmitter", "kabel": "cable", "ladekabel": "charging cable",
            "lader": "charger", "batteri": "battery", "kanaler": "channels", "kanal": "channel", "stk": "pcs",
            "sett": "set", "med": "with", "uten": "without", "svart": "black", "hvit": "white", "rød": "red",
            "grå": "grey", "blå": "blue", "grønn": "green", "gul": "yellow", "veske": "bag", "koffert": "case",
            "antenne": "antenna", "briller": "goggles", "skjerm": "screen", "ramme": "frame", "reservedeler": "spare parts",
            "propeller": "propellers", "deksel": "cover", "holder": "holder", "fjernkontroll": "remote controller"}


def norwegian_to_english(n):
    def sub(m):
        w = m.group(0); e = NO_WORDS.get(w.lower())
        if not e:
            return w
        return e[0].upper() + e[1:] if w[0].isupper() else e
    n = re.sub(r"(?<=\d)stk\b", " pcs", n)
    return re.sub(r"[A-Za-zÆØÅæøå]+", sub, n)


def machine_translate(text, lang=None):
    """MyMemory free API (no key, no account). Returns None when it can't give a clean answer."""
    src = lang or ("ru" if re.search(r"[ыэъЫЭЪёЁ]", text) else "uk")
    try:
        j = get("https://api.mymemory.translated.net/get?langpair=%s|en&q=%s" % (src, quote_plus(text[:450])),
                want_json=True, tries=1, timeout=12)
    except Exception:
        return None
    t = clean(((j or {}).get("responseData") or {}).get("translatedText") or "")
    if str(j.get("responseStatus")) != "200" or not t or "MYMEMORY" in t.upper() or "QUERY LENGTH" in t.upper():
        return None
    if len(CYR.findall(t)) > len(CYR.findall(text)) / 3:  # mostly untranslated
        return None
    return t.replace("&quot;", '"').replace("&#39;", "'").replace("&amp;", "&")


NO_PIC = re.compile(r"default-home_default|wpspin|placeholder|no[-_]?image|noimage|/default\.(?:png|jpe?g)$", re.I)


def pick_image(page, name):
    """The first Bing image result whose title or page address names the product: at least two thirds of the words, and every model number."""
    import html as H
    words = [w for w in re.findall(r"[a-z0-9à-ÿа-яіїєґ]+", name.lower()) if len(w) > 1 and w not in ("the", "for", "and", "with", "of")]
    codes = [w for w in words if re.search(r"\d", w)]
    for m in list(re.finditer(r'\bm="(\{[^"]+\})"', page))[:12]:
        try:
            j = json.loads(H.unescape(m.group(1)))
        except Exception:
            continue
        hay = re.sub(r"[^a-z0-9à-ÿа-яіїєґ]", "", " ".join(str(j.get(k) or "") for k in ("t", "desc", "purl", "murl")).lower())
        if j.get("turl") and words and all(c in hay for c in codes) and sum(w in hay for w in words) >= len(words) * 2 / 3:
            return j["turl"].split("&")[0] + "&w=500&h=400"
    return ""


def missing_pictures(items, prev, limit=60):
    """Products whose store has no picture get the first Bing image result for their name (kept between runs)."""
    try:
        chosen = json.load(open(os.path.join(os.path.dirname(TR_FILE), "pictures.json"), encoding="utf-8"))
    except Exception:
        chosen = {}
    todo = []
    for r in items:
        if r.get("img") and not NO_PIC.search(r["img"]):
            continue
        if chosen.get(r["s"] + "|" + r["n"]):  # checked by eye
            r["img"], r["ims"], r["imv"] = chosen[r["s"] + "|" + r["n"]], 1, 1
            continue
        o = prev.get(r["u"]) or {}
        if o.get("imv") and o.get("img"):
            r["img"], r["ims"], r["imv"] = o["img"], 1, 1
        else:
            todo.append(r)
    def find(r):
        q = r["n"] if re.search(r"[a-z]", r["n"], re.I) else r["n"]
        try:
            t = get("https://www.bing.com/images/search?q=" + requests.utils.quote(q[:120]) + "&form=HDRSC2&first=1&setlang=en", tries=1, timeout=15)
        except Exception:
            return ""
        return pick_image(t, q)
    with ThreadPoolExecutor(max_workers=6) as ex:
        found = list(ex.map(find, todo[:limit]))
    n = 0
    for r, im in zip(todo, found):
        if im:
            r["img"], r["ims"], r["imv"] = im, 1, 1
            n += 1
        else:
            r["img"] = ""  # the page shows a symbol
    print(f"pictures: {n} found by image search, {max(0, len(todo) - n)} products still without one")


BACKFILL_DAY = "2026-12-19"  # whole maker catalogues were added this day; their undated products aren't new


def backfill_firstseen(items, prev, since, today):
    """Products without a launch date sort by when we first saw them. When a source brings in many undated products at once
    (a whole catalogue added), they are old products, not launches: give them the list's start date, which the site shows as 'date unknown'."""
    new = {}
    for r in items:
        if r.get("dq") in ("store", "image"):
            continue
        if (r.get("f") == BACKFILL_DAY and since < BACKFILL_DAY) or (r["s"] == "airshop" and r.get("f") == "2026-12-22"):  # Airshop came back that day
            r["f"] = since
        elif r["u"] not in prev and r.get("f") == today:
            new.setdefault(r["s"], []).append(r)
    n = 0
    for src, lst in new.items():
        if len(lst) > 10:
            for r in lst:
                r["f"] = since
            n += len(lst)
    if n:
        print(f"first seen: {n} undated products from whole catalogues marked as 'date unknown'")


def price_history(items, prev, old_gone, rates, today):
    """"ph" on an item = [[day, price], ...] in the store's own currency, oldest first, only when the price has changed.
    Returns the histories of products that are off the lists right now, so they are not lost if the product comes back.
    Changes under 3 % or 10 kr are left out: some stores convert their prices and wobble a little every day."""
    try:
        seed = json.load(open(os.path.join(os.path.dirname(TR_FILE), "price_seed.json"), encoding="utf-8"))
    except Exception:
        seed = {}
    n = 0
    for r in items:
        old = prev.get(r["u"]) or {}
        gone = old_gone.get(r["u"]) or {}
        cur = r.get("c")
        # a baseline for every price: the day we first saw this price is not known for old items, so use the first-seen day
        h = [list(x) for x in (old.get("ph") or gone.get("ph") or seed.get(r["u"]) or [])]
        if (old.get("c") or gone.get("c") or cur) != cur:
            h = []
        if not h and old.get("pr") and old.get("c") == cur:
            h = [[old.get("f") or today, old["pr"]]]
        if r.get("pr"):
            if not h:
                continue
            last = h[-1][1]
            if not 0.35 <= r["pr"] / last <= 2.8:  # not a sale: the price was read wrong before, or it is another version
                continue
            if abs(r["pr"] - last) >= 0.03 * last and abs(r["pr"] - last) * rates.get(cur, 1) >= 10:
                if h[-1][0] == today and len(h) > 1:
                    h.pop()
                    if abs(r["pr"] - h[-1][1]) >= 0.03 * h[-1][1]:
                        h.append([today, r["pr"]])
                else:
                    h.append([today, r["pr"]])
        if len(h) > 1:
            r["ph"] = h[-12:]
            n += 1
    here = {r["u"] for r in items}
    limit = (datetime.date.fromisoformat(today) - datetime.timedelta(days=60)).isoformat()
    left = {u: {"c": it.get("c"), "ph": it["ph"]} for u, it in prev.items() if it.get("ph")}
    left = {u: g for u, g in {**old_gone, **left}.items() if u not in here and g["ph"][-1][0] >= limit}
    print(f"price history: {n} products with a price change, {len(left)} kept for products off the lists")
    return left


def english_names(items, prev, limit=150):
    """Product names on the page are English: our own list first, then earlier runs, then MyMemory for new names.
    The original name is kept in "n0" (search uses both); the link still goes to the store's own page."""
    try:
        manual = json.load(open(TR_FILE, encoding="utf-8"))
    except Exception:
        manual = {}
    cache = {}
    for it in prev.values():
        if it.get("n0") and it.get("n") and not CYR.search(it["n"]):
            cache[it["n0"]] = it["n"]
    todo = []
    for r in items:
        orig = r["n"]
        if r["s"] == "elefun":
            en = norwegian_to_english(orig)
            if en != orig:
                r["n0"], r["n"] = orig, en
            continue
        if not CYR.search(orig):
            continue
        en = manual.get(orig) or cache.get(orig)
        if en:
            r["n0"], r["n"] = orig, en
        else:
            todo.append(r)
    names = list(dict.fromkeys(r["n"] for r in todo))[:limit]
    ru = {r["n"] for r in todo if r["s"] in RU_KEYS}
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = dict(zip(names, ex.map(lambda n: machine_translate(n, "ru" if n in ru else None), names)))
    done = 0
    for r in todo:
        en = got.get(r["n"])
        if en:
            r["n0"], r["n"] = r["n"], en
            done += 1
    left = sum(1 for r in items if CYR.search(r["n"]))
    print(f"English names: {done} machine-translated this run, {left} still in the original language")


def main():
    only = set(sys.argv[1:])
    rates, rate_src = rates_nok()
    prev, since, old_seen, old_gone = {}, None, {}, {}
    today = datetime.datetime.now(OSLO).date().isoformat()
    try:
        old = json.load(open(OUT, encoding="utf-8"))
        since = old.get("since")
        old_seen = old.get("seen") or {}
        old_gone = old.get("phGone") or {}
        for it in old.get("items", []):
            prev[it["u"]] = it
            since = since or it.get("f")
            if it.get("f") and it["f"] < since:
                since = it["f"]
    except Exception:
        pass
    since = since or today
    srcs = [s for s in SOURCES if not only or s[0] in only]
    with ThreadPoolExecutor(max_workers=24) as ex:
        results = list(ex.map(run, srcs))
    items, report = [], []
    names = {s[0]: s[1] for s in SOURCES}
    kept_from = {}
    first = dict(old_seen)  # "store|name" -> day first seen, so a product that drops out for a while doesn't come back as new
    for it in prev.values():
        kept_from.setdefault(it.get("s"), []).append(it)
        first.setdefault(it.get("s", "") + "|" + (it.get("n0") or it["n"]).lower(), it.get("f") or today)
    for (key, res, err, dt) in results:
        skey = ALIAS.get(key, key)
        print(f"{key:14s} {len(res):4d} items  {dt:5.1f}s  {err or ''}")
        if not res and err and key == skey and kept_from.get(skey):  # the site didn't answer this time: keep what we had
            res = [{k: v for k, v in it.items() if k in ("n0", "n", "u", "pr", "c", "img", "d", "ims", "oos")} for it in kept_from[skey]]
            for r in res:
                if r.get("n0"):
                    r["n"] = r.pop("n0")
            err = (err or "") + " (showing the products from the last good run)"
        report.append({"k": key, "name": names[key], "url": dict((s[0], s[2]) for s in SOURCES)[key],
                       "ok": bool(res) and not err, "count": len(res), "error": err, "region": "ua" if key in UA_KEYS else "ru" if key in RU_KEYS else "no" if key == "elefun" else "other",
                       **({"ua": True} if key in UA_KEYS else {})})
        for r in res:
            if not r["u"] or not r["n"]:
                continue
            r["n"] = tidy_name(r, skey, names)
            if junk(r, skey, names):
                continue
            c = (r["c"] or "USD").upper()
            r["nok"] = round(r["pr"] * rates[c]) if r["pr"] and c in rates else None
            r["s"] = skey
            specs(r)
            r["f"] = (prev.get(r["u"]) or {}).get("f") or first.get(skey + "|" + r["n"].lower()) or today
            items.append(r)
    # drop exact duplicate URLs (hobbyrc appears twice)
    seen, uniq = set(), []
    for r in items:
        if r["u"] in seen:
            continue
        seen.add(r["u"]); uniq.append(r)
    now = {r["s"] + "|" + r["n"].lower() for r in uniq}
    add_launch_dates(uniq, prev)
    backfill_firstseen(uniq, prev, since, today)
    english_names(uniq, prev)
    uniq = [r for r in uniq if not JUNK.search(r["n"])]  # again, now that the names are in English
    missing_pictures(uniq, prev)
    try:
        gone = price_history(uniq, prev, old_gone, rates, today)
    except Exception as e:  # the product list matters more than the history
        print("price history failed:", type(e).__name__, e)
        gone = old_gone
        for r in uniq:
            h = (prev.get(r["u"]) or {}).get("ph")
            if h:
                r["ph"] = h
    data = {
        "since": since,
        "updated": datetime.datetime.now(OSLO).strftime("%Y-%m-%d %H:%M"),
        "updatedUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rates": {k: round(v, 4) for k, v in rates.items()}, "rateSource": rate_src,
        "sources": [r for r in report if r["k"] not in ALIAS],
        "items": uniq, "phGone": gone,
        "seen": {k: v for k, v in first.items() if k not in now and v >= (datetime.datetime.now(OSLO).date() - datetime.timedelta(days=60)).isoformat()},
    }
    for main_k in set(ALIAS.values()):
        grp = [r for r in report if r["k"] == main_k or ALIAS.get(r["k"]) == main_k]
        for r in data["sources"]:
            if r["k"] == main_k:
                r["ok"] = any(x["ok"] for x in grp); r["count"] = sum(x["count"] for x in grp)
                r["error"] = None if r["ok"] else r["error"]
    ok = [r for r in data["sources"] if r["ok"]]
    print(f"TOTAL {len(uniq)} items, {len(ok)}/{len(data['sources'])} sources, rates from {rate_src}")
    if len(uniq) < 40 and not only:
        print("Too few items - keeping the previous file.")
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
