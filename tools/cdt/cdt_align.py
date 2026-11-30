"""1: Unitronic tune vs stock MJ word diff (hs names). 2: 8E0909518AN FFFF words in context.
3: LCS alignment of unmatched builds' code sequences against the nearest reference name list."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import json, glob, os, struct, sys
sys.path.insert(0, r"D:\repos\MeSevenTool")
SCR = WORK
J = json.load(open(_os.path.join(SCR, "cdt_xdf.json"))); K = json.load(open(_os.path.join(SCR, "cdt_corpus.json")))
C = r"D:\ME7_corpus"
ALL = [f for f in glob.glob(C + r"\**\*", recursive=True) if f.lower().endswith((".bin", ".ori")) and os.path.getsize(f) == 0x100000]
def rom(sub): return open([f for f in ALL if sub.lower() in os.path.basename(f).lower()][0], "rb").read()
def words(d, start, n): return [struct.unpack_from("<H", d, start + 2 * i)[0] for i in range(n)]
def names(xdf):
    e = [x for x in J[xdf]["entries"] if x["bits"] == 16]; e.sort(key=lambda x: x["addr"]); return [x["title"] for x in e]
REFS = {"hs": (names("06A906032HS.xdf"), words(rom("adam.bin"), 0x13c3c, 145)),
        "cb": (names("8N0906018CB.xdf"), words(rom("06A906032DL_0261206890_v360227_MT_OEM.bin"), 0x13c16, 155)),
        "g":  (names("8D0907551G.xdf"), words(rom("8D0907551G-0001"), 0x1382c, 180)),
        "f":  (names("8D0907551F.xdf"), words(rom("8D0907551F.bin"), 0x13a2c, 167)),
        "r":  (names("4Z7907551R.xdf"), words(rom("allroad 2.7T BEL 250HP 4Z7907551R.ori"), 0x1ce0a, 177))}

print("=== 1: Unitronic 630HN vs stock MJ (same build 41/1/ME7.5/51/4019.02//24C/Dst03o/030702) ===")
st = words(rom("Seat_Seat leon 1.8T AUQ 180HP"), 0x13be8, 145); tu = words(rom("uni 630HN.bin"), 0x13be8, 145)
hsn = REFS["hs"][0]
for i, (a, b) in enumerate(zip(st, tu)):
    if a != b: print(f"   {hsn[i]:10s} {a:#06x} -> {b:#06x}")
print("   stock == HS reference:", st == REFS["hs"][1])

print("\n=== 2: 8E0909518AN words around the FFFF entries ===")
d = rom("Audi_Audi A4 1.8T 190HP 8E0909"); s = 0x1cf92
ws = words(d, s, 200)
print("   ", " ".join(f"{v:04x}" for v in ws[:60]))
print("   ", " ".join(f"{v:04x}" for v in ws[60:120]))
print("   ", " ".join(f"{v:04x}" for v in ws[120:200]))

print("\n=== 3: LCS alignment of each unmatched build against its best reference ===")
def lcs_align(seq, ref):
    n, m = len(seq), len(ref)
    L = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            L[i][j] = L[i + 1][j + 1] + 1 if seq[i] == ref[j] else max(L[i + 1][j], L[i][j + 1])
    i = j = 0; pairs = []
    while i < n and j < m:
        if seq[i] == ref[j]: pairs.append((i, j)); i += 1; j += 1
        elif L[i + 1][j] >= L[i][j + 1]: i += 1
        else: j += 1
    return pairs
for vs, info in sorted(K.items()):
    if info["eq"] >= 0.99 and info["end_ok"]: continue
    d = rom(os.path.basename([f for f in ALL if any(pn and pn in f for pn in info["part_numbers"])][0]) if False else None) if False else None
    seq = info["words"]
    # take a longer window than the reference to allow for extra entries
    best = None
    for k, (rn, rw) in REFS.items():
        pairs = lcs_align(seq[:len(rw) + 12], rw)
        if best is None or len(pairs) > len(best[1]): best = (k, pairs)
    k, pairs = best
    rn, rw = REFS[k]
    matched_ref = {j for _, j in pairs}
    unmatched_ref = [rn[j] for j in range(len(rn)) if j not in matched_ref]
    matched_seq = {i for i, _ in pairs}
    extra_seq = [i for i in range(len(seq[:len(rw) + 12])) if i not in matched_seq]
    print(f"{vs:46s} {info['part_numbers'][:3]} start={info['start']:#07x} ref={k} eq={info['eq']} lcs={len(pairs)}/{len(rw)} "
          f"ref-names-unmatched={unmatched_ref[:8]}{'…' if len(unmatched_ref) > 8 else ''} extra-seq-idx={extra_seq[:8]}")
