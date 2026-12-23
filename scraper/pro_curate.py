"""Cleaning rules for the C-UAS and Camera drones lists (23 Dec 2026).

curate() runs on every list before the hand corrections in pro_overrides.json, so those always win:
  BLOCK   maker -> pages that aren't products of the right kind (articles, spare parts, rifles, software ...)
  ONLY    maker -> the few relevant products of a maker whose catalogue is mostly something else
  RULES   maker -> [(name or url regex, {fields})]: right name, type, use or size
  DEFAULT_USE  the use a maker's drones get when their page doesn't say
It also removes the same product listed twice by one maker (language versions, "A400" / "A400 Series Radars").
"""
import re
import unicodedata
from urllib.parse import urlparse

R = lambda s: re.compile(s, re.I)

BLOCK = {k: R(v) for k, v in {
    # C-UAS
    "x-silentium": r"\bmapit\b|\bmerlin\b|spacewatch",
    "x-mydefence": r"/technology/|wideband xf antenna|^wearable solutions$|^en us$|^meet us$|catalog",
    "x-weibel": r"ballistic|defense[- ]explained",
    "x-rantelon": r"frequency converter",
    "x-atreyd": r"ultrasonic|frontline|aos1",
    "x-cerbair": r"notre-entreprise",
    "x-harmattan": r"vshorad|irifi",
    "x-bbbs": r"combat simulation|fighter-pilot",
    "x-skylock": r"defensive-guide",
    "x-digitaleagle": r"camera|vtol|surfboard|/shop/(wl|ypo|wpf|qr|e-vtol)",
    "x-ppsh": r"catalog1",
    "x-zala": r"teplovizor|тепловизор",
    "x-art": r"approach radar|art-par|bigdata|testbench|\bhmi\b|transponder|dataexplorer|classifier|simulator|\bsar\b",
    "x-aps": r"anti-drone systems$|ultra-precise|/san/",
    "x-blighter": r"nexus hmi",
    "x-forceeffect": r"parallax|heisenberg|meson",
    "x-marss": r"climberguard|mobtronic|radirguard",
    "x-droptec": r"^dropster$",
    "x-nordicad": r"^kreuger",
    "x-piranha": r"kompleksnyy|kupolnyy",
    "x-dedrone": r"technology-partners|ptz cameras|^drone defender$",
    "x-detect": r"birdstrike",
    "x-echodyne": r"radar for|/uas-aam|^mesa|echoware",
    "x-fortem": r"dronehangar",
    "x-matrixspace": r"ai-platform",
    "x-northrop": r"improved-threat",
    "x-unival": r"unival approach|screening|radiation|checkpoint|unixpass|unixlock|unixvan|surveillan[cv]e vans|eod van|hcm1|workshop van|discontinued|the-unival-approach|spectrum monitoring|\bmbx\b|\bmss\b|\bmxv\b",
    # camera drones
    "d-potensic": r"rid-916|potensic sas",
    "d-syma": r"helicopter|osprey|\bs ?5h\b|s107|s111|s109",
    "d-inspiredflight": r"/if1200$",
    "d-brinc": r"brinc beyond|brincball|brinc-ball",
    "d-draganfly": r"control system|smartvital|/lidar/",
    "d-harrisaerial": r"uav22|magarrow|miniranger",
    "d-percepto": r"\baxion\b|\baim\b",
    "d-hexadrone": r"tr-lock",
    "d-jouav": r"\bgtk\b|x20p",
    "d-feima": r"/products/(3d|payload)/",
    "d-doosan": r"powerpack|pemfc|sofc",
    "d-prodrone": r"air-water|/samurai",
    "d-blueinnovation": r"/bep/",
    "d-ageagle": r"shop-sensors",
    "d-quantum": r"qbase",
    "d-fixar": r"xgroundcontrol|/xgcs",
    "d-atlasdyn": r"ultra$|stationpro|relay|tether$|ortus|rover|kalos|argus|visorff|stag$",
    "d-emesent": r"drone-rtk",
}.items()}

ONLY = {k: R(v) for k, v in {
    "x-resourceind": r"3008 j|retwis|pulse",
    "x-ecs": r"blacktalon|claw",
}.items()}

