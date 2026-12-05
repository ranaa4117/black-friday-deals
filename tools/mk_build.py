#!/usr/bin/env python3
"""Build self-portrait/makeup.json for the Makeup section from:
  - Sephora USA snapshots (read by the Claude browser on the owner's computer, stored in Supabase)
  - mk_brands.json (official brand stores)
Nothing is invented: every product, price, code, condition and date comes from those official pages.
Old snapshots are kept and flagged for re-check; today-only deals are tied to the day Sephora published them."""
import json, os, re, sys, urllib.request
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mk_common as mk

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "self-portrait")
OUT, BR = os.path.join(ROOT, "makeup.json"), os.path.join(ROOT, "mk_brands.json")
SB = "https://qhuerltbkvihmqzsphpv.supabase.co/rest/v1/rpc/sephora_latest"
PUB = "sb_publishable_K35x9gcJMqTGCuj2MFj_7w_PsQSF8mU"
PT = timezone(timedelta(hours=-8))   # Sephora USA dates its daily deals in Pacific Time (PST in Nov–Mar)
TOP = {"makeup": "Makeup", "skincare": "Skincare", "hair": "Hair", "fragrance": "Fragrance", "bath": "Bath & Body", "tools": "Tools & Brushes"}
LIST_TOP = {"sale-makeup": "makeup", "sale-skincare": "skincare", "sale-hair": "hair", "sale-fragrance": "fragrance", "sale-bath": "bath", "sale-tools": "tools"}


