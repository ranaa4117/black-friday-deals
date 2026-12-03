#!/usr/bin/env python3
"""End-to-end test of Admin → Snapchat Promotions → Create Snapchat Design on the LIVE site, in a real browser:
pick products from several brands, generate, download every PNG and the ZIP; saves them for checking (debug branch)."""
import asyncio, io, os, re, sys, zipfile
from playwright.async_api import async_playwright
SITE = os.environ.get("SITE", "https://ranaa4117.github.io/black-friday-deals/self-portrait/")
H = "d6f7961e955b42afb04e910ef174ce7b82af4efe180a05605bc68aee28cadc55"
PICK = ["Victoria's Secret", "Self-Portrait", "Mac Duggal", "ELISABETTA FRANCHI", "Lauren Ralph Lauren", "Steve Madden", "HUDA BEAUTY", "NARS", "Charlotte Tilbury", "Victoria's Secret"]
os.makedirs("/tmp/sg", exist_ok=True)
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(accept_downloads=True, viewport={"width": 1300, "height": 1000})
        pg = await ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.add_init_script(f"localStorage.setItem('sp-unlock','{H}')")
        await pg.goto(SITE + "#admin-snap", wait_until="networkidle", timeout=120000); await pg.wait_for_timeout(4000)
        print("version", await pg.evaluate("APP_VERSION"))
        await pg.click("#sgOpen"); await pg.wait_for_timeout(6000)
        print("catalog:", await pg.inner_text(".sgpick > p.small"))
        print("flagged (photo blocked / missing):", await pg.locator(".sgrow.bad").count())
        used = {}
        for br in PICK:
            await pg.select_option("#sgBrand", br); await pg.wait_for_timeout(600)
            if br in ("Victoria's Secret",):
                await pg.check("#sgDisc"); await pg.wait_for_timeout(500)
            rows = pg.locator("[data-sgk]:not([disabled]):not(:checked)")
            n = used.get(br, 0)
            if await rows.count() > n:
                await rows.nth(n).check(); used[br] = n + 1; await pg.wait_for_timeout(300)
            if await pg.locator("#sgDisc:checked").count():
                await pg.uncheck("#sgDisc"); await pg.wait_for_timeout(300)
        print("selected:", await pg.inner_text(".sgside h5"))
        print(await pg.inner_text(".sgsel"))
        await pg.click("#sgGo")
        for _ in range(120):
            await pg.wait_for_timeout(1000)
            if not await pg.locator("#sgGo[disabled]").count():
                break
        print("result:", await pg.inner_text(".sgopts p.small:last-child"))
        async with pg.expect_download() as d:
            await pg.click("#sgAll")
        z = await d.value; await z.save_as("/tmp/sg/all.zip")
        zz = zipfile.ZipFile("/tmp/sg/all.zip")
        for nm in zz.namelist():
            open("/tmp/sg/" + nm, "wb").write(zz.read(nm))
        from PIL import Image
        print("zip:", [(nm, Image.open(io.BytesIO(zz.read(nm))).size) for nm in zz.namelist()])
        await pg.screenshot(path="/tmp/sg/ui.png", full_page=False)
        print("errors:", errs)
        await b.close()
asyncio.run(main())
