#!/usr/bin/env python3
"""Can the site's server read Bloomingdale's US (plain request and real browser)? Prints only."""
import asyncio, re, urllib.request
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
URLS = ["https://www.bloomingdales.com/", "https://www.bloomingdales.com/shop/search?keyword=ralph%20lauren%20pajamas",
        "https://www.bloomingdales.com/shop/search?keyword=ralph%20lauren%20robe"]
for u in URLS:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-US"}), timeout=30)
        b = r.read().decode("utf-8", "ignore")
        print("PLAIN", r.status, len(b), u, "| title:", (re.search(r"<title>(.*?)</title>", b, re.S) or [None, "-"])[1][:80])
    except Exception as e:  # noqa: BLE001
        print("PLAIN FAIL", u, str(e)[:120])
from playwright.async_api import async_playwright
async def go():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = await b.new_page(user_agent=UA, viewport={"width": 1400, "height": 1000})
        for u in URLS[1:]:
            try:
                r = await pg.goto(u, wait_until="domcontentloaded", timeout=90000)
                await pg.wait_for_timeout(9000)
                t = await pg.title()
                txt = (await pg.inner_text("body"))[:400].replace("\n", " ")
                prods = await pg.evaluate("[...new Set([...document.querySelectorAll('a[href*=\"/shop/product/\"]')].map(a=>a.getAttribute('href').split('?')[0]))].slice(0,40)")
                print("BROWSER", r.status if r else "-", u, "|", t[:80], "| products", len(prods))
                print("   text:", txt[:300])
                for x in prods[:25]: print("   ", x)
            except Exception as e:  # noqa: BLE001
                print("BROWSER FAIL", u, str(e)[:150])
        await b.close()
asyncio.run(go())
