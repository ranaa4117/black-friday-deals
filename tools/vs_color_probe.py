"""Diagnostics: why do Victoria's Secret pajama colours appear and disappear between checks?
Reads each pajama page several times and prints, per read, every colour (choice) on the page with the number of
sizes, available sizes and pictures, and whether the updater would keep it. Read-only: writes nothing."""
import collections
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vs_update as V  # noqa: E402

READS = int(os.environ.get("VS_PROBE_READS", "4"))
for pid, catalog, section, name in [t for t in V.FIXED if t[2] == "pajamas"]:
    seen = collections.defaultdict(list)
    for i in range(READS):
        try:
            pd = V.read_page(f"{V.SITE}/us/vs/{catalog}/{pid}")
        except Exception as e:  # noqa: BLE001
            print(pid, "read", i, "failed:", e)
            continue
        groups = [g for g in pd.values() if (g.get("shortDescription") or "").strip() == name]
        print(f"== {name} read {i}: groups on page {len(pd)}, matching {len(groups)}")
        for g in groups:
            for code, c in (g.get("choices") or {}).items():
                sizes = c.get("availableSizes") or {}
                imgs = c.get("images") or []
                gal = V.gallery_for(imgs, section)
                lab = (c.get("label") or code).strip()
                keep = bool(sizes) and bool(gal) and any((s.get("originalPriceNumerical")) for s in sizes.values())
                seen[lab].append(keep)
                print(f"   {lab:40} code={code} sizes={len(sizes)} avail={sum(1 for s in sizes.values() if s.get('isAvailable'))}"
                      f" imgs={len(imgs)} gal={len(gal)} keep={keep} keys={sorted(c.keys())[:12]}")
        time.sleep(20)
    print(f"## {name}: colours per read:", {k: v for k, v in seen.items()})
    flappers = [k for k, v in seen.items() if len(v) != READS or len(set(v)) > 1]
    print(f"## {name}: colours not stable across {READS} reads:", flappers)
