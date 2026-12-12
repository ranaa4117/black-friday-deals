"""Diagnostics (read-only): save the official Self-Portrait Spain pages the update server can open (as a shopper's
browser asks for them: Accept text/html) to /tmp/sp, so the product data they carry can be inspected."""
import os
import time
import urllib.request
import urllib.error

S = "https://eu.self-portrait.com/es-es"
UA = "Mozilla/5.0 (personal sale tracker; github.com/ranaa4117/black-friday-deals)"
OUT = "/tmp/sp"
os.makedirs(OUT, exist_ok=True)
URLS = [("midi-p1", S + "/collections/sale-midi-dresses"), ("midi-p2", S + "/collections/sale-midi-dresses?page=2"),
        ("maxi-p1", S + "/collections/sale-maxi-dresses"), ("bags-p1", S + "/collections/sale-handbags"),
        ("prod", S + "/products/rs25-bordeaux-velvet-midi-dress"),
        ("prod-q", S + "/products/rs25-bordeaux-velvet-midi-dress?view=json")]
for name, u in URLS:
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            b = r.read()
            open(os.path.join(OUT, name + ".html"), "wb").write(b)
            print(200, len(b), r.geturl(), u)
    except urllib.error.HTTPError as e:
        print(e.code, u)
    except Exception as e:  # noqa: BLE001
        print("ERR", e, u)
    time.sleep(3)
