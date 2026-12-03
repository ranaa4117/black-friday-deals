#!/usr/bin/env python3
"""Which product-photo servers let the Admin page draw their photos into a downloadable image (CORS)?
Direct, and through public image relays. Prints only."""
import json, os, urllib.parse, urllib.request
U = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cors_urls.json")))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
def get(u):
    r = urllib.request.Request(u, headers={"User-Agent": UA, "Origin": "https://raghad-outlet.pages.dev", "Accept": "image/avif,image/webp,image/*,*/*"})
    try:
        with urllib.request.urlopen(r, timeout=30) as x:
            b = x.read()
            return x.status, x.headers.get("Access-Control-Allow-Origin"), x.headers.get("Content-Type"), len(b)
    except Exception as e:  # noqa: BLE001
        return "ERR " + str(e)[:80], None, None, 0
for k, u in U.items():
    print(k, "direct:", get(u))
    for relay in ("https://wsrv.nl/?url=", "https://images.weserv.nl/?url="):
        print("   ", relay[:22], get(relay + urllib.parse.quote(u, safe="") + "&w=1200&output=jpg"))
