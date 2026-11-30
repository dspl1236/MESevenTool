"""Extract every CDT* / fault-path constant from each XDF into one JSON."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import re, json, glob, os
D = r"D:\ME7_corpus\s4wiki\defs"
out = {}
for f in sorted(glob.glob(os.path.join(D, "*.xdf"))):
    raw = open(f, "rb").read()
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s = raw.decode("cp1252", "replace")
    base = re.search(r'<BASEOFFSET\s+offset="(0x[0-9A-Fa-f]+|\d+)"\s+subtract="(\d)"', s)
    base_off = int(base.group(1), 0) if base else 0
    base_sub = base.group(2) if base else "0"
    ents = []
    for m in re.finditer(r'<XDFCONSTANT uniqueid="([^"]+)">(.*?)</XDFCONSTANT>', s, re.S):
        body = m.group(2)
        t = re.search(r'<title>(.*?)</title>', body, re.S)
        if not t: continue
        title = t.group(1).strip()
        if not title.upper().startswith("CDT"): continue
        d = re.search(r'<description>(.*?)</description>', body, re.S)
        e = re.search(r'mmedaddress="(0x[0-9A-Fa-f]+)"\s+mmedelementsizebits="(\d+)"', body)
        flags = re.search(r'mmedtypeflags="(0x[0-9A-Fa-f]+)"', body)
        eq = re.search(r'<MATH equation="([^"]*)"', body)
        ents.append(dict(title=title, desc=(d.group(1).strip() if d else ""),
                         addr=int(e.group(1), 16) if e else None,
                         bits=int(e.group(2)) if e else None,
                         flags=flags.group(1) if flags else "", eq=eq.group(1) if eq else ""))
    if ents:
        ents.sort(key=lambda x: (x["addr"] or 0))
        out[os.path.basename(f)] = dict(base_offset=base_off, base_subtract=base_sub, entries=ents)
json.dump(out, open(_os.path.join(WORK, "cdt_xdf.json"), "w"), indent=1)
for k, v in out.items():
    a = [e["addr"] for e in v["entries"] if e["addr"] is not None]
    bits = sorted({e["bits"] for e in v["entries"]})
    flags = sorted({e["flags"] for e in v["entries"]})
    print(f"{k:28s} base={v['base_offset']:#x}/{v['base_subtract']} n={len(a):3d} range={min(a):#07x}-{max(a):#07x} bits={bits} flags={flags}")
KEY = ["CDTVFZ", "CDTBREMS", "CDTKUPPL", "CDTCINS", "CDTCAS", "CDTWFS", "CDTKS1", "CDTDVE"]
print()
print("name      " + " ".join(f"{k[:12]:>12s}" for k in out))
for n in KEY:
    row = []
    for k, v in out.items():
        hit = [e for e in v["entries"] if e["title"].upper() == n]
        row.append(f"{hit[0]['addr']:#07x}" if hit else "-")
    print(f"{n:10s}" + " ".join(f"{x:>12s}" for x in row))
print()
# distinct description vocab to understand values
hs = out.get("06A906032HS.xdf", {}).get("entries", [])
for e in hs[:6] + hs[-3:]:
    print(e)