def now_utc():
    return datetime.now(timezone.utc)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_t(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def money(s):
    m = re.search(r"\$\s?([\d,]+(?:\.\d+)?)", s or "")
    return round(float(m.group(1).replace(",", "")), 2) if m else None


def clean(s):
    return re.sub(r"\^([^^]{1,3})\^", r"\1", s or "").strip()


def snapshots():
    req = urllib.request.Request(SB, data=b"{}", headers={"apikey": PUB, "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def sephora_item(sku, where=""):
    """A product as Sephora lists it in a campaign/offer section (page data)."""
    price, comp = money(sku.get("sale")) or money(sku.get("list")), money(sku.get("list")) if sku.get("sale") else None
    name, value = sku.get("name") or "", money(sku.get("value"))
    is_set = mk.is_set(name, value_price=value)
    r = {"id": "se-" + (sku.get("pid") or "") + "-" + (sku.get("sku") or ""), "pid": sku.get("pid"), "sku": sku.get("sku"), "brand": sku.get("brand") or "",
         "title": name, "url": (sku.get("url") or "").split("&icid2")[0], "image": sku.get("img") or "", "variation": sku.get("variation") or "",
         "price": price, "compare": comp if comp and price and comp > price else None, "value": value, "set": is_set, "oos": bool(sku.get("oos")),
         "bi": sku.get("bi") or "none"}
    if r["compare"]:
        r["discPct"] = round(100 * (1 - price / comp))
    return r


def tile_item(t, top):
    """A product tile from a Sephora sale/gift listing (as shown on screen)."""
    tx = [x for x in (t.get("t") or []) if not re.match(r"(?i)^(quick ?look|compare|add|sponsored|sale)$", x.strip())]
    if len(tx) < 3:
        return None
    brand, name = tx[0], tx[1]
    prices = [money(x) for x in tx if re.match(r"^\$", x)]
    rng = [x for x in tx if re.match(r"^\$", x)]
    value = next((money(x) for x in tx if re.match(r"^\(\$.*value\)$", x)), None)
    colors = next((x for x in tx if re.match(r"^\d+ Colors?$", x)), "")
    flags = [x for x in tx if x in ("NEW", "LIMITED EDITION", "ONLY AT SEPHORA", "ONLINE ONLY", "APP EXCLUSIVE", "LIMITED TIME OFFER", "EXCLUSIVE")]
    if not prices or prices[0] is None:
        return None
    price, comp = prices[0], (prices[1] if len(prices) > 1 else None)
    r = {"id": "se-" + t.get("pid", ""), "pid": t.get("pid"), "brand": brand, "title": name, "url": (t.get("url") or "").split("&icid2")[0],
         "image": re.sub(r"imwidth=\d+", "imwidth=450", t.get("img") or ""), "price": price, "compare": comp if comp and comp > price else None,
         "range": " – ".join(rng[:1]) if rng and " - " in rng[0] else "", "value": value, "colors": colors, "flags": flags, "top": top,
         "set": mk.is_set(name, value_price=value)}
    if r["compare"]:
        r["discPct"] = round(100 * (1 - price / comp))
    return r


OVR_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mk_overrides.json")
try:
    OVR = json.load(open(OVR_PATH))     # owner/admin decisions: product-only photo, gift-set size after manual review
except Exception:
    OVR = {"images": {}, "giftSize": {}}


def price_rule(r, pinfo):
    """Add-on (SAR): gift sets 250 / 120 / 60 by the set's real size (manual review when unknown);
    single products 30 / 40 / 60, large eyeshadow palettes 80."""
    info = pinfo.get(r.get("pid") or "") or {}
    if r.get("set"):
        contents = r.get("contents") or info.get("contents") or []
        cls, why = mk.gift_class(r.get("title", ""), contents, info.get("desc", ""))
        if OVR.get("giftSize", {}).get(r.get("id")):
            cls, why = OVR["giftSize"][r["id"]], "size set by manual review"
        r["contents"] = contents
        if cls:
            r.update(add=mk.GIFT_ADD[cls], addClass="gift_" + cls, addWhy=why)
        else:
            r.update(add=None, addClass=None, addWhy="حجم المجموعة غير واضح من المصدر الرسمي — تحتاج مراجعة يدوية ولا تظهر للعميلات")
        return r
    cat = r.get("cat") or mk.category(r.get("title", ""))
    r["cat"] = cat
    detail = " ".join([r.get("variation", ""), info.get("size", ""), info.get("variation", ""), (info.get("desc") or "")[:800]])
    cls, why = mk.add_class(r.get("title", ""), cat, mk.size_of(r.get("variation", "") + " " + info.get("size", "")),
                            top=r.get("top") or mk.top_of(r.get("title", "")), detail=detail)
    r.update(add=mk.ADD[cls], addClass=cls, addWhy=why)
    return r


def offer_rec(o, section, page):
    el = [e for e in (o.get("eligibility") or [])]
    text = " ".join([o.get("title", ""), o.get("desc", ""), o.get("threshold", ""), (o.get("media") or {}).get("alt", "")])
    members = [e for e in el if e in ("Insider", "VIB", "Rouge")]
    app = "App" in el or bool(re.search(r"\bapp[- ]exclusive|in the sephora app|app only", text, re.I))
    online = "Online" in el and "In Store" not in el
    instore = "In Store" in el and "Online" not in el
    kind = ("sample" if re.search(r"sample|deluxe|trial", text, re.I) and not re.search(r"% off", text, re.I)
            else "gwp" if re.search(r"free gift|gift with|\bgwp\b|free\*? .*(bag|pouch|gift)|complimentary", text, re.I)
            else "points" if re.search(r"points|\bpts\b|bonus", text, re.I)
            else "subscription" if re.search(r"subscri|auto-?replenish", text, re.I)
            else "card" if re.search(r"credit card", text, re.I)
            else "code" if o.get("code")
            else "sale" if re.search(r"sale|% off|off select|hot deal|save", text, re.I) else "other")
    return {"id": o.get("id"), "title": clean(o.get("title")), "desc": clean(o.get("desc")), "code": (o.get("code") or "").upper(),
            "threshold": clean(o.get("threshold")), "minSpend": money(o.get("threshold")) if re.search(r"min", o.get("threshold") or "", re.I) else None,
            "eligibility": el, "members": members, "appOnly": app, "onlineOnly": online, "inStoreOnly": instore, "kind": kind,
            "legal": clean(o.get("legal")), "image": (o.get("media") or {}).get("src", ""), "imageAlt": clean((o.get("media") or {}).get("alt", "")),
            "url": o.get("details") or o.get("action") or page, "shop": o.get("action") or "", "sections": [section],
            "products": [sephora_item(s) for s in (o.get("skus") or [])][:24]}


def campaign(snap, now):
    d = snap["data"]; at = parse_t(snap["at"]); read_pt = at.astimezone(PT)
    hero = d.get("hero") or {}
    end = None
    m = re.search(r"(?:through|thru|until|ends?)\s+(\d{1,2})/(\d{1,2})", (hero.get("text") or "") + " " + d.get("title", ""), re.I)
    if m:
        end = datetime(read_pt.year, int(m.group(1)), int(m.group(2)), 23, 59, tzinfo=PT)
    secs, offers, starts = [], [], None
    for s in d.get("sections") or []:
        t = clean(s.get("title"))
        if s["type"] == "ProductList":
            today = bool(re.search(r"today only", t, re.I))
            if re.search(r"tools?\b|korean|k-beauty", t, re.I):
                continue                                 # tools and K-beauty cards are not part of this section
            prods = [x for x in (sephora_item(x) for x in s.get("products") or []) if not mk.is_fragrance(x["title"], x.get("brand"))]
            if not today:
                prods = [x for x in prods if x.get("compare")]     # only pieces Sephora shows at a lower price
                if not prods:
                    continue
            secs.append({"kind": "deal" if today else "products", "title": t, "todayOnly": today, "validDate": read_pt.strftime("%Y-%m-%d") if today else None,
                         "more": s.get("more") or "", "moreLabel": s.get("moreLabel") or "", "products": prods})
        elif s["type"] == "PromotionList":
            continue                                     # promotion cards (sample bags, member gifts, codes…) are not shown
        elif s["type"] in ("BannerList", "Banner"):
            bs = [{"text": clean(b.get("text")), "image": (b.get("media") or {}).get("src", ""), "alt": clean((b.get("media") or {}).get("alt", "")),
                   "url": b.get("url") or "", "bg": b.get("bg") or "", "color": b.get("color") or ""} for b in s.get("banners") or []]
            OFFER = r"% off|\boff\b|free gift|free\*? sample|deal|save|savings|gift with|points|code|half off|starts|today only|black friday|cyber"
            planner = bool(re.search(r"come back|upcoming|more deals", t, re.I))
            if re.search(r"payment|delivery|tools & resources|gifts by price|gift cards?|by category|ways to shop", t, re.I):
                continue                                 # Sephora services and shopping guides, not promotions
            if not planner:
                bs = [b for b in bs if re.search(OFFER, b["text"] + " " + b["alt"], re.I)]
            if not bs:
                continue
            for b in bs:
                m2 = re.search(r"starts?\s+(\d{1,2})/(\d{1,2})(?:\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm))?", b["text"] + " " + b["alt"], re.I)
                if m2:
                    hh = int(m2.group(3) or 0) % 12 + (12 if (m2.group(5) or "").lower() == "pm" else 0)
                    st = datetime(read_pt.year, int(m2.group(1)), int(m2.group(2)), hh, int(m2.group(4) or 0), tzinfo=PT)
                    starts = min(starts, st) if starts else st
            secs.append({"kind": "banners", "title": t, "planner": planner, "banners": bs})
        elif s["type"] == "SoftLinks":
            continue
    navi = d.get("navigation") or {}
    tabs = [{"label": n.get("label"), "url": (n.get("url") or "").split("?")[0], "current": n.get("current")} for n in (navi.get("items") or [])]
    alltext = " ".join([hero.get("text") or "", (hero.get("media") or {}).get("alt", "")] + [b["text"] + " " + b["alt"] for x in secs if x["kind"] == "banners" and not x.get("planner") for b in x["banners"]])
    pct = None                                   # the campaign's own headline discount, only as Sephora wrote it
    m3 = re.search(r"(?i)\bhalf off\b", alltext)
    if m3:
        pct = 50
    for n in re.findall(r"(?i)(\d{2})\s*%\s*off", alltext):
        pct = max(pct or 0, int(n))
    headline = {"pct": pct, "upTo": bool(re.search(r"(?i)up to|select|half off select", alltext))} if pct else None
    status = "ended" if end and now > end else "active"
    has_deals = any(x["kind"] in ("deal", "products", "promos") for x in secs)
    if starts and now < starts and not has_deals:
        status = "preview"                       # Sephora says it starts later: shown as a preview, never as active
    if re.search(r"\bpreview\b|coming soon|sneak peek", (hero.get("text") or "") + d.get("title", ""), re.I) and not has_deals:
        status = "preview"
    return {"label": snap["label"], "url": d.get("url"), "title": d.get("title", "").replace(" | Sephora", ""), "readAt": snap["at"],
            "hero": {"text": clean(hero.get("text")), "image": (hero.get("media") or {}).get("src", ""), "alt": clean((hero.get("media") or {}).get("alt", "")), "bg": hero.get("bg", "")} if hero else None,
            "parent": {"label": navi.get("label"), "url": (navi.get("url") or "").split("?")[0]} if navi else None, "tabs": tabs,
            "headline": headline, "endsAt": iso(end.astimezone(timezone.utc)) if end else None, "startsAt": iso(starts.astimezone(timezone.utc)) if starts else None, "status": status, "sections": secs}, offers


def norm(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


SEPHORA_CAMPAIGN = r"cyber|black-friday"      # the only two Sephora sections shown (owner's decision)


# ---------- Sephora USA only: 20% OFF · SEPHORA COLLECTION 30% OFF · MAKEUP GIFT SETS (owner's spec, Dec 2026) ----------
PROMO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mk_promo.json")   # owner switch: {"all20":{"off":true}} hides a promo
NOT_MAKEUP = r"\bsample\b|deluxe sample|rewards? bazaar|beauty insider reward|gift card|e-gift|\bpoints?\b"


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def promo_end(txt, now):
    """End date stated next to the offer (Sephora writes US dates, Pacific Time). None when not stated."""
    m = re.search(r"(?:through|thru|until|till|ends?|to|–|-)\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", txt, re.I)
    if not m:
        return None
    y = int(m.group(3)) if m.group(3) else now.year
    y = y + 2000 if y < 100 else y
    try:
        return datetime(y, int(m.group(1)), int(m.group(2)), 23, 59, 59, tzinfo=PT)
    except ValueError:
        return None


def promo_scan(snaps, now):
    """Reads Sephora USA's own offer text (content pages, the offers menu and banners). An offer counts as verified only when
    an official page read in the last 30 hours states it and its stated end date (if any) hasn't passed."""
    try:
        ovr = json.load(open(PROMO_PATH))
    except Exception:
        ovr = {}
    found = {"all20": None, "sc30": None}
    seen = []
    for s in sorted([x for x in snaps if x["kind"] == "content"], key=lambda x: x["at"], reverse=True):
        age = (now - parse_t(s["at"])).total_seconds() / 3600
        for t in strings(s.get("data")):
            t = re.sub(r"\s+", " ", clean(t))
            if "%" not in t or len(t) > 3000:
                continue
            for m in re.finditer(r"(\d{2})\s*%\s*off", t, re.I):
                w = t[max(0, m.start() - 220): m.end() + 220]
                pct = int(m.group(1))
                key = None
                if pct == 30 and re.search(r"sephora collection", w, re.I):
                    key = "sc30"
                elif pct == 20 and not re.search(r"sephora collection", t[m.end(): m.end() + 40], re.I):
                    if re.search(r"\b(rouge|vib)\b[^.]{0,60}20\s*%|20\s*%[^.]{0,60}\b(rouge|vib)\b", w, re.I) and not re.search(r"\ball (members|beauty insiders|tiers)\b|everyone", w, re.I):
                        seen.append({"text": w[:300], "url": s["url"], "at": s["at"], "why": "tier-only (Rouge/VIB) — not for every customer"}); continue
                    if re.search(r"sale items|extra 20|on sale", w, re.I):
                        seen.append({"text": w[:300], "url": s["url"], "at": s["at"], "why": "applies to sale items only"}); continue
                    if re.search(r"purchase|sitewide|everything|beauty for all|all (makeup|beauty|products)|your order|savings event", w, re.I):
                        key = "all20"
                if not key:
                    continue
                end = promo_end(w, now)
                code = (re.search(r"code:?\s+([A-Z0-9]{4,})", w) or [None, None])[1]
                rec = {"pct": pct, "text": w[:300], "url": s["url"], "at": s["at"], "ends": end.isoformat() if end else None, "code": code,
                       "verified": age <= 30 and (end is None or end > now) and not (ovr.get(key) or {}).get("off"),
                       "why": "" if age <= 30 else "the page was read more than 30 hours ago"}
                if end and end <= now:
                    rec["why"] = "the stated end date has passed"
                if (ovr.get(key) or {}).get("off"):
                    rec["why"] = "switched off by the owner"
                if not found[key] or (rec["verified"] and not found[key]["verified"]):
                    found[key] = rec
    for k in found:
        if not found[k]:
            found[k] = {"verified": False, "why": "no official Sephora USA page read recently states this offer"}
    found["notCounted"] = seen[:6]
    return found


def sephora_only(snaps, now, pinfo, ok_ship, ranked, old):
    promo = promo_scan(snaps, now)
    lists, meta_lists = {}, {}
    for s in snaps:
        if s["kind"] == "list" and s["label"] in ("mk-all", "mk-sc", "gifts-makeup"):
            d = s["data"]; age = (now - parse_t(s["at"])).total_seconds() / 3600
            if s["label"] in lists and meta_lists[s["label"]]["at"] >= s["at"]:
                continue
            lists[s["label"]] = [r for r in (tile_item(t, "makeup") for t in d.get("items") or []) if r]
            meta_lists[s["label"]] = {"total": d.get("total"), "read": len(d.get("items") or []), "complete": d.get("complete"), "at": s["at"], "url": s["url"], "stale": age > 30}
    names, skipped = {}, {"sale": 0, "notMakeup": 0, "ship": 0, "noPrice": 0}

    def eligible(r, want_set):
        t = f'{r["title"]} {r.get("brand", "")}'
        if mk.is_fragrance(r["title"]) or mk.not_beauty(r["title"]) or re.search(NOT_MAKEUP, t, re.I) or mk.top_of(r["title"]) != "makeup":
            skipped["notMakeup"] += 1; return False
        if bool(r.get("set")) != want_set:
            return False
        if want_set:
            info = pinfo.get(r.get("pid") or "") or {}
            cont = " ".join(info.get("contents") or [])
            if mk.is_fragrance(cont) or any(mk.top_of(c) != "makeup" for c in info.get("contents") or []):
                skipped["notMakeup"] += 1; return False      # mixed set (fragrance / skin / hair inside)
        if r.get("compare"):
            skipped["sale"] += 1; return False                # already marked down: promo eligibility not stated
        if not r.get("price"):
            skipped["noPrice"] += 1; return False
        if not ok_ship(r):
            skipped["ship"] += 1; return False
        return True

    def priced(r, key, sec):
        bk = re.sub(r"[^a-z0-9]+", "-", (r.get("brand") or "").lower()).strip("-")
        names[bk] = r.get("brand") or bk
        q = price_rule(ranked(dict(r, brandKey=bk, retailer="Sephora", src="sephora", sec=sec, cat=mk.category(r["title"]))), pinfo)
        p = promo[key]
        if p.get("verified"):
            base = q["price"]
            q.update(compare=base, price=round(base * (1 - p["pct"] / 100), 2), discPct=p["pct"], promo=key)
        else:
            q.update(compare=None, discPct=0, promo=key, promoState="unverified")
        return q

    is_sc = lambda r: (r.get("brand") or "").lower().startswith("sephora collection")
    out = {"p20": [], "sc30": [], "gifts": []}
    seen = set()
    for r in lists.get("mk-sc", []) + [x for x in lists.get("mk-all", []) if is_sc(x)]:
        if r["id"] not in seen and is_sc(r) and eligible(r, False):
            seen.add(r["id"]); out["sc30"].append(priced(r, "sc30", "sc30"))
    for r in lists.get("mk-all", []):
        if r["id"] not in seen and not is_sc(r) and eligible(r, False):
            seen.add(r["id"]); out["p20"].append(priced(r, "all20", "p20"))
    for r in lists.get("gifts-makeup", []):
        r = dict(r, set=bool(r.get("set")) or mk.is_set(r["title"]))
        if r["id"] not in seen and eligible(r, True):
            seen.add(r["id"]); out["gifts"].append(priced(r, "sc30" if is_sc(r) else "all20", "gifts"))
    src_of = {"p20": ("mk-all", "makeup"), "sc30": ("mk-sc", "sc"), "gifts": ("gifts-makeup", "gifts")}
    for k in out:
        lab, ok = src_of[k]
        if lab not in lists:                            # that list wasn't read: keep what was last confirmed from Sephora (never wipe)
            out[k] = [p for p in old.get(ok, []) if p.get("sec") == k] or out[k]
        out[k].sort(key=lambda p: (p.get("rank") or 10**6))
    for lab in ("mk-all", "mk-sc", "gifts-makeup"):
        if lab not in lists:
            meta_lists[lab] = {"missing": True}
    return out, promo, meta_lists, names, skipped


def main():
    now = now_utc(); ts = iso(now)
    try:
        old = json.load(open(OUT))
    except Exception:
        old = {}
    try:
        brands = json.load(open(BR))
    except Exception:
        brands = {"products": [], "meta": {}}
    try:                                              # non-Shopify official US stores (Charlotte Tilbury, NARS, Too Faced)
        more = json.load(open(os.path.join(ROOT, "mk_more.json")))
        brands["products"] = (brands.get("products") or []) + (more.get("products") or [])
        brands.setdefault("meta", {}).setdefault("brands", {}).update((more.get("meta") or {}).get("brands") or {})
    except Exception:
        pass
    pinfo = dict((old.get("meta") or {}).get("pinfo") or {})
    problems, pages, removed_ship = [], [], []
    try:
        snaps = snapshots(); sephora_ok = True
    except Exception as e:
        snaps, sephora_ok = [], False
        problems.append({"key": "sephora-db", "text": f"تعذّر قراءة بيانات سيفورا المحفوظة: {type(e).__name__}"})
    from mk_brands import contents_list
    for s in snaps:                                   # Sephora product pages: set contents, size, shipping flag
        if s["kind"] == "product":
            d = s["data"]
            pinfo[d.get("pid")] = {"at": s["at"], "contents": contents_list(d.get("desc") or ""), "desc": mk.text_of(d.get("desc") or "")[:1500],
                                   "size": d.get("size") or "", "variation": d.get("variation") or "", "hazmat": d.get("hazmat"),
                                   "appOnly": d.get("appOnly"), "cats": d.get("cats"), "url": d.get("url")}
    rank = {}                                         # Sephora "Bestselling" order (lists are read sorted by bestselling)
    campaigns, sale_items, gift_items, sale_meta, more_lists = [], {}, {}, {}, {}
    for s in snaps:
        age_h = (now - parse_t(s["at"])).total_seconds() / 3600
        pages.append({"kind": s["kind"], "label": s["label"], "url": s["url"], "at": s["at"], "ageH": round(age_h, 1)})
        if s["kind"] == "content" and re.search(SEPHORA_CAMPAIGN, s["label"]):
            c, _ = campaign(s, now); c["stale"] = age_h > 12; campaigns.append(c)
        elif s["kind"] == "list":
            d, lab = s["data"], s["label"]
            best = "BEST_SELLING" in (s.get("url") or "")
            sale_meta[lab] = {"total": d.get("total"), "read": len(d.get("items") or []), "complete": d.get("complete"), "at": s["at"], "stale": age_h > 30, "bestselling": best}
            items = []
            for i, t in enumerate(d.get("items") or []):
                r = tile_item(t, LIST_TOP.get(lab) or "makeup")
                if not r or r["top"] == "fragrance" or mk.is_fragrance(r["title"], r["brand"]):
                    continue
                if best:
                    r["rank"] = i + 1
                    rank[r["pid"]] = min(rank.get(r["pid"], 10**6), i + 1)
                items.append(r)
            if lab.startswith("more-"):
                more_lists[lab] = items
            elif lab.startswith("gifts"):
                for r in items:      # Sephora's gift pages also list single products; only real sets get the set fee
                    gift_items.setdefault(r["id"], dict(r, set=bool(r.get("set")) or mk.is_set(r["title"])))
            elif lab in LIST_TOP:
                for r in items:
                    sale_items.setdefault(r["id"], r)
    def ok_ship(r):                                   # retailer's own hazardous-material flag = can't fly → removed
        info = pinfo.get(r.get("pid") or "") or {}
        if info.get("hazmat"):
            removed_ship.append({"id": r.get("id"), "title": f'{r.get("brand", "")} {r.get("title", "")}', "url": r.get("url"),
                                 "reason": "Sephora marks it as a hazardous material (restricted from air shipping to Hawaii/Alaska)"})
            return False
        r["ship"] = "unverified"                      # no retailer page confirms air shipping either way
        return True
    def ranked(r):
        r["rank"] = r.get("rank") or rank.get(r.get("pid") or "")
        return r
    # Sephora Cyber + Black Friday: every eligible product from the section's own "shop more" list when it was read
    need_lists = []
    for c in campaigns:
        for sec in c["sections"]:
            if "products" not in sec:
                continue
            if sec.get("more") and re.search(r"keyword=sale\b", sec["more"]) and sale_items:
                # Sephora links this section to its whole Sale: every discounted product from the Sale lists
                sec["products"] = [x for x in sale_items.values() if x.get("compare")]
                sec["allRead"] = True
            elif sec.get("more"):
                slug = "more-" + re.sub(r"[^a-z0-9]+", "-", sec["more"].split("sephora.com/")[-1].split("?")[0].lower()).strip("-")[:80]
                sep = "&" if "?" in sec["more"] else "?"
                need_lists.append({"label": slug, "url": sec["more"] + ("" if "sortBy=" in sec["more"] else sep + "sortBy=BEST_SELLING")})
                if slug in more_lists:
                    sec["products"] = [x for x in more_lists[slug] if x.get("compare")]
                    sec["allRead"] = True
            sec["products"] = sorted([price_rule(ranked(dict(p, top=mk.top_of(p["title"]))), pinfo) for p in sec["products"]
                                      if not mk.is_fragrance(p["title"], p.get("brand")) and ok_ship(p)], key=lambda p: (p.get("rank") or 10**6))
    # Makeup Sale (13 brands): Sephora USA sale + official US brand stores, makeup only
    sale = [price_rule(r, pinfo) for r in sale_items.values() if r.get("compare")]
    by_name = {}
    for r in sale:
        r["brandKey"] = mk.SEPHORA_NAMES.get(r["brand"].lower())
        if r["brandKey"] and r.get("rank"):
            by_name[(r["brandKey"], norm(r["title"]))] = r["rank"]
    mk_sale = []
    for p in brands.get("products") or []:
        if p.get("set") or mk.not_beauty(p["title"], p.get("type")) or mk.is_fragrance(p["title"], p.get("type")) or mk.top_of(f'{p["title"]} {p.get("type", "")}') != "makeup":
            continue
        q = price_rule(dict(p, top="makeup", cat=mk.category(p["title"], p.get("type", ""))), pinfo)
        q["rank"] = by_name.get((p["brand"], norm(p["title"])))     # same product's place on Sephora's bestselling list
        q["ship"] = "unverified"
        mk_sale.append(q)
    for r in sale:
        if r["brandKey"] and not r["set"] and r["top"] == "makeup" and ok_ship(r):
            mk_sale.append(dict(r, brand=r["brandKey"], retailer="Sephora", src="sephora", cat=mk.category(r["title"])))
    mk_sale.sort(key=lambda p: (p.get("rank") or 10**6, p.get("storeRank") or 10**6))
    # Gifts: genuine sets, no fragrance, fee by set size
    gifts, seen = [], set()
    for p in brands.get("products") or []:
        if p.get("set") and not mk.not_beauty(p["title"], p.get("type")) and not mk.is_fragrance(p["title"], " ".join(p.get("contents") or []), p.get("id", ""), p.get("url", "")):
            q = price_rule(dict(p), pinfo); q["ship"] = "unverified"; q["rank"] = by_name.get((p["brand"], norm(p["title"]))); gifts.append(q)
    for r in [x for x in sale if x["set"]] + list(gift_items.values()):
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        info = pinfo.get(r.get("pid") or "") or {}
        if mk.is_fragrance(r["title"], " ".join(info.get("contents") or [])) or not ok_ship(r):
            continue
        gifts.append(price_rule(ranked(dict(r, brandKey=mk.SEPHORA_NAMES.get(r["brand"].lower()), retailer="Sephora", src="sephora")), pinfo))
    gifts.sort(key=lambda p: (p.get("rank") or 10**6, p.get("storeRank") or 10**6))
    # Sephora product pages still to read (shipping flag, set contents, palette size), most visible first
    deal = [p for c in campaigns for sec in c["sections"] if sec.get("kind") == "deal" for p in sec.get("products") or []]
    rest = [p for c in campaigns for sec in c["sections"] if sec.get("kind") != "deal" for p in sec.get("products") or []]
    shown = deal + [p for p in mk_sale if p.get("src") == "sephora"] + [g for g in gifts if g.get("src") == "sephora"] + \
            sorted(rest, key=lambda p: p.get("rank") or 10**6)          # most visible first
    all_ids = {p["pid"] for p in shown if p.get("pid")}
    need = list(dict.fromkeys(p["url"].split("?")[0] for p in shown if p.get("pid") and p["pid"] not in pinfo and p.get("url")))
    hist = {h["label"]: h for h in (old.get("history") or [])}
    for c in campaigns:
        if c["status"] == "ended":
            hist[c["label"]] = {"label": c["label"], "title": c["title"], "url": c["url"], "endedAt": c.get("endsAt") or ts, "lastRead": c["readAt"]}
    removed_ship = list({x["title"]: x for x in removed_ship}.values())
    so, promo, so_lists, so_names, so_skipped = sephora_only(snaps, now, pinfo, ok_ship, ranked, old)
    sephora_at = max([p["at"] for p in pages], default=None)
    so_err = [f"{k}: لم تُقرأ بعد" for k, v in so_lists.items() if v.get("missing")] + \
             [f"{k}: قراءة غير مكتملة ({v.get('read')}/{v.get('total')})" for k, v in so_lists.items() if not v.get("missing") and not v.get("complete")] + \
             [f"{k}: آخر قراءة أقدم من 30 ساعة" for k, v in so_lists.items() if v.get("stale")]
    need = list(dict.fromkeys([p["url"].split("?")[0] for k in ("gifts", "sc30", "p20") for p in so[k] if p.get("pid") and p["pid"] not in pinfo and p.get("url")] + need))
    out = {"meta": {"updatedAt": ts, "sephoraOk": sephora_ok, "sephoraOnly": True, "promo": promo, "lists": so_lists, "skipped": so_skipped,
                    "sephoraAt": sephora_at, "sephoraErrors": so_err, "pages": sorted(pages, key=lambda p: p["label"]), "sale": sale_meta,
                    "brands": (brands.get("meta") or {}).get("brands", {}), "brandsAt": (brands.get("meta") or {}).get("updatedAt"),
                    "needProducts": need[:400], "needSets": need[:400], "checks": {"total": len(all_ids), "done": len(all_ids & set(pinfo)), "pending": len(need)}, "needLists": need_lists, "pinfo": pinfo, "problems": problems,
                    "removedShipping": removed_ship, "add": mk.ADD, "giftAdd": mk.GIFT_ADD, "cats": mk.CATS, "brandNames": so_names, "top": TOP},
           "campaigns": [], "offers": [], "sale": [], "makeup": so["p20"], "sc": so["sc30"], "gifts": so["gifts"],
           "history": sorted(hist.values(), key=lambda h: h.get("endedAt") or "", reverse=True)[:60]}
    if not sephora_ok and old.get("meta"):
        # the snapshot database couldn't be read: keep every Sephora part exactly as last confirmed (never wipe it)
        for k in ("makeup", "sc", "gifts"):
            out[k] = old.get(k, [])
        out["meta"]["brandNames"] = (old.get("meta") or {}).get("brandNames", so_names)
        for k in ("pages", "sale", "needProducts", "needSets", "needLists", "removedShipping"):
            out["meta"][k] = (old.get("meta") or {}).get(k, out["meta"].get(k))
        out["meta"]["sephoraStaleSince"] = (old.get("meta") or {}).get("sephoraStaleSince") or ts
    for lst in [out["makeup"], out["sc"], out["gifts"]] + [sec.get("products") or [] for c in out["campaigns"] for sec in c["sections"]]:
        for p in lst:                                 # product-only photo chosen in the photo check
            if OVR.get("images", {}).get(p.get("id")):
                p["image"] = OVR["images"][p["id"]]
                for v in p.get("variants") or []:
                    v["image"] = p["image"]
    json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"makeup.json (Sephora USA only): 20% {len(out['makeup'])}, Sephora Collection 30% {len(out['sc'])}, gift sets {len(out['gifts'])}, "
          f"promo 20% {promo['all20'].get('verified')}, 30% {promo['sc30'].get('verified')}, lists {so_lists}, skipped {so_skipped}, "
          f"product pages to read {len(need)}, removed for shipping {len(removed_ship)}, more-lists {len(need_lists)}")


if __name__ == "__main__":
    main()
