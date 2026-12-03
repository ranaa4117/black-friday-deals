#!/usr/bin/env python3
"""Snapchat Story images (1080 × 1920) for the discounted Victoria's Secret pajamas → self-portrait/snap/

Each image shows TWO different pajama products (each colour is its own product on the site, exactly like the
site's own cards), one above the other: the product's own photo stored on the site + its prices in SAR
(original crossed out, discounted price, discount %). The last product is shown alone when the count is odd.

Prices are exactly what customers see on the site: USD × the site's USD→SAR rate + the pajama amount (rounded),
the percentage from the original and discounted USD prices. Only colours that are available AND discounted right
now are included; a promotion that has ended is never advertised. The images are rebuilt automatically whenever
a price, discount, photo or availability changes (or one of the files is missing), and removed when nothing is
discounted any more. Admin page: "Snapchat Promotions — تصاميم السناب".
"""
import asyncio
import hashlib
import html
import json
import os
import sys
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "self-portrait")
OUT = os.path.join(ROOT, "snap")
INDEX = os.path.join(OUT, "index.json")
VS_ADD_PAJAMAS = 248          # same default the site uses for customers (index.html VS_ADD.pajamas)
W, H = 1080, 1920


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def promo_over(p):
    m = p.get("promo") or {}
    return bool(m.get("end")) and now() >= m["end"]


def items():
    vs = json.load(open(os.path.join(ROOT, "vs.json"), encoding="utf-8"))
    data = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
    rate = float(((data.get("meta") or {}).get("usdRate") or {}).get("value") or 3.75)
    out = []
    for p in vs.get("products", []):
        if p.get("cat") != "pajamas" or p.get("status") == "unavailable":
            continue
        over = promo_over(p)
        for v in p.get("variants", []):
            if not v.get("a"):
                continue
            rows = [r for r in v.get("sizes", []) if r.get("a")]
            if over:   # the temporary promotion has ended: those sizes are back at their regular price
                rows = [dict(r, p=r["c"]) if r.get("pr") else r for r in rows]
            if not rows:
                continue
            # the colour's own price on the site = the most common price among its available sizes
            cnt = {}
            for r in rows:
                cnt[(r["c"], r["p"])] = cnt.get((r["c"], r["p"]), 0) + 1
            (c, pr) = max(cnt.items(), key=lambda kv: kv[1])[0]
            if not (pr < c):
                continue
            out.append({"h": p["handle"], "title": p["title"], "color": v["color"], "image": v.get("image") or p.get("image"),
                        "usd": pr, "usdWas": c, "pct": round((1 - pr / c) * 100),
                        "now": round(pr * rate + VS_ADD_PAJAMAS), "was": round(c * rate + VS_ADD_PAJAMAS)})
    return out, rate


FONTS = ("https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;0,600;1,500"
         "&family=Jost:wght@300;400;500&family=Tajawal:wght@400;500&display=swap")
CONTACT_AR, CONTACT_NUM = "للطلبات والتواصل", "+966 59 404 8036"   # mandatory on every image


def big(img):
    return img.replace("/p/760x1013/", "/p/1520x2026/") if img else img


def framed(url):
    """The site's own product photo, unchanged except that its empty studio margin is trimmed so the pajama fills
    a 3:4 frame (colours, pattern and design untouched). Returns (data URI, background colour) or (None, None)."""
    import base64, io, urllib.request
    from PIL import Image, ImageChops
    raw = None
    for u in (big(url), url):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"})
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
            if len(raw) > 5000:
                break
        except Exception:  # noqa: BLE001
            raw = None
    if not raw:
        return None, None
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    bg = im.getpixel((2, 2))
    diff = ImageChops.difference(im, Image.new("RGB", im.size, bg)).convert("L").point(lambda v: 255 if v > 14 else 0)
    box = diff.getbbox()
    if box:
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        # 3:4 frame around the garment with a little air (7%)
        fh = max(bh, bw * 4 / 3) * 1.07
        fw = fh * 3 / 4
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        canvas = Image.new("RGB", (round(fw), round(fh)), bg)
        canvas.paste(im, (round(fw / 2 - cx), round(fh / 2 - cy)))
        im = canvas
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=94)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "#%02x%02x%02x" % bg


