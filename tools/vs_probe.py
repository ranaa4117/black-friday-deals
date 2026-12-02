#!/usr/bin/env python3
"""Victoria's Secret diagnostics (prints only + saves raw answers to /tmp/vs for the debug branch).
Reads each product's data from the store's own product API (the same call its product page makes)."""
import os, re, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sp_update as u
os.makedirs("/tmp/vs", exist_ok=True)
SITE = "https://www.victoriassecret.com"
for pid, cat in (("5000012041", "sleepwear-and-lingerie-catalog"), ("5000011934", "accessories-catalog"), ("5000008347", "sleepwear-and-lingerie-catalog")):
    try:
        h = u.fetch(f"{SITE}/us/vs/{cat}/{pid}", accept="text/html")
    except Exception as e:  # noqa: BLE001
        print("page FAIL", pid, e); continue
    open(f"/tmp/vs/p_{pid}.html", "w").write(h)
    t = re.search(r"<title[^>]*>(.*?)</title>", h, re.S)
    print("page", pid, len(h), t.group(1)[:90] if t else "-")
    m = re.search(r'"key":"productPageInstance".*?"version":"(v\d+)","path":"([^"]+)"', h)
    print("   api:", m.groups() if m else None)
    paths = [m.group(1) + "/" + m.group(2)] if m else []
    paths.append(f"v37/page/{pid}?isWishlistEnabled=true")
    for pth in paths:
        url = "https://api.victoriassecret.com/products/" + pth.replace("\\u0026", "&")
        try:
            a = u.fetch(url + "&activeCountry=US&brand=vs&platform=web&isDomestic=true")
            open(f"/tmp/vs/api_{pid}.json", "w").write(a)
            d = json.loads(a)
            print("   API OK", url, len(a), list(d.keys())[:12] if isinstance(d, dict) else type(d))
            print("   ", a[:1500])
            break
        except Exception as e:  # noqa: BLE001
            print("   API FAIL", url, e)
    time.sleep(2)