HS = {"cs": ["consumer"]}
RULES = {k: [(R(a), b) for a, b in v] for k, v in {
    "x-advent": [(r"timofiy", {"sub": ["visual", "guns"]})],
    "x-droneshield": [(r"response kit", {"n": "Immediate Response Kit", "sub": ["rf", "jammer"]})],
    "x-mydefence": [(r"soldier kit", {"n": "Soldier Kit", "sub": ["rf", "jammer"]})],
    "x-atreyd": [(r"drone wall|dmi1|dsb1", {"sub": ["interceptor"]}), (r"atreyd os", {"sub": ["c2"]})],
    "x-cerbair": [(r"hydra", {"sub": ["rf"]}), (r"chimera", {"sub": ["rf", "jammer"]}), (r"medusa", {"sub": ["rf", "cyber"]})],
    "x-harmattan": [(r"namib", {"sub": ["rf"]})],
    "x-apolloshield": [(r"command center", {"sub": ["c2"]})],
    "x-elbit": [(r"m209", {"n": "SkyBurst M209 HEP (RF), 40 mm", "sub": ["40mm"]})],
    "x-resourceind": [(r"retwis", {"n": "RETIA RETWIS 5+", "sub": ["radar"]}), (r"pulse", {"n": "PULSE 50 gun-mount jammer"}), (r"3008", {"n": "UniForce 3008 J"})],
    "x-aps": [(r"fieldctrl-runway", {"n": "FIELDctrl Runway"}), (r"ultra-lr", {"n": "FIELDctrl Ultra LR"}), (r"ultra-sr", {"n": "FIELDctrl Ultra SR"}),
              (r"fieldctrl-range", {"n": "FIELDctrl Range"}), (r"terrahawk", {"n": "Terrahawk Paladin (MSI & APS)", "sub": ["radar", "guns"]})],
    "x-digitaleagle": [(r"jammer", {"n": "Digital Eagle anti-drone jammer"})],
    "x-ecs": [(r"blacktalon", {"sub": ["rf", "jammer"]})],
    "x-forceeffect": [(r"axion|\brao\b", {"sub": ["rf"]})],
    "x-marss": [(r"nidar", {"sub": ["c2"]})],
    "x-nordicad": [(r"vipro", {"n": "Vipro launcher", "sub": ["interceptor"]})],
    "x-hpwust": [(r"drohnenabwehr", {"n": "HP Wüst drone jammers"})],
    "x-piranha": [(r"piranha_detector", {"n": "PIRANHA drone detector", "sub": ["rf"]}), (r"piranha-detector", {"n": "PIRANHA drone detector", "sub": ["rf"]}),
                  (r"hunter_super", {"n": "HUNTER Super Speed interceptor drone", "sub": ["interceptor"]}),
                  (r"mspbpla-12", {"n": "MSPBPLA-12 mobile counter-UAV system", "sub": ["jammer"]}),
                  (r"df-md", {"n": "DF-M multi-channel directional jammer", "sub": ["jammer"]}),
                  (r"sf-3", {"n": "SF-3 portable counter-UAV device", "sub": ["jammer"]}),
                  (r"had-5", {"n": "PIRANHA HAD-5 omnidirectional jammer (panel)", "sub": ["jammer"]})],
    "x-av": [(r"locust", {"sub": ["laser"]}), (r"titan", {"sub": ["rf", "cyber"]})],
    "x-allen": [(r"bullfrog", {"sub": ["guns"]})],
    "x-chaos": [(r"astria|vanquish", {"sub": ["radar"]})],
    "x-dedrone": [(r"trailer|portable|tactical", {"sub": ["rf", "radar", "visual"]}), (r"^dedrone trailer", {"n": "DedroneTrailer"}),
                  (r"^dedrone portable", {"n": "DedronePortable"}), (r"^dedrone tactical", {"n": "DedroneTactical"})],
    "x-detect": [(r"dronewatcher", {"sub": ["rf"]})],
    "x-fortem": [(r"^r40$", {"n": "TrueView R40 Radar"})],
    "x-l3harris": [(r"vampire", {"sub": ["missiles"]})],
    "x-rohde": [(r"ardronis", {"sub": ["rf", "jammer"]})],
    "x-whitefox": [(r"/stratus", {"n": "STRATUS", "sub": ["rf", "c2"]})],
    "x-kongsberg": [(r"protector", {"sub": ["guns"]})],
    # camera drones
    "d-autel": [(r"dragonfish", {"cs": ["security", "mapping"], "sz": "medium"}), (r"evo max", {"cs": ["security", "inspection"], "sz": "small"}),
                (r"640t|enterprise v3|evo (iii|ⅲ)", {"cs": ["inspection"], "sz": "small"}), (r"rtk", {"cs": ["mapping"], "sz": "small"}), (r"evo ii pro", {"sz": "small"})],
    "d-parrot": [(r"anafi-thermal", {"n": "ANAFI Thermal", "cs": ["inspection"], "sz": "small"})],
    "d-potensic": [(r"atom", {"cs": ["consumer"], "sz": "mini"})],
    "d-holystone": [(r"HS210MiniDrone", {"n": "HS210"}), (r"/HS440\.", {"n": "HS440"}), (r"/H4831\.", {"n": "H4831 stunt drone with wheels"}), (r".", HS)],
    "d-draganfly": [(r"commander2", {"n": "Commander 2", "cs": ["security", "mapping"], "sz": "medium"})],
    "d-harrisaerial": [(r"carrier h6 hybrid drone", {"n": "Carrier H6 Hybrid", "cs": ["cargo", "inspection"], "sz": "xl"}), (r"carrier", {"cs": ["cargo", "inspection"]})],
    "d-percepto": [(r"ranger ogi", {"cs": ["inspection"]})],
    "d-jouav": [(r"cw-20e", {"n": "CW-20E", "sz": "large"}), (r"cw-80e", {"n": "CW-80E", "sz": "xl"}), (r"cw-30e", {"n": "CW-30E", "sz": "xl"}),
                (r"cw-40", {"n": "CW-40", "sz": "xl"}), (r"hangar", {"cs": ["inspection", "security"]})],
    "d-feima": [(r"/fixed_wing/|/multirotor/d", {"cs": ["mapping"]}), (r"/multirotor/e", {"cs": ["inspection"]})],
    "d-garuda": [(r"delivery-drone-10kg", {"n": "Delivery Drone 10 kg", "cs": ["cargo"], "sz": None}), (r"delivery-drone-50kg", {"n": "Delivery Drone 50 kg", "cs": ["cargo"], "sz": "xl"}), (r"delivery-drone-75kg", {"n": "Delivery Drone 75 kg", "cs": ["cargo"], "sz": "xl"}), (r"/defense-drones/g", {"cs": ["security"], "sz": None}), (r"ndt|bi-drone", {"cs": ["inspection"], "sz": None}), (r"5g3b", {"cs": ["inspection"], "sz": None})],
    "d-doosan": [(r"dt30x|ds035|ds30", {"cs": ["inspection"]}), (r"dj25", {"cs": ["mapping"]})],
    "d-prodrone": [(r"pdrescue", {"cs": ["security"]})],
    "d-nordicunmanned": [(r"ar100|noctis", {"cs": ["security"]}), (r"noctis", {"sz": None})],
    "d-ukrspec": [(r"mini shark", {"cs": ["security"], "sz": None})],
    "d-ageagle": [(r"altum|rededge", {"sz": None})],
    "d-delair": [(r"dt26x-surveillance", {"n": "DT26E Surveillance"}), (r"uav-dt26m", {"n": "DT26E Tactical"})],
    "d-event38": [(r"e38[46]", {"cs": ["mapping", "agri"], "sz": "medium"})],
    "d-castral": [(r"atlas-c4eye", {"n": "Atlas C4EYE", "cs": ["security"]})],
    "d-atlasdyn": [(r"micro", {"cs": ["security", "inspection"], "sz": "small"}), (r"nest", {"cs": ["security", "inspection"]}), (r"a1$", {"sz": "medium"})],
}.items()}

