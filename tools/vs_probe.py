#!/usr/bin/env python3
"""Victoria's Secret diagnostics (prints only): where the official site lists scarves, and what each card says."""
import asyncio, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vs_update as V
from playwright.async_api import async_playwright

PAGES = ["/us/vs/accessories", "/us/vs/accessories/scarves", "/us/vs/accessories/cold-weather", "/us/vs/accessories/scarves-hats-gloves",
         "/us/vs/accessories/hats-scarves-gloves", "/us/vs/gifts/accessories", "/us/search?q=scarf", "/us/search?q=scarves"]


async def go():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = await b.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", viewport={"width": 1400, "height": 1000})
        for path in PAGES:
            try:
                r = await pg.goto(V.SITE + path, wait_until="domcontentloaded", timeout=90000)
                await pg.wait_for_timeout(7000)
                for _ in range(8):
                    await pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); await pg.wait_for_timeout(1500)
                title = await pg.title()
                links = await pg.evaluate("""() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).filter(h => /scarf|scarves|cold-weather|accessor/i.test(h)))].slice(0, 30)""")
                cards = await pg.evaluate("""() => { const o = [], s = new Set();
                  document.querySelectorAll('a[href*="-catalog/"]').forEach(a => { const m = a.getAttribute('href').match(/\\/([\\w-]+-catalog)\\/(\\d+)/); if (!m || s.has(m[2])) return; s.add(m[2]);
                    let el = a; for (let i = 0; i < 6 && el && !(el.innerText || '').match(/\\$\\d/); i++) el = el.parentElement;
                    o.push(m[1] + '/' + m[2] + ' | ' + (el ? el.innerText.replace(/\\s+/g, ' ').trim().slice(0, 150) : '')); }); return o; }""")
                print("PAGE", path, r.status if r else "-", "|", title[:80], "| cards", len(cards))
                print("   links:", links)
                for c in cards:
                    if re.search(r"(?i)scarf|scarves|wrap|shawl", c):
                        print("   SCARF?", c)
            except Exception as e:  # noqa: BLE001
                print("PAGE FAIL", path, e)
        await b.close()

asyncio.run(go())
