#!/usr/bin/env python3
"""Copies of the site's own Victoria's Secret product photos, kept with the website's own files
(self-portrait/snapimg/), so the Admin page's Snapchat design tool can draw them into downloadable images.
(Victoria's Secret's photo server does not allow a web page to use its photos inside a drawing; the photos the
site already shows are copied unchanged — one main photo per colour.) Only missing photos are downloaded;
photos no longer used by any product are removed."""
import hashlib
import io
import json
import os
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "self-portrait")
OUT = os.path.join(ROOT, "snapimg")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def wanted():
    vs = json.load(open(os.path.join(ROOT, "vs.json"), encoding="utf-8"))
    urls = []
    for p in vs.get("products", []):
        if p.get("image"):
            urls.append(p["image"])
        for v in p.get("variants", []):
            if v.get("image"):
                urls.append(v["image"])
    return list(dict.fromkeys(urls))


def main():
    from PIL import Image
    os.makedirs(OUT, exist_ok=True)
    try:
        idx = json.load(open(os.path.join(OUT, "index.json"), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        idx = {}
    urls = wanted()
    new, failed = 0, 0
    out = {}
    for u in urls:
        name = hashlib.sha1(u.encode()).hexdigest()[:16] + ".jpg"
        out[u] = name
        if idx.get(u) == name and os.path.exists(os.path.join(OUT, name)):
            continue
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "image/jpeg,image/png,image/*;q=0.8"})
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im.save(os.path.join(OUT, name), "JPEG", quality=92)
            new += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            out.pop(u, None)
            if idx.get(u) and os.path.exists(os.path.join(OUT, idx[u])):
                out[u] = idx[u]            # keep the last good copy
            print("   photo copy failed:", u, e)
    keep = set(out.values()) | {"index.json"}
    for f in os.listdir(OUT):
        if f not in keep:
            os.remove(os.path.join(OUT, f))
    json.dump(out, open(os.path.join(OUT, "index.json"), "w", encoding="utf-8"), separators=(",", ":"))
    print(f"snapimg: {len(out)} photos ({new} new, {failed} failed)")


if __name__ == "__main__":
    main()