DEFAULT_USE = {"d-autel": "inspection", "d-skydio": "security", "d-teal": "security", "d-brinc": "security", "d-flyability": "inspection",
               "d-draganfly": "inspection", "d-ascent": "security", "d-percepto": "inspection", "d-airobotics": "inspection", "d-hexadrone": "inspection",
               "d-jouav": "mapping", "d-gdu": "inspection", "d-topxgun": "agri", "d-feima": "mapping", "d-ideaforge": "security", "d-garuda": "inspection",
               "d-asteria": "security", "d-doosan": "inspection", "d-prodrone": "inspection", "d-nordicunmanned": "security", "d-ukrspec": "security",
               "d-skyeton": "security", "d-castral": "mapping", "d-atlasdyn": "security", "d-threod": "security", "d-geoscan": "mapping",
               "d-wingtra": "mapping", "d-quantum": "mapping", "d-delair": "mapping", "d-event38": "mapping", "d-carbonix": "mapping",
               "d-acecore": "inspection", "d-freefly": "cinema", "d-harrisaerial": "cargo", "d-inspiredflight": "inspection"}
HEAVY = {"d-griff", "d-malloy", "d-harrisaerial", "d-xag", "d-ascent"}  # makers of big drones: "heavy" is a fair guess

# a page that belongs to another brand of the same company (www / language / "en-us" versions are the same page)
LANG = R(r"^/(?:[a-z]{2}(?:-[a-z]{2,4})?)(?=/)")
GENERIC = R(r"\b(drones?|jammers?|detectors?|radars?|series|systems?|counter|c-?uas|cuas|uas|uavs?|vtol|foldable|quadcopter|remote control|the|for)\b|[®™©]")