def section(it, solo):
    ih = 590 if not solo else 680
    iw = round(ih * 0.75)
    return f"""<section class="card{' solo' if solo else ''}" style="{'' if solo else f'height:{ih}px'}">
  <div class="ph" style="width:{iw}px;height:{ih}px;background:{it.get('_bg', '#f6f1f2')}"><img src="{it.get('_data') or html.escape(big(it['image']))}" data-small="{html.escape(it['image'])}"
       onerror="if(this.dataset.small&&this.src!==this.dataset.small){{this.src=this.dataset.small}}" alt=""></div>
  <div class="info">
    <h2>{html.escape(it['title'].replace(' Pajama Set', ''))}<span>Pajama Set</span></h2>
    <p class="col">{html.escape(it['color'])}</p>
    <div class="price">
      <p class="pct">{it['pct']}% OFF</p>
      <p class="now">{it['now']:,}<small>SAR</small></p>
      <p class="was"><s>{it['was']:,} SAR</s></p>
    </div>
  </div>
</section>"""


def page(pair):
    tall = len(pair) == 1
    body = "\n".join(section(it, tall) for it in pair)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="{FONTS}">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}px;height:{H}px;overflow:hidden}}
body{{background:#fbf2f4;font-family:Jost,'Helvetica Neue',Arial,sans-serif;color:#2a2124;
  display:flex;flex-direction:column;align-items:center}}
