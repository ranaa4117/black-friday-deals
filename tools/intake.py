#!/usr/bin/env python3
"""Add Products by URL — إضافة منتجات من الروابط (Admin → Settings).

Started by the workflow input INTAKE (a JSON command sent by the Admin page with the owner's GitHub key):
  {"op": "fetch", "id": "<job>", "urls": [...]}            read every link from its official product page → preview
  {"op": "apply", "id": "<job>", "items": [{"i": n, "cat": "...", "title": "...", "ok": true}]}
                                                          add / update the APPROVED products only (re-read fresh first)

Each link is read with the SAME reader the site already uses for that brand, and an approved product is stored in
that brand's own records, so the existing updaters keep it up to date (prices, discounts, sizes, availability) and
the existing pricing formula of that brand applies. Nothing is ever invented: a link that cannot be read is
reported as unavailable / failed and never marked as retrieved. Results and history: self-portrait/intake.json.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sp_update as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "self-portrait")
INTAKE = os.path.join(ROOT, "intake.json")
MACYS_Q = os.path.join(ROOT, "macys_queue.json")
ADDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "added_products.json")
VS_ADDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vs_added.json")
MAX_URLS = 60

SP_CATS = {"midi": "Midi dress", "maxi": "Maxi dress", "bags": "Bag"}
VS_SECTIONS = {"pajamas": "Pajama set", "robes": "Robe", "vsbags": "Makeup bag", "slippers": "Slippers"}


def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def site_index():
    """Everything already on the site: handle → (brand, title, url)."""
    full = load(os.path.join(ROOT, "full.json"), {"products": []})
    idx = {}
    for p in full.get("products", []):
        idx[p["handle"]] = p
    for f in ("vs.json", "winter.json", "shoes.json"):
        for p in load(os.path.join(ROOT, f), {"products": []}).get("products", []):
            idx[p["handle"]] = p
    return full, idx


def clean_url(u):
    u = u.strip()
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u.lstrip("/")
    return u


def brand_of(u):
    host = urllib.parse.urlsplit(u).netloc.lower()
    if host.endswith("self-portrait.com"):
        return "sp"
    if host.endswith("macduggal.com"):
        return "md"
    if host.endswith("elisabettafranchi.com"):
        return "ef"
    if host.endswith("victoriassecret.com"):
        return "vs"
    if host.endswith("macys.com"):
        return "macys"
    if host.endswith("sephora.com") or host.endswith("sephora.me"):
        return "sephora"
    mk = load(os.path.join(ROOT, "mk_brands.json"), {})
    for b, st in (mk.get("status") or {}).items():
        dom = urllib.parse.urlsplit((st or {}).get("store") or "").netloc.lower()
        if dom and (host == dom or host.endswith("." + dom.split(".", 1)[-1]) and dom.split(".", 1)[-1] in host):
            return "mk:" + b
    for dom, b in (("charlottetilbury.com", "ct"), ("narscosmetics.com", "nars"), ("toofaced.com", "toofaced"),
                   ("hudabeauty.com", "huda"), ("refybeauty.com", "refy"), ("fentybeauty.com", "fenty"), ("rarebeauty.com", "rare"),
                   ("makeupbymario.com", "mario"), ("westman-atelier.com", "westman"), ("saie.com", "saie"),
                   ("tartecosmetics.com", "tarte"), ("kosas.com", "kosas"), ("maccosmetics.com", "mac")):
        if host.endswith(dom):
            return "mk:" + b
    return ""


def shopify_handle(u):
    m = re.search(r"/products/([^/?#]+)", u)
    return urllib.parse.unquote(m.group(1)) if m else ""


def item(u, status, reason="", **kw):
    d = {"url": u, "status": status, "reason": reason, "at": U.now_iso()}
    d.update(kw)
    return d


def diff(old, new):
    """Plain notes of what the official page shows differently from what the site has."""
    out = []
    for k, lab in (("price", "Current price"), ("compare", "Original price")):
        if abs(float(old.get(k) or 0) - float(new.get(k) or 0)) > 0.004:
            out.append(f"{lab} {old.get(k)} → {new.get(k)}")
    os_, ns = {x["s"]: x["a"] for x in old.get("sizes", [])}, {x["s"]: x["a"] for x in new.get("sizes", [])}
    for s in ns:
        if s not in os_:
            out.append(f"New size {s}")
        elif os_[s] != ns[s]:
            out.append(f"{s} {'back in stock' if ns[s] else 'sold out'}")
    oc, nc = set(old.get("colors") or []), set(new.get("colors") or [])
    out += [f"New colour {c}" for c in sorted(nc - oc)]
    if old.get("variants") is not None and new.get("variants") is not None:
        ov, nv = {v.get("color") for v in old["variants"]}, {v.get("color") for v in new["variants"]}
        out += [f"New colour {c}" for c in sorted(nv - ov)]
    return out


# ---------- readers (the same official sources the site's updaters use) ----------

def read_sp(u):
    h = shopify_handle(u)
    if not h:
        return item(u, "review", "لم يُعرف رقم القطعة من الرابط — تأكدي أنه رابط صفحة قطعة (…/products/…)")
    raw = U.product_json(U.STORE, h)   # prices always from the EU store (EUR) the Self-Portrait formula uses
    if not raw:
        return item(u, "unavailable", "القطعة غير موجودة في متجر Self-Portrait الأوروبي الذي تُحسب منه الأسعار")
    cat = next((c for c in ("midi", "maxi", "bags") if U.keep(c, raw)), "")
    n = U.normalize(raw, cat or "midi", retain=True)
    if not n:
        return item(u, "failed", "صفحة القطعة لا تحتوي سعراً")
    n["brand"] = "sp"
    n["url"] = f"{U.STORE}/products/{h}"
    return item(u, "ready" if cat else "review", "" if cat else "لم يُحدَّد القسم بثقة (ميدي / ماكسي / شنطة) — اختاري القسم",
                brand="sp", record=n, cats=list(SP_CATS), catConfirmed=bool(cat))


def read_md(u):
    h = shopify_handle(u)
    if not h:
        return item(u, "review", "لم يُعرف رقم القطعة من الرابط")
    try:   # the store's current extra-% labels, read fresh (same rule as the updater); unreadable → "unverified"
        U.MD_PROMOS = U.fetch_md_promos()
        U.MD_LABELS_OK = True
    except Exception:  # noqa: BLE001
        U.MD_PROMOS = []
        U.MD_LABELS_OK = False
    raw = U.product_json(U.MD_STORE, h)
    if not raw:
        return item(u, "unavailable", "القطعة غير موجودة في متجر Mac Duggal")
    if "mac duggal" not in (raw.get("vendor") or "").lower():
        return item(u, "review", "ليست من خطوط Mac Duggal نفسها (البائع: %s)" % (raw.get("vendor") or "?"))
    n = U.normalize_md(raw, set(), retain=True)
    if not n:
        return item(u, "failed", "صفحة القطعة لا تحتوي سعراً")
    maxi = not U.MD_NOT_MAXI.search(raw.get("title") or "")
    return item(u, "ready" if maxi else "review", "" if maxi else "قسم Mac Duggal في الموقع للفساتين الطويلة؛ هذه القطعة ليست فستاناً طويلاً حسب اسمها — تحتاج موافقتك",
                brand="md", record=n, cats=["maxi"], catConfirmed=maxi)


def read_ef(u):
    path = urllib.parse.urlsplit(u).path
    d = U.ef_product(path)
    if not d.get("price"):
        return item(u, "failed", "صفحة القطعة لم تُظهر سعراً")
    code = path.rsplit("-", 1)[-1].replace(".html", "") if path.endswith(".html") else ""   # same rule as the updater
    if not code:
        return item(u, "failed", "لم يُعرف رمز القطعة")
    n = U.ef_record(d, code)
    on_page = path in set(U.ef_page_links())
    nm = d.get("name") or ""
    maxi = not U.EF_NOT_MAXI.search(nm) and nm.lower().startswith("abito") and not (d.get("length") is not None and d["length"] < 125)
    ok = on_page and maxi
    why = "" if ok else ("معادلة Elisabetta Franchi (+660) معتمدة فقط للفساتين الطويلة من صفحة الأوتلت المحددة (abiti-lunghi صفحة 2). "
                         + ("هذه القطعة ليست في تلك الصفحة. " if not on_page else "") + ("وليست فستاناً طويلاً حسب اسمها. " if not maxi else "")
                         + "لن تُضاف إلا بموافقتك الصريحة.")
    return item(u, "ready" if ok else "review", why, brand="ef", record=n, cats=["maxi"], catConfirmed=ok, needsFormulaOk=not ok)


def read_vs(u):
    import vs_update as V
    m = re.search(r"/([\w-]+-catalog)/(\d{8,})", u)
    if not m:
        return item(u, "review", "لم يُعرف رقم المنتج من الرابط (…/<catalog>/<رقم>)")
    catalog, pid = m.group(1), m.group(2)
    pd = V.read_page(f"{V.SITE}/us/vs/{catalog}/{pid}")
    V.DEALS[pid] = dict(V.LAST_DEAL)
    gid = (re.search(r"genericId=(\d+)", u) or [None, ""])[1]
    groups = list(pd.values())
    for g in pd:
        pd[g].setdefault("genericId", g)
    name = next(((g.get("shortDescription") or "").strip() for g in groups if str(g.get("genericId")) == gid), "") or \
        max(((g.get("shortDescription") or "").strip() for g in groups), key=lambda s: sum((g.get("shortDescription") or "").strip() == s for g in groups))
    fam = {str(g.get(k) or "") for g in groups for k in ("brand", "brandName") if g.get(k)}
    if fam and not any("victoria" in x.lower() for x in fam):
        return item(u, "review", "ليست من منتجات Victoria's Secret نفسها (%s)" % ", ".join(sorted(fam)))
    low = name.lower()
    sec = "pajamas" if re.search(r"pajama|pj set|sleep set", low) else "robes" if "robe" in low else \
        "slippers" if re.search(r"slipper|slide|scuff|mule", low) else "vsbags" if re.search(r"makeup bag|beauty case|cosmetic|case set", low) else ""
    n, why = V.build(pid, catalog, sec or "pajamas", name, pd)
    if not n:
        return item(u, "failed", why)
    n["catalog"] = catalog
    if not sec:
        return item(u, "review", "قسم Victoria's Secret في الموقع فيه فقط: بجامات، أرواب، شنط مكياج، سليبرز — ولكل قسم إضافته. هذا المنتج ليس منها، فلا توجد معادلة سعر له. اختاري القسم إن كان مناسباً",
                    brand="vs", record=n, cats=list(VS_SECTIONS), catConfirmed=False, needsFormulaOk=True)
    return item(u, "ready", "", brand="vs", record=n, cats=list(VS_SECTIONS), catConfirmed=True)


def read_makeup(u, b):
    mk = load(os.path.join(ROOT, "makeup.json"), {})
    h = shopify_handle(u)
    path = urllib.parse.urlsplit(u).path.rstrip("/")
    camp = [p for c in mk.get("campaigns", []) for sct in c.get("sections", []) for p in (sct.get("products") or [])]
    pid = (re.search(r"(P\d{4,})", u) or [None, ""])[1]
    for k, lst in (("makeup", mk.get("makeup", [])), ("gifts", mk.get("gifts", [])), ("sephora", camp)):
        for p in lst:
            if pid and pid in (p.get("url") or ""):
                return item(u, "exists", "موجودة في قسم المكياج", brand="mk", existing={"id": p["id"], "title": p.get("title"), "brand": p.get("brand")})
            pu = p.get("url") or ""
            if (h and h in pu) or (path and urllib.parse.urlsplit(pu).path.rstrip("/") == path):
                return item(u, "exists", "موجودة في قسم المكياج (%s)" % {"gifts": "الهدايا", "sephora": "Sephora Sale"}.get(k, "Makeup Sale"),
                            brand="mk", existing={"id": p["id"], "title": p.get("title"), "brand": p.get("brand")})
    return item(u, "review", "منتجات المكياج تُضاف تلقائياً من المتجر الرسمي الأمريكي للماركة حسب قواعد قسم المكياج "
                "(بدون عطور، مكياج فقط، أسعار 30/40/60…). هذا المنتج غير موجود في القسم الآن — إما لأن قواعدك تستبعده أو لأن متجر الماركة لا يعرضه. لا يمكن إضافته يدوياً بدون قاعدة سعر.", brand=b)


def read_one(u):
    b = brand_of(u)
    try:
        if b == "sp":
            return read_sp(u)
        if b == "md":
            return read_md(u)
        if b == "ef":
            return read_ef(u)
        if b == "vs":
            return read_vs(u)
        if b == "macys":
            return item(u, "review", "Macy's يمنع خوادم الموقع من قراءة صفحاته، لذلك لا تظهر بياناتها هنا. عند اعتمادها تُرسل لفحص Macy's الذي يعمل كل ساعة: يقرأ الصفحة الرسمية ويضيفها فقط إذا تأكدت كل بياناتها (السعر، المقاسات، الصور).",
                        brand="macys", cats=["jackets", "coats", "scarves", "shoes"], catConfirmed=False, queue=True)
        if b == "sephora":
            mk = read_makeup(u, "sephora")
            if mk["status"] == "exists":
                return mk
            return item(u, "unavailable", "Sephora تمنع خوادم الموقع؛ منتجات Sephora تُقرأ فقط من متصفحك عبر فحص Sephora المجدول.", brand="sephora")
        if b.startswith("mk:"):
            return read_makeup(u, b[3:])
        return item(u, "review", "هذه الماركة ليست في الموقع ولا توجد لها معادلة سعر — لا يمكن إضافتها بدون تحديد معادلة")
    except U.Gone:
        return item(u, "unavailable", "المتجر يقول إن القطعة غير موجودة")
    except urllib.error.HTTPError as e:
        return item(u, "unavailable" if e.code in (403, 404, 410, 429) else "failed", f"المتجر أجاب بالخطأ {e.code}")
    except Exception as e:  # noqa: BLE001
        return item(u, "failed", "تعذّرت قراءة الصفحة: " + str(e)[:160])


def with_dup(it, idx):
    r = it.get("record")
    if not r:
        return it
    o = idx.get(r["handle"])
    if not o:
        url = r.get("url", "").split("?")[0]
        o = next((p for p in idx.values() if url and (p.get("url") or "").split("?")[0] == url), None)
    if o:
        it["existing"] = {"handle": o["handle"], "title": o.get("title"), "cat": o.get("cat")}
        it["changes"] = diff(o, r)
        it["status"] = "exists"
        it["reason"] = ("موجودة في الموقع — يمكنك اعتماد تحديث بياناتها: " + "، ".join(it["changes"])) if it["changes"] else "موجودة في الموقع وبياناتها مطابقة للمتجر"
    return it


def op_fetch(cmd, db):
    urls = []
    for u in cmd.get("urls", [])[:MAX_URLS]:
        u = clean_url(u)
        if u not in urls:
            urls.append(u)
    full, idx = site_index()
    job = next((j for j in db["jobs"] if j["id"] == cmd["id"]), None)
    if not job:
        job = {"id": cmd["id"], "at": U.now_iso(), "urls": [], "items": [], "log": []}
        db["jobs"].insert(0, job)
    for u in urls:
        it = with_dup(read_one(u), idx)
        print(" ", it["status"], u, it.get("reason", "")[:120])
        old = next((k for k, x in enumerate(job["items"]) if x["url"] == u), None)
        if old is None:
            job["items"].append(it)
            job["urls"].append(u)
        else:
            job["items"][old] = it
        time.sleep(1)
    job["fetchedAt"] = U.now_iso()
    job["log"].append({"at": job["fetchedAt"], "op": "fetch", "n": len(urls)})


def add_change(ts, items):
    if items:
        U.save_changes(ts, items)


def op_apply(cmd, db):
    job = next((j for j in db["jobs"] if j["id"] == cmd["id"]), None)
    if not job:
        print("job not found:", cmd.get("id"))
        return
    full, idx = site_index()
    vs_added = load(VS_ADDED, [])
    ts, changes, vs_touch = U.now_iso(), [], False
    for a in cmd.get("items", []):
        i = int(a.get("i", -1))
        if not (0 <= i < len(job["items"])):
            continue
        it = job["items"][i]
        if a.get("ok") is False:
            it["status"], it["decision"] = "rejected", {"at": ts}
            continue
        if it.get("needsFormulaOk") and not a.get("formulaOk"):
            it["status"], it["reason"] = "review", it.get("reason", "") + " (لم تُعتمد معادلة السعر)"
            continue
        fresh = with_dup(read_one(it["url"]), idx)   # never add stale data: the official page is read again now
        if fresh.get("brand") == "macys":
            fresh["record"] = {}
        elif not fresh.get("record") or fresh["status"] in ("failed", "unavailable"):
            it.update(status=fresh["status"], reason="عند الاعتماد: " + fresh.get("reason", ""))
            continue
        r = fresh["record"]
        cat = a.get("cat") or r.get("cat")
        if fresh.get("brand") == "macys" and not a.get("cat"):
            it.update(status="review", reason="اختاري قسم Macy's (جاكيت / بالطو / سكارف / حذاء)")
            continue
        allowed = fresh.get("cats") or []
        if allowed and cat not in allowed:
            it.update(status="review", reason="القسم المختار غير صالح لهذه الماركة")
            continue
        title = (a.get("title") or "").strip()
        b = fresh.get("brand")
        existing = fresh.get("existing")
        if b in ("sp", "md", "ef"):
            # the main updater (sp_update.py) puts it on the website at its next run and keeps it up to date from then on
            r["cat"] = cat
            rec = dict(r, addedBy="owner-url", addedAt=ts, addId=f"{job['id']}:{i}")
            if title and title != r["title"]:
                rec["ov"] = {"title": title}
            if existing:
                rec["update"] = True
            adds = load(ADDED, {"products": []})
            adds["products"] = [x for x in adds["products"] if x["handle"] != rec["handle"]] + [rec]
            json.dump(adds, open(ADDED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            it.update(status="updated" if existing else "added", decision={"at": ts, "cat": cat},
                      reason="تظهر في الموقع خلال دقائق (مع التحديث التالي)")
        elif b == "macys":
            q = load(MACYS_Q, [])
            if not any(x["url"] == it["url"] for x in q):
                q.append({"url": it["url"], "cat": cat, "title": title, "at": ts, "status": "pending"})
                json.dump(q, open(MACYS_Q, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            it.update(status="queued", reason="أُرسل لفحص Macy's (كل ساعة): يقرأ الصفحة الرسمية ويضيف القطعة إذا تأكدت كل بياناتها", decision={"at": ts, "cat": cat})
            continue
        elif b == "vs":
            pid = r["handle"][3:]
            if not any(x[0] == pid for x in vs_added):
                import vs_update as V
                if not any(x[0] == pid for x in V.FIXED):
                    vs_added.append([pid, r.get("catalog", "sleepwear-and-lingerie-catalog"), cat, r["title"]])
            else:
                vs_added = [[x[0], x[1], cat if x[0] == pid else x[2], x[3]] for x in vs_added]
            vs_touch = True
            it.update(status="updated" if existing else "added", decision={"at": ts, "cat": cat})
        else:
            it.update(status="review", reason="هذا النوع لا يُضاف من هنا")
            continue
        it["record"] = r
    if vs_touch:
        json.dump(vs_added, open(VS_ADDED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    job["log"].append({"at": ts, "op": "apply", "n": len(cmd.get("items", []))})


def main():
    raw = os.environ.get("INTAKE", "").strip()
    if not raw:
        return
    cmd = json.loads(raw)
    db = load(INTAKE, {"jobs": []})
    if not re.match(r"^[A-Za-z0-9_-]{4,40}$", str(cmd.get("id", ""))):
        print("bad job id")
        return
    if cmd.get("op") == "fetch":
        op_fetch(cmd, db)
    elif cmd.get("op") == "apply":
        op_apply(cmd, db)
    if cmd.get("dry"):  # test mode: report, then undo every file this run touched
        j = next((x for x in db["jobs"] if x["id"] == cmd["id"]), {})
        for x in j.get("items", []):
            print("DRY", x["status"], x["url"][:80], "|", (x.get("reason") or "")[:100], "|", x.get("decision"))
        print("DRY added_products:", [r["handle"] for r in load(ADDED, {"products": []})["products"]], "| vs_added:", load(VS_ADDED, []), "| macys:", load(MACYS_Q, []))
        for f in (ADDED, VS_ADDED, MACYS_Q):
            os.system(f"git checkout -- {f} 2>/dev/null")
        return
    db["jobs"] = db["jobs"][:60]
    db["updatedAt"] = U.now_iso()
    json.dump(db, open(INTAKE, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("intake:", cmd.get("op"), cmd.get("id"))


if __name__ == "__main__":
    main()