def canon(u):
    p = urlparse(u or "")
    path = re.sub(r"/{2,}", "/", p.path).rstrip("/").lower()
    path = re.sub(r"\.html?$", "", LANG.sub("", path) if path.count("/") > 1 else path)
    q = "?" + p.query if re.search(r"(^|&)(products?_?id|id|p)=", p.query) else ""
    return p.netloc.replace("www.", "").lower() + path + q + ("#" + p.fragment.lower() if p.fragment else "")


def core(name, maker=""):
    """The bare model name: 'Dronetag RIDER' = 'RIDER', 'A400 Series Radars' = 'A400'."""
    n = unicodedata.normalize("NFKC", name).lower()
    first = re.split(r"[\s(]", maker.lower())[0]
    if len(first) > 2 and n.startswith(first + " "):
        n = n[len(first):]
    c = re.sub(r"[^a-z0-9а-яіїєґ+]", "", GENERIC.sub(" ", n))
    return c or re.sub(r"\W", "", n)


JUNK_TEXT = R(r"https?://\S+|en visitant notre site[^.]*\.(?:\s*politique de confidentialité)?|(?:we|this (?:web)?site) uses? cookies[^.]*\.|good things happen when we talk\.[^.]*\.?|skip to (?:main )?content")


def tidy_text(t):
    t = re.sub(r"\s+", " ", JUNK_TEXT.sub(" ", t or "")).strip(" |·-*")
    return t if len(t) >= 25 else ""


def curate(mode, items, sources, seeds, types):
    """types(item, list) sets the categories; seeds = {source key: {seed name: [types]}}."""
    names = {s["k"]: s["name"] for s in sources}
    out, urls, cores, dropped = [], set(), {}, 0
    for it in items:
        k, hay = it["s"], f"{it['n']} {it['u']}"
        probe = lambda rx: rx.search(it["n"]) or rx.search(it["u"].rstrip("/")) or rx.search(it["u"]) or rx.search(hay)
        if (k in BLOCK and probe(BLOCK[k])) or (k in ONLY and not probe(ONLY[k])):
            dropped += 1
            continue
        if not it.get("n1"):
            it["n1"] = it["n"]  # name as read, so rules keep matching on the next run
        seed = (seeds.get(k) or {}).get(it["n1"])
        if seed:
            types(it, list(seed))
        elif mode == "cam" and it.get("cs") == ["consumer"] and k in DEFAULT_USE:
            types(it, [DEFAULT_USE[k]])
        if mode == "cam" and not seed and it.get("sz") == "xl" and k not in HEAVY and not re.search(r"\d{2,3} ?kg|agras|spray", f"{it['n']} {it.get('x', '')}", re.I):
            it["sz"] = None
        for rx, f in RULES.get(k, []):
            if rx.search(it["n1"]) or rx.search(it["u"]):
                if "n" in f:
                    it["n"] = f["n"]
                if "sz" in f:
                    it["sz"] = f["sz"]
                if f.get("sub") or f.get("cs"):
                    types(it, list(f.get("sub") or f["cs"]))
        if k == "d-holystone":
            it["n"] = re.sub(r"DPLUS$", "D Plus", re.sub(r",.*$", "", it["n"]).split(" Real ")[0].split(" No Phone")[0].replace(" T60A SATURN", ""))
        it["x"] = tidy_text(it.get("x"))
        cu, co = canon(it["u"]), core(it["n"], names.get(k, ""))
        if cu in urls or co in cores.setdefault(k, set()):
            dropped += 1
            continue
        urls.add(cu); cores[k].add(co)
        out.append(it)
    print(f"{mode}: {dropped} pages dropped by the cleaning rules, {len(out)} left")
    return out