header{{margin-top:150px;text-align:center}}
header .brand{{font-family:Jost;font-weight:400;font-size:30px;letter-spacing:.46em;padding-left:.46em;color:#2a2124}}
header .rule{{width:56px;height:2px;background:#d9467c;margin:22px auto 18px}}
header .sub{{font-family:'Cormorant Garamond',Georgia,serif;font-style:italic;font-weight:500;font-size:46px;color:#5b4950}}
main{{width:960px;display:flex;flex-direction:column;gap:30px;margin-top:24px;height:{1524 - 314}px;justify-content:center}}
.contact{{position:absolute;left:0;right:0;top:1538px;text-align:center;font-family:Tajawal,'Noto Naskh Arabic',Arial,sans-serif;font-weight:500;font-size:36px;color:#4a3a40}}
.contact::before{{content:"";display:block;width:56px;height:2px;background:#d9467c;margin:0 auto 26px}}
.contact bdi{{font-family:Jost,Arial,sans-serif;font-weight:400;margin-right:14px}}
.card{{display:flex;background:#fff;border-radius:26px;overflow:hidden;border:1px solid #f1dde4}}
.ph{{flex:none;background:#f6f1f2}}
.ph img{{width:100%;height:100%;object-fit:cover;display:block}}

.info{{flex:1;padding:52px 40px 46px 44px;display:flex;flex-direction:column}}
h2{{font-family:'Cormorant Garamond',Georgia,serif;font-weight:600;font-size:46px;line-height:1.05;color:#2a2124}}
h2 span{{display:block;font-weight:500;font-style:italic;font-size:34px;color:#6d5a61;margin-top:8px}}
.col{{margin-top:18px;font-size:25px;font-weight:300;color:#7d6c72;line-height:1.25}}
.price{{margin-top:auto}}
.pct{{display:inline-block;background:#fde3ec;color:#c2275f;font-weight:500;font-size:30px;letter-spacing:.04em;
  padding:8px 18px;border-radius:999px}}
.now{{margin-top:18px;font-size:104px;line-height:1;font-weight:500;color:#d0306b;letter-spacing:-.01em}}
.now small{{font-size:32px;font-weight:400;margin-left:10px;letter-spacing:.06em}}
.was{{margin-top:14px;font-size:36px;font-weight:300;color:#9b8b91}}
.was s{{text-decoration-thickness:2px}}
.solo{{flex-direction:column;align-items:center;text-align:center;padding-top:36px}}
.solo .ph{{border-radius:18px;overflow:hidden}}
.solo .info{{padding:34px 40px 44px;align-items:center}}
.solo h2 span{{display:inline;margin:0 0 0 10px}}
.solo .col{{margin-top:10px}}
.solo .price{{margin-top:24px;display:flex;align-items:baseline;gap:26px;flex-wrap:wrap;justify-content:center}}
.solo .now{{margin-top:0;font-size:96px}}
.solo .was{{margin-top:0}}
</style></head><body>
<header><p class="brand">RAGHAD OUTLET</p><div class="rule"></div><p class="sub">Victoria's Secret Pajamas</p></header>
<main>{body}</main>
<p class="contact" dir="rtl">{CONTACT_AR} <bdi dir="ltr">{CONTACT_NUM}</bdi></p>
</body></html>"""


async def render(pages):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        pg = await b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        ok = []
        for name, htm in pages:
            await pg.set_content(htm, wait_until="networkidle", timeout=90000)
            await pg.evaluate("document.fonts.ready")
            for _ in range(20):   # every product photo must really be there (never publish an empty photo box)
                bad = await pg.evaluate("[...document.images].filter(i => !(i.complete && i.naturalWidth > 100)).length")
                if not bad:
                    break
                await pg.wait_for_timeout(1000)
            if bad:
                print("   photo did not load, image skipped:", name)
                ok.append((name, False))
                continue
            await pg.screenshot(path=os.path.join(OUT, name), type="jpeg", quality=93, clip={"x": 0, "y": 0, "width": W, "height": H})
            ok.append((name, True))
        await b.close()
        return ok


def main():
    os.makedirs(OUT, exist_ok=True)
    its, rate = items()
    sig = hashlib.sha1(json.dumps([its, 5], sort_keys=True).encode()).hexdigest()[:16]
    try:
        prev = json.load(open(INDEX, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        prev = {}
    have = all(os.path.exists(os.path.join(OUT, x["file"])) for x in prev.get("images", []))
    if prev.get("sig") == sig and have and os.environ.get("SNAP_FORCE") != "1":
        print("snap: nothing changed —", len(prev.get("images", [])), "images up to date")
        return
    pairs = [its[i:i + 2] for i in range(0, len(its), 2)]
    stamp = time.strftime("%m%d%H%M", time.gmtime())
    for it in its:
        try:
            it["_data"], it["_bg"] = framed(it["image"])
        except Exception as e:  # noqa: BLE001
            print("   photo framing failed (original photo used):", it["color"], e)
    pages = [(f"vs-pajamas-{stamp}-{i + 1:02d}.jpg", page(pr)) for i, pr in enumerate(pairs)]
    for it in its:
        it.pop("_data", None)
        it.pop("_bg", None)
    done = asyncio.run(render(pages)) if pages else []
    images = []
    for (name, ok), pr in zip(done, pairs):
        if ok:
            images.append({"file": name, "w": W, "h": H, "items": pr})
    missing = [x["title"] + " — " + x["color"] for (name, ok), pr in zip(done, pairs) if not ok for x in pr]
    if pages and not images:
        print("snap: no image could be made (photos did not load) — the previous images are kept")
        return
    keep = {x["file"] for x in images} | {"index.json"}
    for f in os.listdir(OUT):
        if f not in keep:
            os.remove(os.path.join(OUT, f))
    json.dump({"generatedAt": now(), "sig": sig, "rate": rate, "add": VS_ADD_PAJAMAS, "products": len(its),
               "images": images, "notMade": missing}, open(INDEX, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"snap: {len(its)} discounted pajama colours → {len(images)} images" + (f"; not made: {missing}" if missing else ""))


if __name__ == "__main__":
    sys.exit(main())
