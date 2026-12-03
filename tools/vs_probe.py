#!/usr/bin/env python3
"""Victoria's Secret diagnostics (prints only + saves raw answers to /tmp/vs for the debug branch).
Pajama promotions: what the official product pages, their product API and the store's offer pages say about
promotions (e.g. "Buy 1 Get 1 Free" and "$N off $M"), with the exact text around each mention."""
import os, re, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sp_update as u
os.makedirs("/tmp/vs", exist_ok=True)
SITE = "https://www.victoriassecret.com"
PAT = re.compile(r"buy\s*1\s*get\s*1|bogo|\$\s?\d+\s*off\s*(?:a\s*)?\$\s?\d+|off\s+\$\d+\s+purchase|promo(?:tion)?(?:Message|Text|s)?\"|offerDetails|exclusion|excluded|not\s+valid", re.I)


def ctx(text, name, limit=40):
    seen = set()
    for m in PAT.finditer(text):
        s = re.sub(r"\s+", " ", text[max(0, m.start() - 220): m.end() + 260])
        k = s[200:300]
        if k in seen:
            continue
        seen.add(k)
        print("   [%s] …%s…" % (name, s))
        limit -= 1
        if not limit:
            break


def get(url, name, accept="text/html"):
    try:
        h = u.fetch(url, accept=accept)
    except Exception as e:  # noqa: BLE001
        print("FAIL", url, e)
        return ""
    open(f"/tmp/vs/{name}", "w").write(h)
    t = re.search(r"<title[^>]*>(.*?)</title>", h, re.S)
    print("OK", url, len(h), (t.group(1)[:90] if t else "-"))
    return h


for pid in ("5000000360", "5000007337", "5000000279"):
    h = get(f"{SITE}/us/vs/sleepwear-and-lingerie-catalog/{pid}", f"p_{pid}.html")
    ctx(h, pid)
    m = re.search(r'"key":"productPageInstance".*?"version":"(v\d+)","path":"([^"]+)"', h)
    path = (m.group(1) + "/" + m.group(2)) if m else f"v37/page/{pid}?isWishlistEnabled=true"
    a = get("https://api.victoriassecret.com/products/" + path.replace("\\u0026", "&")
            + ("&" if "?" in path else "?") + "activeCountry=US&brand=vs&platform=web&isDomestic=true",
            f"api_{pid}.json", accept="application/json")
    ctx(a, "api " + pid)
    time.sleep(2)

home = get(SITE + "/us/", "home.html")
ctx(home, "home", 20)
links = sorted(set(re.findall(r'href="(/us/[^"#]*(?:offer|promo|deal|sale|details|bogo)[^"#]*)"', home, re.I)))
print("offer-like links on home:", links[:40])
for i, l in enumerate(links[:12]):
    t = get(SITE + l, f"offer_{i}.html")
    ctx(t, l, 15)
    time.sleep(2)
for i, l in enumerate(("/us/vs/sleepwear/pajamas", "/us/vs/sleepwear", "/us/offers", "/us/vs/offers-and-promotions")):
    t = get(SITE + l, f"cat_{i}.html")
    ctx(t, l, 20)
    time.sleep(2)

# The pajama offer: its official details text and the products its own collection page lists.
import asyncio
import vs_update as V
allpages = "".join(open(f"/tmp/vs/{f}", errors="ignore").read() for f in os.listdir("/tmp/vs") if f.endswith(".html"))
overlays = sorted(set(re.findall(r'(/us/overlay/[^"?]*(?:bogo|pj|pajama|sleep|offer|details)[^"?]*)', allpages, re.I)))
print("overlays:", overlays)
for i, o in enumerate(overlays[:10]):
    t = get(SITE + o + "?brand=vs", f"overlay_{i}.html")
    txt = re.sub(r"<[^>]+>", " ", t)
    for s in re.findall(r'"text":"([^"]{6,})"', t):
        print("   [overlay %s] %s" % (o, s[:600]))
    m = re.search(r"(?is)(buy one.{0,1500})", txt)
    if m:
        print("   [overlay text]", re.sub(r"\s+", " ", m.group(1))[:1500])
for page in ("/us/vs/sleepwear/offer?brand=vs",):
    try:
        cards = asyncio.run(V.rendered_cards(SITE + page))
        print("offer collection", page, len(cards), "cards")
        for c in cards:
            print("   card", c["id"], c["catalog"], "|", c["text"][:160])
    except Exception as e:  # noqa: BLE001
        print("offer collection FAIL", page, e)
