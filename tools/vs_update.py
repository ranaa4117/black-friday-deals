#!/usr/bin/env python3
"""Victoria's Secret (official US site only, Victoria's Secret-branded items only) → self-portrait/vs.json

Sections:  pajamas · robes · vsbags  = a FIXED list chosen by the owner (exact official names)
           slippers                  = every Victoria's Secret slipper that is discounted right now (found automatically)

Every product is read from its own official product page (the data the page itself shows: prices per colour and size,
colours, sizes, gallery, description, fabric). Pajama/robe photos: product-only views (no models), plus the gallery's
final fabric/feature image when there is one.

Rules: never invent anything; a discount ends only after 3 reads in a row confirm it; a failed read never ends a
discount (product kept at its last verified data, marked unverified); a product is deleted only when its official page
is confirmed gone 3 times over 24 hours. Every change is recorded in changes.json.
"""
import asyncio
import collections
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sp_update as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "self-portrait")
OUT = os.path.join(ROOT, "vs.json")
SITE = "https://www.victoriassecret.com"
IMG = SITE + "/p/760x1013/{}.jpg"
FIXED = [  # (official product id, catalog, section, exact official name)
    ("5000000360", "sleepwear-and-lingerie-catalog", "pajamas", "CozyFlannel™ Cotton Long Pajama Set"),
    ("5000007337", "sleepwear-and-lingerie-catalog", "pajamas", "SoSoft™ Modal Long Pajama Set"),
    ("5000000279", "sleepwear-and-lingerie-catalog", "pajamas", "Signature Satin Long Pajama Set"),
    ("5000008347", "sleepwear-and-lingerie-catalog", "robes", "Cozy Plush Robe"),
    ("5000012041", "sleepwear-and-lingerie-catalog", "robes", "CozyFlannel™ Cotton Reversible Faux Fur-Lined Robe"),
    ("5000007992", "accessories-catalog", "vsbags", "4-Piece Makeup Bag"),
    ("5000008768", "accessories-catalog", "vsbags", "2-Piece Makeup Bag"),
    ("5000011697", "accessories-catalog", "vsbags", "4-Piece Nested Beauty Case Set"),
    # Gift Sets — مجموعات الهدايا (owner, 9 Dec 2026): lip gloss gift sets, one product per complete set
    ("1128620100", "beauty-catalog", "vsgifts", "5-Piece Mistle Glow Gloss Gift Set ft. Exclusive Holiday Flavors"),
    ("1128590000", "beauty-catalog", "vsgifts", "8 Days of Flavor Gloss Gift Set ft. Bestselling, Fan-Favorite Shades"),
    ("1128792100", "beauty-catalog", "vsgifts", "5-Piece Ultimate Lip Gift Set ft. Top Shades of Gloss, Glow Oil, & Plumper"),
    ("1128987800", "beauty-catalog", "vsgifts", "3-Piece Gloss the Halls Gift Set ft. Mini Holiday Exclusives"),
    ("1129294200", "beauty-catalog", "vsgifts", "KISS KIT 4-Piece Lip Care Gift Set"),
    ("1128911000", "beauty-catalog", "vsgifts", "Lil Lippies Holiday Exclusive Gummy Lip Gloss Gift Set"),
]
# Gift sets: the count shown to customers and the owner's markup (20 SAR per lip piece; "size" = extra SAR added only when
# a set's size/weight needs more than that). "gloss" is set only when the official page confirms every piece is a gloss;
# "review" is an admin-only note (simple Arabic) for anything that could not be confirmed. Owner approved all prices 9 Dec.
GIFTS = {
    "1128620100": {"pieces": 5, "gloss": 5, "size": 0},
    "1128590000": {"pieces": 8, "gloss": 8, "size": 0},
    "1128792100": {"pieces": 5, "gloss": None, "size": 0},
    "1128987800": {"pieces": 3, "gloss": 3, "size": 0},
    "1129294200": {"pieces": 4, "gloss": None, "size": 0},
    "1128911000": {"pieces": 3, "gloss": 3, "size": 0},
}
SLIPPERS_PAGE = SITE + "/us/vs/sleepwear/slippers"
GAL = {}
NO_MODEL = {"offModelFront", "offModelBack", "offModelSide", "digitalOffModelFront", "digitalOffModelBack", "detail", "flat", "flatFront", "flatBack"}


def now():
    return U.now_iso()


LAST_DEAL = {}


