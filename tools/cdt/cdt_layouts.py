"""Per-version-string CDT block survey: start, code words, best-fitting name list,
factory-disabled (>= 0xFF00) entries.  Writes cdt_corpus.json."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import json, glob, os, re, struct, sys
from collections import defaultdict
sys.path.insert(0, r"D:\repos\MeSevenTool")
from meseventool.rom import ROMImage
from meseventool.ecu_id import identify
SCR = WORK
J = json.load(open(_os.path.join(SCR, "cdt_xdf.json")))
C = r"D:\ME7_corpus"
ALL = [f for f in glob.glob(C + r"\**\*", recursive=True)
       if f.lower().endswith((".bin", ".ori")) and os.path.getsize(f) == 0x100000]
def rom(sub): return open([f for f in ALL if sub.lower() in os.path.basename(f).lower()][0], "rb").read()
def words(d, start, n): return [struct.unpack_from("<H", d, start + 2 * i)[0] for i in range(n)]
def names(xdf):
    e = [x for x in J[xdf]["entries"] if x["bits"] == 16]; e.sort(key=lambda x: x["addr"]); return [x["title"] for x in e]

# reference sequences (incl. CDTAAA..CDTZZZ) validated against XDF+ROM pairs / cross-checks
REFS = {
    "hs":  (names("06A906032HS.xdf"), words(rom("adam.bin"), 0x13c3c, 145)),
    "cb":  (names("8N0906018CB.xdf"), words(rom("06A906032DL_0261206890_v360227_MT_OEM.bin"), 0x13c16, 155)),
    "g":   (names("8D0907551G.xdf"),  words(rom("8D0907551G-0001"), 0x1382c, 180)),
    "f":   (names("8D0907551F.xdf"),  words(rom("8D0907551F.bin"), 0x13a2c, 167)),
    "r":   (names("4Z7907551R.xdf"),  words(rom("allroad 2.7T BEL 250HP 4Z7907551R.ori"), 0x1ce0a, 177)),
}
for k, (n, w) in REFS.items():
    assert len(n) == len(w) and w[0] == 0 and w[-1] == 0, (k, len(n), len(w), w[0], w[-1])

pat = re.compile(rb'(?:[\x00-\xff]\x03){8}\x00{10}', re.S)
out = {}
rows = defaultdict(list)
for f in ALL:
    d = open(f, "rb").read()
    hits = [m.end() - 2 for m in pat.finditer(d)]
    try:
        i = identify(ROMImage.load(f)); vs, pn = i.version_string, i.part_number
    except Exception:
        continue
    key = vs
    if len(hits) != 1:
        rows[key].append((pn, os.path.basename(f)[:28], f"hits={len(hits)}", "", "", ""))
        continue
    s = hits[0]
    best = None
    for k, (n, w) in REFS.items():
        cand = words(d, s, len(w))
        eq = sum(1 for a, b in zip(cand, w) if a == b) / len(w)
        endok = cand[-1] == 0
        if best is None or (eq, endok) > (best[1], best[2]):
            best = (k, eq, endok, cand)
    k, eq, endok, cand = best
    ff = [(REFS[k][0][j], f"{v:#06x}") for j, v in enumerate(cand) if v >= 0xFF00]
    zeros = [REFS[k][0][j] for j, v in enumerate(cand) if v == 0 and 0 < j < len(cand) - 1]
    rows[key].append((pn, os.path.basename(f)[:28], f"start={s:#07x}", f"{k}:{eq:.2f}{'' if endok else ' END?'}", f"ff={ff}" if ff else "", f"zero={zeros}" if zeros else ""))
    out.setdefault(key, {"part_numbers": set(), "start": s, "ref": k, "eq": round(eq, 3), "end_ok": endok,
                         "words": cand, "ff": ff, "zeros": zeros, "file": f})
    out[key]["part_numbers"].add(pn)
    if out[key]["start"] != s: out[key]["start_conflict"] = True
for k in out: out[k]["part_numbers"] = sorted(out[k]["part_numbers"])
json.dump(out, open(_os.path.join(SCR, "cdt_corpus.json"), "w"), indent=1)
for vs in sorted(rows):
    r = rows[vs]
    uniq = sorted({(x[2], x[3], x[4], x[5]) for x in r})
    print(f"{vs:48s} n={len(r):2d} {sorted({x[0] for x in r})[:4]}")
    for u in uniq: print("      ", " ".join(x for x in u if x))
