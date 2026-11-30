"""Stock values of the CDT block in the XDF's own ROM, name-set comparison
between XDFs, and the bytes around the block start (anchor candidates)."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import json, glob, os, struct
J = json.load(open(_os.path.join(WORK, "cdt_xdf.json")))
C = r"D:\ME7_corpus"

def find_rom(pn):
    hits = [f for f in glob.glob(C + r"\**\*", recursive=True)
            if pn.lower() in os.path.basename(f).lower() and f.lower().endswith((".bin", ".ori"))
            and os.path.getsize(f) == 0x100000]
    return hits

XDF_ROM = {"06A906032HS.xdf": "06A906032HS", "8N0906018CB.xdf": "8N0906018CB",
           "8D0907551G.xdf": "8D0907551G", "8D0907551F.xdf": "8D0907551F",
           "4Z7907551R.xdf": "4Z7907551R"}

blocks = {}
for xdf, pn in XDF_ROM.items():
    ents = [e for e in J[xdf]["entries"] if e["bits"] == 16]
    ents.sort(key=lambda e: e["addr"])
    blocks[xdf] = ents
    roms = find_rom(pn)
    print(f"\n=== {xdf}: {len(ents)} 16-bit entries {ents[0]['addr']:#x}..{ents[-1]['addr']:#x}; ROMs: {[os.path.basename(r) for r in roms][:4]}")
    # stride check
    strides = {ents[i+1]["addr"] - ents[i]["addr"] for i in range(len(ents)-1)}
    names = [e["title"] for e in ents]
    print("  strides:", sorted(strides), " sorted-by-name:", names == sorted(names, key=str.upper))
    if not roms: continue
    d = open(roms[0], "rb").read()
    zeros, nonzero = [], []
    for e in ents:
        v = struct.unpack_from("<H", d, e["addr"])[0]
        (zeros if v == 0 else nonzero).append((e["title"], v, e["desc"][:50]))
    print(f"  stock: {len(nonzero)} non-zero, {len(zeros)} zero")
    print("  first 12 non-zero:", [(n, f"{v:#06x}", v) for n, v, _ in nonzero[:12]])
    print("  zero entries:", [n for n, _, _ in zeros])
    a0 = ents[0]["addr"]
    print(f"  32 bytes before block @{a0:#x}: {d[a0-32:a0].hex()}")
    print(f"  first 16 bytes of block: {d[a0:a0+16].hex()}")
    aZ = ents[-1]["addr"]
    print(f"  CDTZZZ word {struct.unpack_from('<H', d, aZ)[0]:#06x}; 16 bytes after: {d[aZ+2:aZ+18].hex()}")

# name-set comparison
ref = set(e["title"] for e in blocks["06A906032HS.xdf"])
for xdf, ents in blocks.items():
    s = set(e["title"] for e in ents)
    print(f"\n{xdf}: {len(s)} names; not in HS: {sorted(s - ref)}; HS-only: {sorted(ref - s)}")
