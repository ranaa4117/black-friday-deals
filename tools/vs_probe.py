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

# The pajama offer in a real browser: its official "Details" text and the products its own collection lists.
import subprocess, asyncio
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"], check=False)
from playwright.async_api import async_playwright


async def browse():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = await b.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
                              viewport={"width": 1400, "height": 1000})
        await pg.goto(SITE + "/us/vs/sleepwear", wait_until="domcontentloaded", timeout=90000)
        await pg.wait_for_timeout(8000)
        for sel in ("a[href*='bogo-free-pjs']", "[href*='bogo-free-pjs']"):
            if await pg.locator(sel).count():
                await pg.locator(sel).first.click(force=True)
                await pg.wait_for_timeout(5000)
                break
        dlg = pg.locator("[role=dialog]")
        print("DETAILS:", re.sub(r"\s+", " ", (await dlg.first.inner_text()) if await dlg.count() else "(no dialog)")[:3000])
        await pg.screenshot(path="/tmp/vs/details.png")
        for page in ("/us/vs/sleepwear/offer?brand=vs", "/us/vs/sleepwear/pajamas?brand=vs"):
            await pg.goto(SITE + page, wait_until="domcontentloaded", timeout=90000)
            await pg.wait_for_timeout(7000)
            last = -1
            for _ in range(30):
                n = await pg.evaluate("document.querySelectorAll('a[href*=catalog]').length")
                if n == last:
                    break
                last = n
                await pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await pg.wait_for_timeout(2500)
            head = re.sub(r"\s+", " ", await pg.inner_text("main") if await pg.locator("main").count() else "")[:600]
            print("PAGE", page, "|", head)
            cards = await pg.evaluate("""() => { const o = [], s = new Set();
              document.querySelectorAll('a[href*="-catalog/"]').forEach(a => { const m = a.getAttribute('href').match(/catalog\\/(\\d+)/); if (!m) return;
                let el = a; for (let i = 0; i < 6 && el && !(el.innerText || '').match(/\\$\\d/); i++) el = el.parentElement;
                const t = el ? el.innerText.replace(/\\s+/g, ' ').trim() : ''; const k = m[1] + t.slice(0, 60); if (s.has(k)) return; s.add(k); o.push(m[1] + ' | ' + t.slice(0, 200)); });
              return o; }""")
            print("  cards:", len(cards))
            for c in cards:
                print("   card", c)
        await b.close()

try:
    asyncio.run(browse())
except Exception as e:  # noqa: BLE001
    print("BROWSER FAIL", e)
