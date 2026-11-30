"""Build reference/cdt_layouts.json from the XDF name lists and the corpus survey.

Selection rules (per version string, from cdt_corpus.json):
  CONFIRMED  every code equals the XDF-validated reference sequence (eq == 1.0)
  DERIVED    same length and >= 0.93 of codes equal with the mismatches at
             identical positions (same names, re-numbered codes), or the
             551M/L case: LCS shows the sequence is G minus three named paths
Everything else is left out (unknown name set).
"""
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
def xdf_entries(xdf):
    e = [x for x in J[xdf]["entries"] if x["bits"] == 16]; e.sort(key=lambda x: x["addr"]); return e

LISTS = {}
DESC = {}
for lid, xdf in [("hs", "06A906032HS.xdf"), ("cb", "8N0906018CB.xdf"), ("g", "8D0907551G.xdf"),
                 ("f", "8D0907551F.xdf"), ("r", "4Z7907551R.xdf")]:
    ents = xdf_entries(xdf)
    LISTS[lid] = [e["title"] for e in ents]
    for e in ents:
        DESC.setdefault(e["title"], e["desc"].replace("&#x00DC;", "Ü").replace("&#x00FC;", "ü").replace("&#x00DF;", "ß").replace("&#x00E4;", "ä").replace("&#x00F6;", "ö").replace("&gt;", ">"))
# 551M/L: G minus three paths (LCS 177/180, exact order)
LISTS["m"] = [n for n in LISTS["g"] if n not in ("CDTSGEEW", "CDTWFS", "CDTWFSRC")]
REF_WORDS = {"hs": words(rom("adam.bin"), 0x13c3c, 145),
             "cb": words(rom("06A906032DL_0261206890_v360227_MT_OEM.bin"), 0x13c16, 155),
             "g": words(rom("8D0907551G-0001"), 0x1382c, 180),
             "f": words(rom("8D0907551F.bin"), 0x13a2c, 167),
             "r": words(rom("allroad 2.7T BEL 250HP 4Z7907551R.ori"), 0x1ce0a, 177)}
m_words = words(rom("8D0907551M-0001"), 0x137d4, 177)
assert m_words[0] == 0 and m_words[-1] == 0
# verify the m derivation: M words == G words with the three removed
g_names = LISTS["g"]; gw = REF_WORDS["g"]
assert m_words == [w for n, w in zip(g_names, gw) if n not in ("CDTSGEEW", "CDTWFS", "CDTWFSRC")], "551M derivation failed"
REF_WORDS["m"] = m_words

builds = {}
for vs, info in K.items():
    lid, eq, end_ok, cand = info["ref"], info["eq"], info["end_ok"], info["words"]
    if "start_conflict" in info: continue
    ref = REF_WORDS[lid]
    if vs == "41/1/ME7.5/51/4019.02//24C/Dst03o/030702":
        # the first corpus file of this build is a Unitronic tune with zeroed paths:
        # take the codes from the stock Seat MJ file instead
        cand = words(rom("Seat_Seat leon 1.8T AUQ 180HP"), 0x13be8, 145)
        assert cand == REF_WORDS["hs"]
        lid, eq, end_ok = "hs", 1.0, True
    if eq == 1.0 and end_ok:
        conf = "CONFIRMED"; codes = cand
    elif end_ok and len(cand) == len(ref) and eq >= 0.93 and cand[0] == 0 and cand[-1] == 0:
        conf = "DERIVED"; codes = cand
    elif vs.startswith("40/1/ME7.1/5/6005.01//22m/Dst") and info["start"] == 0x137d4:
        w = words(rom([f for f in ALL if "8D0907551M-0001" in f][0] and "8D0907551M-0001"), 0x137d4, 177) if False else None
        # the M group: verify this build's words equal the m reference
        pn = info["part_numbers"][0]
        d = rom(pn) if pn != "8D0907551M" else rom("8D0907551M-0001")
        cw = words(d, 0x137d4, 177)
        if cw != m_words: continue
        lid, conf, codes = "m", "DERIVED", cw
    else:
        continue
    if any(c == 0 for c in codes[1:-1]):
        print("skip (zero inside):", vs); continue
    builds[vs] = {"start": info["start"], "list": lid, "confidence": conf,
                  "part_numbers": sorted(p for p in info["part_numbers"] if p),
                  "codes": codes}
out = {"_about": "ME7 fault-path code table (CDT*, 'Codewort Tester'): sorted-by-name 16-bit words, "
                 "CDTAAA=0 first, CDTZZZ=0 last. Per build: file offset of CDTAAA, the name list, and the "
                 "stock codes read from the corpus. Source: docs/me7_cdt_fault_path_block.md.",
       "lists": LISTS, "descriptions": DESC, "builds": builds}
os.makedirs(r"D:\repos\MeSevenTool\reference", exist_ok=True)
json.dump(out, open(r"D:\repos\MeSevenTool\reference\cdt_layouts.json", "w", encoding="utf-8"), indent=0, ensure_ascii=False)
print(len(builds), "builds;", sum(1 for b in builds.values() if b["confidence"] == "CONFIRMED"), "confirmed")
for vs, b in sorted(builds.items(), key=lambda kv: (kv[1]["list"], kv[0])):
    print(f"| `{vs}` | {', '.join(b['part_numbers'])} | {b['start']:#07X} | {b['list']} ({len(LISTS[b['list']])}) | {b['confidence']} |")
