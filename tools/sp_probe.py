"""Diagnostics (read-only): which official Self-Portrait Spain feeds answer the update server right now.
Prints the HTTP status of each kind of request, a few times, so a store block (403) can be worked around safely."""
import time
import urllib.request
import urllib.error

S = "https://eu.self-portrait.com/es-es"
UA = "Mozilla/5.0 (personal sale tracker; github.com/ranaa4117/black-friday-deals)"
URLS = [
    S + "/collections/sale-midi-dresses/products.json?limit=250&page=1",
    S + "/collections/sale-midi-dresses/products.json",
    S + "/collections/sale-midi-dresses/products.json?limit=50&page=1",
    S + "/collections/sale-midi-dresses",
    S + "/collections/sale-midi-dresses.atom",
    S + "/collections/sale-midi-dresses.json",
    S + "/products/rs25-bordeaux-velvet-midi-dress.js",
    S + "/products/rs25-bordeaux-velvet-midi-dress.json",
    S + "/products.json?limit=10",
    S + "/sitemap.xml",
]
for rnd in range(3):
    for u in URLS:
        for acc in ("application/json", "text/html"):
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": acc})
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    b = r.read()
                    print(rnd, 200, acc[:9], len(b), u)
            except urllib.error.HTTPError as e:
                print(rnd, e.code, acc[:9], dict(e.headers).get("Server"), dict(e.headers).get("cf-mitigated") or dict(e.headers).get("Cf-Mitigated"), u)
            except Exception as e:  # noqa: BLE001
                print(rnd, "ERR", acc[:9], e, u)
            time.sleep(3)
    time.sleep(30)