def page_data(html):
    LAST_DEAL.clear()
    m = re.search(r'<script id="clientProps" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        return None
    d = json.loads(m.group(1))
    stack = [d]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if "productData" in o and isinstance(o["productData"], dict):
                # the product's own deal line (e.g. "Today Only! Buy One, Get One Free PJs") and the day it is for
                if o.get("dealPrice"):
                    LAST_DEAL.update(text=re.sub(r"\s+", " ", str(o["dealPrice"])).strip(), date=o.get("date") or {})
                return o["productData"]
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return None


class SoldOut(Exception):
    """The store's own product data says the whole product is out of stock (no colour or size can be bought)."""


def api_sold_out(url, html):
    """The product page itself loads its data from the store's product API (endpoint 'productPageInstance').
    When the page arrives without product data ("Buy undefined"), ask that same official API. Returns True only
    when the API answers for this exact product id with isOutOfStock = true and no colours/sizes left."""
    pid = re.search(r"/(\d{8,})(?:[?#]|$)", url)
    if not pid:
        return False
    pid = pid.group(1)
    m = re.search(r'"key":"productPageInstance".*?"version":"(v\d+)","path":"(page/' + pid + r'[^"]*)"', html or "")
    path = (m.group(1) + "/" + m.group(2).replace("\\u0026", "&")) if m else f"v37/page/{pid}?isWishlistEnabled=true"
    try:
        d = json.loads(U.fetch("https://api.victoriassecret.com/products/" + path
                               + ("&" if "?" in path else "?") + "activeCountry=US&brand=vs&platform=web&isDomestic=true"))
    except Exception as e:  # noqa: BLE001
        print("   product API unreadable:", pid, e)
        return False
    pr = (d or {}).get("product") or {}
    sel = pr.get("selectors") or {}
    empty = not (sel.get("choice") or []) and not ((sel.get("size1") or {}).get("items") or [])
    return str(pr.get("id")) == pid and pr.get("isOutOfStock") is True and empty


def api_stock(url):
    """The store's own product API answer for this exact id: {"out": True/False/None, "note": short text}."""
    pid = re.search(r"/(\d{8,})(?:[?#]|$)", url)
    if not pid:
        return {"out": None, "note": "no id"}
    pid = pid.group(1)
    try:
        d = json.loads(U.fetch("https://api.victoriassecret.com/products/v37/page/" + pid
                               + "?isWishlistEnabled=true&activeCountry=US&brand=vs&platform=web&isDomestic=true"))
    except Exception as e:  # noqa: BLE001
        return {"out": None, "note": "unreadable (%s)" % str(e)[:60]}
    pr = (d or {}).get("product") or {}
    if str(pr.get("id")) != pid:
        return {"out": None, "note": "answered for another id"}
    sel = pr.get("selectors") or {}
    sizes = (sel.get("size1") or {}).get("items") or []
    avail = [x for x in sizes if isinstance(x, dict) and x.get("isAvailable") is True]
    oos = pr.get("isOutOfStock")
    note = "isOutOfStock=%s, choices %d, sizes %d, available sizes %d" % (oos, len(sel.get("choice") or []), len(sizes), len(avail))
    if os.environ.get("VS_API_DUMP") == "1":   # what the store's API says about each size (for tracing the cause)
        note += "; size items: " + json.dumps([{k: v for k, v in x.items() if not isinstance(v, (dict, list))} for x in sizes if isinstance(x, dict)], ensure_ascii=False)[:400]
        note += "; product keys: " + json.dumps({k: v for k, v in pr.items() if re.search(r"stock|avail|sold|price|status", k, re.I) and not isinstance(v, (dict, list))}, ensure_ascii=False)[:300]
    return {"out": True if (oos is True and not avail) else (False if oos is False else None), "note": note,
            "allSizesOff": bool(sizes) and not avail}


def read_page(url, tries=3):
    """The product's own official page. Returns productData, raises U.Gone on 404/410, SoldOut when the store's
    own product data says nothing can be bought, RuntimeError when unreadable."""
    last, last_html = None, ""
    for i in range(tries):
        try:
            h = U.fetch(url + ("&" if "?" in url else "?") + "_rc=%d" % time.time(), accept="text/html")
        except U.urllib.error.HTTPError as e:
            if e.code in (404, 410):
                raise U.Gone() from e
            last = e
            time.sleep(5 * (i + 1))
            continue
        pd = page_data(h)
        if pd:
            return pd
        last_html = h
        t = re.search(r"<title[^>]*>(.*?)</title>", h or "", re.S | re.I)
        last = RuntimeError("page did not include its product data (%d bytes, title: %s)"
                            % (len(h or ""), (t.group(1).strip()[:60] if t else "-")))
        time.sleep(8 * (i + 1))
    # The plain request sometimes gets a page without the product data (a busy/cached or protection page).
    # Second safe way: open the same official page in a real browser, as a shopper does, and read the same data.
    try:
        pd = asyncio.run(browser_page_data(url))
        if pd:
            print("   read in a real browser:", url)
            return pd
    except Exception as e:  # noqa: BLE001
        print("   browser read failed:", url, e)
    # Third safe way: the same official product data the page asks for. An empty page together with the store's
    # own "isOutOfStock" answer means the product is completely sold out (kept on the site as unavailable).
    if last_html and api_sold_out(url, last_html):
        raise SoldOut("the store's own product data says it is sold out in every colour and size")
    raise RuntimeError(str(last))


async def browser_stock(url):
    """Open the official page in a real browser and read what the shopper sees on the buy button.
    out=True only when the page itself shows a sold-out message and no enabled Add to Bag button."""
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        try:
            pg = await b.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
            r = await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
            if r is None or r.status != 200:
                return {"out": None, "note": "page status %s" % (r.status if r else "-")}
            await pg.wait_for_timeout(8000)
            txt = await pg.inner_text("body")
            btns = await pg.eval_on_selector_all("button", "e => e.map(x => [x.innerText.trim().slice(0,40), x.disabled || x.getAttribute('aria-disabled') === 'true'])")
            sold = re.findall(r"(?i)\b(sold out|out of stock|no longer available|notify me[^\n]{0,30}|currently unavailable)", txt)
            add = [t for t, d in btns if re.search(r"(?i)add to bag", t)]
            add_on = [t for t, d in btns if re.search(r"(?i)add to bag", t) and not d]
            note = "sold-out text %s, Add to Bag buttons %d (enabled %d)" % (sorted({x.lower() for x in sold})[:3], len(add), len(add_on))
            if os.environ.get("VS_API_DUMP") == "1":
                note += "; title %s; buttons %s; text %s" % ((await pg.title())[:60], json.dumps([t for t, d in btns if t][:12], ensure_ascii=False)[:300],
                                                     re.sub(r"\s+", " ", await pg.evaluate("(() => { let h = document.querySelector('h1'); if (!h) return ''; let e = h; for (let i = 0; i < 6 && e.parentElement && e.innerText.length < 400; i++) e = e.parentElement; return e.innerText; })()"))[:600])
            return {"out": True if (sold and not add_on) else None, "note": note, "addOn": len(add_on)}
        finally:
            await b.close()


async def browser_page_data(url):
    """The official product page opened in a real browser; returns the same productData the page itself carries."""
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        try:
            pg = await b.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
            r = await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
            if r is not None and r.status in (404, 410):
                return None   # gone is decided only by the plain request rule (3 checks over 24 h), never here
            for _ in range(6):
                txt = await pg.evaluate("(document.getElementById('clientProps')||{}).textContent || ''")
                if txt:
                    pd = page_data('<script id="clientProps" type="application/json">' + txt + '</script>')
                    if pd:
                        return pd
                await pg.wait_for_timeout(3000)
            return None
        finally:
            await b.close()


def size_label(k, s):
    a, b = s.get("size1") or "", s.get("size2") or ""
    if b and b not in ("Regular",) and not a.endswith(b):
        return f"{a} / {b}".strip(" /")
    if b == "Regular":
        return f"{a} / Regular"
    return a or k


# Victoria's Secret's own fabric/feature cards (the "about the fabric" picture at the end of a gallery). Shared campaign
# banners such as "There's no fabric like cotton" are NOT fabric information and are never used.
FABRIC_CARDS = {"png/zz/26/11/09/23/112716047XKK_alt2",   # Signature Satin: soft & sleek, luxurious, smooth glossy shine, relaxed fit
                "png/zz/26/11/09/23/112534037USV_alt",    # CozyFlannel: ultra-soft, cozy, lightweight, brushed fabric
                "png/zz/26/11/09/23/1125072098S4_alt"}    # SoSoft Modal: ultra-soft, 4-way stretch, breathable, helps keep you cool


def product_only(img):
    """Victoria's Secret names its pictures by what they show: _OF_ = off figure (the product alone), _OM_ = on a model."""
    return "_OF_" in img or "_DOF" in img


def gallery(images, section):
    """Pajamas/robes: product-only pictures (no models) + the fabric card at the end when the gallery has one.
    Slippers: product-only when there are any. Bags: every picture (they are product shots)."""
    names = [n for n in (str(i.get("image") or "").strip() for i in images) if n]   # an entry with no picture name is skipped (it made a broken ".../760x1013/.jpg" link)
    if section in ("pajamas", "robes"):
        rank = lambda n: 0 if "_OF_F" in n else 1 if "_OF_B" in n else 2
        prod = sorted([n for n in names if product_only(n)], key=rank)   # whole product first, then back, then close-ups
        return prod + [n for n in names if n in FABRIC_CARDS] if prod else []
    if section in ("slippers", "vsscarves"):
        prod = [n for n in names if product_only(n)]
        return prod or names
    return names   # bags and gift sets: every official picture, in the store's own order


SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XS/S", "M/L", "XL/XXL", "One Size", "O/S"]
LEN_ORDER = ["Short", "Regular", "Long"]


def gallery_for(images, section):
    """Product-only pictures first (no models); a colour with no product-only picture keeps its official pictures."""
    g = gallery(images, section)
    if g:
        return g
    names = [n for n in (str(i.get("image") or "").strip() for i in images) if n and "_alt" not in n]
    return names


PROMOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vs_promos.json")
DEALS = {}   # product id -> the product's own deal line read this run


def us_today():
    from zoneinfo import ZoneInfo
    import datetime as _dt
    return _dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def deal_day(d):
    try:
        return "%04d-%02d-%02d" % (int(d["year"]), int(d["month"]), int(d["day"]))
    except Exception:  # noqa: BLE001
        return ""


def pajama_promo(pid):
    """Pajamas only. The official "Buy One, Get One Free" pajama offer counts only when the product's OWN official
    data shows it for TODAY (US Eastern). The free set is the second of two sets of the same price, so each set costs
    half. The $N off $M reward card (tools/vs_promos.json, confirmed by the owner from her own Victoria's Secret bag)
    is added only while the official pajama offer is on, only until its end date, and only when the two sets after
    the free one still reach $M. Returns None when nothing applies."""
    d = DEALS.get(pid) or {}
    if not re.search(r"(?i)buy\s*(one|1)\s*,?\s*get\s*(one|1)\s*free", d.get("text", "")):
        return None
    day = deal_day(d.get("date") or {})
    if day != us_today():
        return None
    cfg = promo_cfg()
    end = promo_end(day, cfg)
    if utc_now_iso() >= end:
        return None
    rw = cfg.get("reward") or {}
    rw_on = bool(rw.get("on")) and us_today() <= str(rw.get("until") or "")
    return {"type": "bogo", "text": d["text"], "date": day, "end": end,
            "reward": {"off": float(rw["off"]), "min": float(rw["min"]), "until": rw["until"]} if rw_on else None}


def promo_cfg():
    try:
        return json.load(open(PROMOS, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def utc_now_iso():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def promo_end(day, cfg):
    """When the promotion stops: the end of the store's own offer day (US Eastern) or the owner's hard deadline,
    whichever comes first (UTC ISO)."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    y, m, d = map(int, day.split("-"))
    store_end = (_dt.datetime(y, m, d, tzinfo=ZoneInfo("America/New_York")) + _dt.timedelta(days=1)).astimezone(_dt.timezone.utc)
    end = store_end.strftime("%Y-%m-%dT%H:%M:%SZ")
    hard = str(cfg.get("hardEnd") or "")
    return min(end, hard) if hard else end


def promo_over(p):
    m = (p or {}).get("promo") or {}
    return bool(m) and (utc_now_iso() >= str(m.get("end") or m.get("date", "") + "T99") or (m.get("date") or "9999") < us_today())


def drop_promo(p):
    """The temporary pajama promotion is over: every size that had it goes back to its own verified regular
    price (the original price read from the store); sizes, colours, photos and availability stay exactly as they were.
    Prices the store itself had marked down are untouched."""
    p = json.loads(json.dumps(p))
    for v in p.get("variants", []):
        for r in v.get("sizes", []):
            if r.pop("pr", None):
                r["p"] = r["c"]
        rows = [r for r in v.get("sizes", []) if r["a"]] or v.get("sizes", [])
        if rows:
            (vo, vp) = collections.Counter((r["c"], r["p"]) for r in rows).most_common(1)[0][0]
            v.update(price=vp, compare=vo, discPct=round((1 - vp / vo) * 100) if vo and vp < vo else 0)
    vv = p.get("variants", [])
    t = collections.Counter((v["compare"], v["price"]) for v in vv if v.get("a")) or collections.Counter((v["compare"], v["price"]) for v in vv)
    if t:
        (o, s_) = t.most_common(1)[0][0]
        p.update(price=s_, compare=o, discPct=round((1 - s_ / o) * 100) if o and s_ < o else 0)
    p["promoStatus"] = "active" if p.get("discPct") else "none"
    p["promo"] = None
    p["promoEndedAt"] = utc_now_iso()
    p.pop("discMiss", None)
    return p


def stock_msgs(o, n):
    """Plain notes for colours / sizes / lengths that appeared, disappeared, sold out or came back."""
    def inv(p):
        return {(v["color"], r["s"], r.get("l", "")): r["a"] for v in p.get("variants", []) for r in v.get("sizes", [])}
    a, b = inv(o), inv(n)
    oc, nc = {v["color"] for v in o.get("variants", [])}, {v["color"] for v in n.get("variants", [])}
    out = [f"New colour: {c}" for c in sorted(nc - oc)] + [f"Colour no longer offered: {c}" for c in sorted(oc - nc)]
    for k in sorted(set(a) & set(b)):
        if a[k] != b[k] and k[0] in oc & nc:
            out.append(f"{k[0]} {k[1]}{' ' + k[2] if k[2] else ''} {'back in stock' if b[k] else 'sold out'}")
    return out[:40]


def log_pajama_check(ts, out, errors, items):
    """Admin history: while the temporary pajama promotion window is open (until the owner's hard deadline + 1 h),
    every check of the pajamas is recorded, even when nothing changed."""
    import datetime as _dt
    hard = str(promo_cfg().get("hardEnd") or "")
    if not hard:
        return
    stop = (_dt.datetime.strptime(hard, "%Y-%m-%dT%H:%M:%SZ") + _dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if utc_now_iso() > stop:
        return
    pj = [p for p in out if p.get("cat") == "pajamas"]
    lines = []
    for p in pj:
        av = sum(1 for v in p.get("variants", []) for r in v.get("sizes", []) if r["a"])
        tot = sum(len(v.get("sizes", [])) for v in p.get("variants", []))
        cols = sum(1 for v in p.get("variants", []) if v.get("a"))
        state = "لم تُقرأ هذه المرة — بقيت آخر بيانات مؤكدة" if p.get("verifyFail") == ts else "تمت القراءة"
        pr = "العرض فعّال" if p.get("promo") else "بدون عرض مؤقت"
        lines.append(f"{p['title']}: ${p['compare']} → ${p['price']} (−{p.get('discPct') or 0}%) · {pr} · ألوان متوفرة {cols} · مقاسات متوفرة {av} من {tot} · {state}")
    changed = sum(1 for i in items if (i.get("h") or "").startswith("vs-") and any(x.get("cat") == "pajamas" and x["handle"] == i.get("h") for x in pj))
    try:
        runs = json.load(open(U.CHANGES, encoding="utf-8")).get("runs", [])
    except Exception:  # noqa: BLE001
        runs = []
    runs.insert(0, {"at": ts, "src": "vs", "ok": not errors, "items": [],
                    "title": "فحص بجامات Victoria's Secret (مراقبة العرض المؤقت حتى الجمعة ٤ ديسمبر ١١:٠٠ ص بتوقيت السعودية) — "
                             + (f"{changed} قطعة تغيّرت" if changed else "لا تغييرات") + "\n" + "\n".join(lines)})
    U._dump(U.CHANGES, {"runs": runs})


def promo_price(c, promo):
    """Per-set price of two same-price sets bought together under the official offer (+ the reward card)."""
    from decimal import Decimal, ROUND_HALF_UP
    pay = Decimal(str(c))                       # two sets, one free
    r = promo.get("reward")
    if r and pay >= Decimal(str(r["min"])):
        pay -= Decimal(str(r["off"]))
    return float((pay / 2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def build(pid, catalog, section, name, pd):
    """One site product = one official style; every official colour is its own variant with its own pictures,
    price (per size and length when they differ), sizes, lengths and availability — nothing copied between colours."""
    for gid, g in pd.items():
        g.setdefault("genericId", gid)
    groups = [g for g in pd.values() if (g.get("shortDescription") or "").strip() == name] or \
             [g for g in pd.values() if (g.get("shortDescription") or "").strip().lower() == name.lower()]
    if not groups and section == "vsgifts" and len(pd) == 1:
        groups = list(pd.values())   # a gift set's own page carries only that set (its name may differ in punctuation)
    if not groups:
        return None, "the page does not show a product called «%s»" % name
    url = f"{SITE}/us/vs/{catalog}/{pid}"
    promo = pajama_promo(pid) if section == "pajamas" else None
    promo_rows = 0
    variants, seen = [], set()
    for g in groups:
        for code, c in (g.get("choices") or {}).items():
            sizes = c.get("availableSizes") or {}
            if not sizes:
                continue
            rows = []
            for k, sz in sizes.items():
                o = sz.get("originalPriceNumerical")
                p = sz.get("salePriceNumerical") or o
                if not o:
                    continue
                s1 = (sz.get("size1") or k).strip()
                s2 = (sz.get("size2") or "").strip()
                row = {"s": s1, "l": s2 if s2 in LEN_ORDER else "", "a": bool(sz.get("isAvailable")), "p": round(p, 2), "c": round(o, 2)}
                # the official pajama offer applies to full-price sets; a colour the store already marked down keeps its own price
                if promo and abs(row["p"] - row["c"]) < 0.005:
                    row["p"] = promo_price(row["c"], promo)
                    row["pr"] = 1
                    promo_rows += 1
                rows.append(row)
            if not rows:
                continue
            gal = gallery_for(c.get("images") or [], section)
            if not gal:
                continue
            label = (c.get("label") or code).strip()
            if label in seen:
                label = f"{label} ({g.get('label') or code})"
            seen.add(label)
            avail = [r for r in rows if r["a"]] or rows
            (vo, vp) = collections.Counter((r["c"], r["p"]) for r in avail).most_common(1)[0][0]
            rows.sort(key=lambda r: (SIZE_ORDER.index(r["s"]) if r["s"] in SIZE_ORDER else 99, LEN_ORDER.index(r["l"]) if r["l"] in LEN_ORDER else 9))
            variants.append({"color": label, "code": code, "style": g.get("label") or "",
                             "image": IMG.format(gal[0]), "images": [IMG.format(x) for x in gal[:8]],
                             "productOnly": any(product_only(x) for x in gal),
                             "url": f"{url}?genericId={g.get('genericId') or ''}&choice={code}".replace("genericId=&", ""),
                             "a": any(r["a"] for r in rows), "price": vp, "compare": vo,
                             "discPct": round((1 - vp / vo) * 100) if vo and vp < vo else 0, "sizes": rows})
    if not variants:
        # say exactly which part of the page's own data was missing, so a repeat can be traced to its cause
        ch = [c for g in groups for c in (g.get("choices") or {}).values()]
        szs = [sz for c in ch for sz in (c.get("availableSizes") or {}).values()]
        flags = sorted({f"{k}={g.get(k)}" for g in groups for k in g if re.search(r"stock|avail", k, re.I) and not isinstance(g.get(k), (dict, list))})
        return None, ("no colours with a price and pictures on the page (colours %d, with sizes %d, sizes %d, priced %d, "
                      "with pictures %d%s)" % (len(ch), sum(1 for c in ch if c.get("availableSizes")), len(szs),
                                               sum(1 for sz in szs if sz.get("originalPriceNumerical")),
                                               sum(1 for c in ch if gallery_for(c.get("images") or [], section)),
                                               ("; " + ", ".join(flags)[:160]) if flags else ""))
    variants.sort(key=lambda v: (not v["a"], not v["productOnly"]))
    tally = collections.Counter((v["compare"], v["price"]) for v in variants if v["a"]) or collections.Counter((v["compare"], v["price"]) for v in variants)
    (orig, sale) = tally.most_common(1)[0][0]
    g0 = groups[0]
    desc = re.sub(r"<[^>]+>", "\n", g0.get("longDescription") or "")
    desc = re.sub(r"\n\s*\n+", "\n", re.sub(r"&quot;", '"', desc)).strip()
    fab = re.sub(r"<[^>]+>", "\n", g0.get("fabrication") or "")
    fab = re.sub(r"\n\s*\n+", "\n", fab).strip()
    pct = round((1 - sale / orig) * 100) if orig and sale and sale < orig else 0
    first = next(v for v in variants if v["a"]) if any(v["a"] for v in variants) else variants[0]
    size_set = {}
    for v in variants:
        for r in v["sizes"]:
            lab = r["s"] + (" / " + r["l"] if r["l"] else "")
            size_set[lab] = size_set.get(lab, False) or r["a"]
    shoe = {m[0]: f"US {m[1]}–{m[2]}" for m in re.findall(r"\b(XS|S|M|L|XL|XXL)\s*=\s*(?:&nbsp;)?\s*(\d+(?:\.5)?)\s*,\s*(\d+(?:\.5)?)", desc.replace("\u00a0", " "))}
    if promo and promo_rows:
        promo["rows"] = promo_rows
    return {
        "promo": promo if promo and promo_rows else None,
        "handle": "vs-" + pid, "brand": "vs", "src": "vs", "cat": section, "cur": "USD", "title": name, "url": url,
        "shoeSizes": shoe if section == "slippers" else {},
        "image": first["image"], "images": first["images"], "variants": variants, "colors": [v["color"] for v in variants],
        "sizes": [{"s": k, "a": a} for k, a in size_set.items()],
        "price": round(sale, 2), "compare": round(orig, 2), "discPct": pct,
        "promoStatus": "active" if pct else "none", "details": desc[:900], "fabric": fab[:400],
        "status": "ok" if any(v["a"] for v in variants) else "unavailable",
    }, None


async def rendered_cards(url):
    """Open a collection page in a real browser (as a shopper), scroll to the end, and read every product card."""
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        pg = await b.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
        await pg.wait_for_timeout(6000)
        last, same = -1, 0
        for _ in range(40):
            n = await pg.evaluate("document.querySelectorAll('a[href*=catalog]').length")
            same = same + 1 if n == last else 0
            if same >= 3:
                break
            last = n
            await pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await pg.wait_for_timeout(2500)
            for sel in ("button:has-text('Load More')", "button:has-text('Show More')", "button:has-text('View More')"):
                if await pg.locator(sel).count():
                    await pg.locator(sel).first.click()
                    await pg.wait_for_timeout(3000)
        cards = await pg.evaluate("""() => {
          const out = []; const seen = new Set();
          document.querySelectorAll('a[href*="-catalog/"]').forEach(a => {
            const m = a.getAttribute('href').match(/\\/(accessories|sleepwear-and-lingerie|shoes|clothing)-catalog\\/(\\d+)/); if (!m) return;
            let el = a; for (let i = 0; i < 6 && el && !(el.innerText || '').match(/\\$\\d/); i++) el = el.parentElement;
            const t = el ? el.innerText.replace(/\\s+/g, ' ').trim() : '';
            const key = m[2] + '|' + t.slice(0, 80); if (seen.has(key)) return; seen.add(key);
            out.push({ id: m[2], catalog: m[1] + '-catalog', text: t });
          });
          return out;
        }""")
        await b.close()
        return cards


CATALOGS = ("accessories-catalog", "shoes-catalog", "sleepwear-and-lingerie-catalog", "clothing-catalog")
CARD_CATALOG = {}   # product id -> the catalog its card on the official slippers page links to (this run)


def read_any_catalog(pid, catalog):
    """The product's own official page. If the stored catalog address shows an empty page ("Buy undefined"),
    the same product id is tried under the store's other catalogs (the store sometimes re-files a product).
    Returns (productData, catalog). A 404/410 on the stored address is passed on unchanged (removal rule)."""
    first = None
    for cat in [catalog] + [c for c in CATALOGS if c != catalog]:
        try:
            return read_page(f"{SITE}/us/vs/{cat}/{pid}", tries=3 if cat == catalog else 1), cat
        except U.Gone:
            if cat == catalog:
                raise
        except RuntimeError as e:
            first = first or e
            if "product data" not in str(e):
                break
    raise first


def find_slippers():
    """Every product on the official slippers page, checked one by one on its own page: kept when it is a
    Victoria's Secret-branded slipper (not socks, not other brands) with a sale price right now."""
    cards = asyncio.run(rendered_cards(SLIPPERS_PAGE))
    ids = {}
    for c in cards:
        # a slipper may be filed under any of the store's catalogs (e.g. the silk slippers under sleepwear);
        # the name check below still keeps only real slippers
        if c["catalog"] in CATALOGS:
            ids.setdefault(c["id"], c["catalog"])
    CARD_CATALOG.update(ids)
    print("slippers page cards:", sorted({(c["id"], c["catalog"]) for c in cards}))
    found = {}
    for pid, catalog in ids.items():
        try:
            pd = read_page(f"{SITE}/us/vs/{catalog}/{pid}")
        except Exception as e:  # noqa: BLE001
            print("   slipper page unreadable:", pid, e)
            continue
        time.sleep(2)
        names = collections.Counter((g.get("shortDescription") or "").strip() for g in pd.values())
        name = names.most_common(1)[0][0] if names else ""
        fam = {str(g.get(k) or "") for g in pd.values() for k in ("brand", "brandName", "family", "collectionName", "masterStyleBrand") if g.get(k)}
        if os.environ.get("VS_DEBUG") == "1":
            print("   slipper candidate:", pid, name, "| brand fields:", fam)
        if not name or re.search(r"(?i)sock", name) or not re.search(r"(?i)slipper|slide|scuff|mule|bootie", name):
            continue
        if fam and not any("victoria" in x.lower() for x in fam):
            continue
        n, _ = build(pid, catalog, "slippers", name, pd)
        if n and n["discPct"] > 0:
            found[pid] = (catalog, name)
    print(f"slippers page: {len(cards)} cards, {len(ids)} products checked, {len(found)} discounted Victoria's Secret slipper styles")
    return found


# Scarves — سكارفات: every Victoria's Secret-branded scarf on the official US site (found through the store's own
# search and its Cold Weather page), shown ONLY while its final customer price (USD × the site's USD→SAR rate + 200,
# the owner's scarf amount) is strictly below 450 SAR. A scarf over the limit is not shown but stays watched, and comes
# in by itself when its price drops; a scarf is removed only when its official page is gone (404/410, 3 checks / 24 h).
SCARF_PAGES = [SITE + "/us/search?q=scarf", SITE + "/us/search?q=scarves", SITE + "/us/vs/accessories/cold-weather"]
SCARF_ADD, SCARF_LIMIT = 200, 450


def usd_rate():
    try:
        d = json.load(open(os.path.join(os.path.dirname(OUT), "data.json"), encoding="utf-8"))
        return float(((d.get("meta") or {}).get("usdRate") or {}).get("value") or 3.75)
    except Exception:  # noqa: BLE001
        return 3.75


def scarf_sar(usd):
    return round(usd * usd_rate() + SCARF_ADD)


def is_scarf(name):
    n = name or ""
    return bool(re.search(r"(?i)\bscarf|\bscarves", n)) and not re.search(r"(?i)charm|keychain|key chain|\btop\b|halter|\bbag\b|dress|beanie|\bhat\b|glove", n)


def find_scarves():
    ids = {}
    for page in SCARF_PAGES:
        try:
            for c in asyncio.run(rendered_cards(page)):
                if c["catalog"] in CATALOGS:
                    ids.setdefault(c["id"], c["catalog"])
        except Exception as e:  # noqa: BLE001
            print("   scarves page unreadable:", page, e)
    CARD_CATALOG.update(ids)
    found = {}
    for pid, catalog in ids.items():
        try:
            pd = read_page(f"{SITE}/us/vs/{catalog}/{pid}")
        except Exception as e:  # noqa: BLE001
            continue
        time.sleep(1.5)
        names = collections.Counter((g.get("shortDescription") or "").strip() for g in pd.values())
        name = names.most_common(1)[0][0] if names else ""
        fam = {str(g.get(k) or "") for g in pd.values() for k in ("brand", "brandName", "family", "collectionName", "masterStyleBrand") if g.get(k)}
        if not is_scarf(name):
            continue
        if fam and not any("victoria" in x.lower() for x in fam):   # PINK, UGG and other brands sold there are not added
            continue
        found[pid] = (catalog, name)
    print(f"scarves: {len(ids)} products on the search / cold-weather pages, {len(found)} Victoria's Secret scarves")
    return found


def scarf_limit(n):
    """Keep only the colours / sizes whose final customer price is strictly below 450 SAR; None when nothing is."""
    vv = []
    for v in n.get("variants", []):
        rows = [r for r in v.get("sizes", []) if scarf_sar(r["p"]) < SCARF_LIMIT]
        if rows:
            vr = [r for r in rows if r["a"]] or rows
            (vo, vp) = collections.Counter((r["c"], r["p"]) for r in vr).most_common(1)[0][0]
            vv.append(dict(v, sizes=rows, price=vp, compare=vo, discPct=round((1 - vp / vo) * 100) if vp < vo else 0))
    if not vv:
        return None
    t = collections.Counter((v["compare"], v["price"]) for v in vv if v.get("a")) or collections.Counter((v["compare"], v["price"]) for v in vv)
    (o, pr) = t.most_common(1)[0][0]
    n = dict(n, variants=vv, price=pr, compare=o, discPct=round((1 - pr / o) * 100) if pr < o else 0,
             colors=[v["color"] for v in vv], image=vv[0].get("image") or n.get("image"))
    n["promoStatus"] = "active" if n["discPct"] else "none"
    return n


def decide(n, o, ts):
    """Same discount rule as the other brands: ends only on the 3rd read in a row without it; comes back at once."""
    had = o.get("discPct") or 0
    op = o.get("promo") or {}
    if had and op and not n.get("promo"):
        # the store's own offer was for a day that is over: back to the official price now
        n.update(promoStatus="expired", promoEndedAt=ts)
        n.pop("discMiss", None)
        return n
    if n.get("discPct"):
        n.pop("discMiss", None)
        return n
    if had:
        miss = o.get("discMiss", 0) + 1
        if miss < 3:
            n.update(price=o["price"], compare=o["compare"], discPct=had, discMiss=miss, promoStatus="unverified")
            return n
        n.update(promoStatus="expired", promoEndedAt=ts)
    return n


def main():
    ts = now()
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        prev = {"products": [], "meta": {}}
    if U.age_s((prev.get("meta") or {}).get("updatedAt", "")) < 25 * 60 and os.environ.get("VS_FORCE") != "1" and not os.path.exists("/tmp/vs_force"):
        print("vs: checked less than 25 minutes ago — skipped")
        return
    old = {p["handle"]: p for p in prev.get("products", [])}
    ar = (prev.get("meta") or {}).get("ar", {})
    meta = {"updatedAt": ts, "ar": ar, "errors": [], "slipperIds": (prev.get("meta") or {}).get("slipperIds", []),
            "scarfIds": (prev.get("meta") or {}).get("scarfIds", []), "scarvesHidden": []}
    targets = list(FIXED)
    try:   # products the owner added by their official link (Admin → Settings → Add Products by URL)
        for pid, catalog, section, name in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vs_added.json"), encoding="utf-8")):
            if not any(t[0] == pid for t in targets):
                targets.append((pid, catalog, section, name))
    except FileNotFoundError:
        pass
    try:
        sl = find_slippers()
        meta["slippersReadAt"] = ts
        ids = set(meta["slipperIds"]) | set(sl)
        meta["slipperIds"] = sorted(ids)
        for pid in sorted(ids):
            cat, nm = sl.get(pid) or (CARD_CATALOG.get(pid) or old.get("vs-" + pid, {}).get("catalog") or "accessories-catalog", old.get("vs-" + pid, {}).get("title"))
            if nm:
                targets.append((pid, cat, "slippers", nm))
    except Exception as e:  # noqa: BLE001
        meta["errors"].append(f"slippers page: {e}")
        for pid in meta["slipperIds"]:
            p = old.get("vs-" + pid)
            if p:
                targets.append((pid, p.get("catalog", "accessories-catalog"), "slippers", p["title"]))
    try:
        sc = find_scarves()
        meta["scarvesReadAt"] = ts
        meta["scarfIds"] = sorted(set(meta["scarfIds"]) | set(sc))
        for pid in meta["scarfIds"]:
            cat, nm = sc.get(pid) or (old.get("vs-" + pid, {}).get("catalog") or CARD_CATALOG.get(pid) or "accessories-catalog", old.get("vs-" + pid, {}).get("title"))
            if nm:
                targets.append((pid, cat, "vsscarves", nm))
    except Exception as e:  # noqa: BLE001
        meta["errors"].append(f"scarves pages: {e}")
        for pid in meta["scarfIds"]:
            p = old.get("vs-" + pid)
            if p:
                targets.append((pid, p.get("catalog", "accessories-catalog"), "vsscarves", p["title"]))
    hidden = set()
    out, items, deleted = [], [], []
    for pid, catalog, section, name in targets:
        h = "vs-" + pid
        o = old.get(h)
        try:
            if section in ("slippers", "vsscarves"):
                pd, catalog = read_any_catalog(pid, catalog)
            else:
                pd = read_page(f"{SITE}/us/vs/{catalog}/{pid}")
            DEALS[pid] = dict(LAST_DEAL)
            n, why = build(pid, catalog, section, name, pd)
            if os.environ.get("VS_DEBUG") == "1":
                GAL[h] = [{"g": g.get("label"), "choice": code, "color": c.get("label"), "images": c.get("images")}
                          for g in pd.values() if (g.get("shortDescription") or "").strip() == name for code, c in (g.get("choices") or {}).items()]
            if not n and "no colours with a price" in why and ", sizes 0," in why:
                # The page shows the product but no size can be bought. Ask the store's own product API (same data the
                # page loads): when it answers isOutOfStock = true for this exact id, the product is sold out — kept on
                # the site with its last confirmed prices, never deleted and its discount never ended.
                st = api_stock(f"{SITE}/us/vs/{catalog}/{pid}")
                if st.get("out") is True:
                    raise SoldOut("page shows no sizes and the store's product API says isOutOfStock")
                why += "; product API: " + st.get("note", "-")
                try:   # the same official page opened in a real browser, as a shopper sees it
                    bs = asyncio.run(browser_stock(f"{SITE}/us/vs/{catalog}/{pid}"))
                except Exception as e:  # noqa: BLE001
                    bs = {"out": None, "note": "browser failed (%s)" % str(e)[:60]}
                if bs.get("out") is True:
                    raise SoldOut("page shows no sizes and the official page says: " + bs.get("note", ""))
                if st.get("allSizesOff") and bs.get("addOn") == 0:
                    # Three official views agree nothing can be bought: the page lists no size, the store's own product
                    # API marks every size as not available, and the live page has no usable Add to Bag button.
                    # Shown as sold out (kept, last confirmed price, discount not ended) instead of as buyable.
                    raise SoldOut("page shows no sizes, the store's product API marks every size unavailable ("
                                  + st.get("note", "") + ") and the live page has no Add to Bag button")
                why += "; browser: " + bs.get("note", "-")
            if not n:
                raise RuntimeError(why)
            if section == "vsscarves":
                lim = scarf_limit(n)
                if not lim:   # final price 450 SAR or more: not shown (still watched; comes in when the price drops)
                    meta["scarvesHidden"].append({"pid": pid, "title": name, "usd": n["price"], "sar": scarf_sar(n["price"])})
                    hidden.add(h)
                    if o:
                        items.append(U.change_item(o, [f"Hidden: final price {scarf_sar(n['price'])} SAR is not below 450 SAR"], o))
                    print("  scarf over the 450 SAR limit:", name, n["price"], scarf_sar(n["price"]))
                    continue
                n = lim
        except U.Gone:
            if o:
                checks = [t for t in o.get("goneChecks", []) if t] + [ts]
                if U.removal_confirmed(checks):
                    deleted.append(o)
                    it = U.change_item(o, ["Permanently removed by the store"], o)
                    it.update(removed=True, url=o.get("url", ""), n={})
                    items.append(it)
                    continue
                out.append(dict(o, status="unavailable", goneChecks=checks))
            print("  not found:", pid, name)
            continue
        except SoldOut as e:
            # Sold out is never a removal and never ends a discount: keep the record and its last confirmed prices,
            # mark every colour and size as not available (status "unavailable" = how a fully sold-out product shows).
            print("  sold out:", pid, name, e)
            if o:
                n = drop_promo(o) if promo_over(o) else json.loads(json.dumps(o))
                for v in n.get("variants", []):
                    v["a"] = False
                    for r in v.get("sizes", []):
                        r["a"] = False
                for r in n.get("sizes", []):
                    r["a"] = False
                n.update(status="unavailable", soldOutAt=o.get("soldOutAt") or ts, checkedAt=ts)
                n.pop("verifyFail", None)
                if n.get("discPct"):
                    n["promoStatus"] = "unverified"   # price can't be read while sold out; discount is not ended
                if o.get("status") != "unavailable":
                    n["lastChanged"], n["changes"] = ts, ["Sold out at the store (all colours and sizes)"]
                    items.append(U.change_item(n, n["changes"], o))
                out.append(n)
            continue
        except Exception as e:  # noqa: BLE001
            meta["errors"].append(f"{name}: {e}")
            print("  could not read:", pid, name, e)
            if o:
                if promo_over(o):
                    o = drop_promo(o)
                    items.append(U.change_item(o, ["Temporary pajama promotion ended — back to the regular price (page not readable this time; sizes kept as last verified)"], old.get(h)))
                out.append(dict(o, promoStatus="unverified" if o.get("discPct") else o.get("promoStatus", "none"), verifyFail=ts))
            continue
        time.sleep(2)
        n["catalog"] = catalog
        if section == "vsgifts" and pid in GIFTS:
            g = GIFTS[pid]
            n.update(pieces=g["pieces"], gloss=g["gloss"], giftAdd=g["pieces"] * 20 + g["size"], review=g.get("review", ""))
        n["checkedAt"] = ts
        n["firstSeen"] = (o or {}).get("firstSeen", ts)
        if o:
            decide(n, o, ts)
            msgs = []
            if abs((o.get("price") or 0) - n["price"]) > 0.001:
                msgs.append(f"Sale price ${o.get('price')} → ${n['price']}")
            if abs((o.get("compare") or 0) - n["compare"]) > 0.001:
                msgs.append(f"Original price ${o.get('compare')} → ${n['compare']}")
            if (o.get("discPct") or 0) != (n.get("discPct") or 0):
                msgs.append(f"Discount {o.get('discPct') or 0}% → {n.get('discPct') or 0}%")
            if o.get("status") != n.get("status"):
                msgs.append("No longer sold by the store" if n["status"] == "unavailable" else "Available again")
            if section == "pajamas":
                msgs += stock_msgs(o, n)
            if msgs:
                n["lastChanged"], n["changes"] = ts, msgs
                items.append(U.change_item(n, msgs, o))
            else:
                n["lastChanged"], n["changes"] = o.get("lastChanged", ts), o.get("changes", [])
        else:
            first = "Newly added: Victoria's Secret scarf under 450 SAR" if section == "vsscarves" else "Newly added: Victoria's Secret gift set" if section == "vsgifts" else "Newly discovered on sale"
            n["lastChanged"], n["changes"] = ts, [first]
            items.append(U.change_item(n, [first]))
        n["arDesc"] = ar.get(h, "")
        out.append(n)
        print(f"  {section:8} {name} | ${n['compare']} → ${n['price']} ({n['discPct']}%) | colours {len(n['colors'])} | sizes {len(n['sizes'])} | {n['status']}")
    # keep anything previously listed that this run did not reach (never dropped silently)
    seen = {p["handle"] for p in out} | {p["handle"] for p in deleted} | hidden
    for h, o in old.items():
        if h not in seen:
            out.append(drop_promo(o) if promo_over(o) else o)
    meta["counts"] = dict(collections.Counter(p["cat"] for p in out))
    log_pajama_check(ts, out, meta["errors"], items)
    json.dump({"meta": meta, "products": out}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    if items or meta["errors"]:
        U.save_changes(ts, [dict(i, b="vs") for i in items], meta["errors"][:3] or None)
    print("vs:", meta["counts"], "errors:", meta["errors"])
    if os.environ.get("VS_DEBUG") == "1":   # save each product's chosen pictures for a visual check
        os.makedirs("/tmp/vs/img", exist_ok=True)
        json.dump(GAL, open("/tmp/vs/gallery.json", "w"), indent=1)
        for p in out:
            ch = (GAL.get(p["handle"]) or [{}])
            for j, chx in enumerate(ch[:2]):
                for img in chx.get("images") or []:
                    u = IMG.format(img["image"])
                    try:
                        req = U.urllib.request.Request(u, headers={"User-Agent": U.UA})
                        with U.urllib.request.urlopen(req, timeout=30) as r:
                            open(f"/tmp/vs/img/{p['handle']}_{j}_{img['type']}.jpg", "wb").write(r.read())
                    except Exception as e:  # noqa: BLE001
                        print("img fail", u, e)
        for p in []:
            for i, u in enumerate([]):
                try:
                    req = U.urllib.request.Request(u, headers={"User-Agent": U.UA})
                    with U.urllib.request.urlopen(req, timeout=30) as r:
                        open(f"/tmp/vs/img/{p['handle']}_{i}.jpg", "wb").write(r.read())
                except Exception as e:  # noqa: BLE001
                    print("img fail", u, e)


if __name__ == "__main__":
    main()
