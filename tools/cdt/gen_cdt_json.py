"""Build reference/cdt_layouts.json from the XDF name lists and the corpus survey.

Selection rules (per version string, from cdt_corpus.json):
  CONFIRMED  every code equals the XDF-validated reference sequence (eq == 1.0)
  DERIVED    same length and >= 0.93 of codes equal with the mismatches at
             identical positions (same names, re-numbered codes), or the
             551M/L case: LCS shows the sequence is G minus three named paths,
             or (2026-11-30) a reference sequence with exactly one word
             inserted: every other code equal and in order, CDTZZZ one slot
             later.  The inserted name is taken from the other lists when
             exactly one known name sorts into the gap and carries that code
             there (8D0907551Q: CDTTOL); otherwise the slot is recorded as
             "<previous name>+?" so the offsets of the named entries are right.
Stock zeros inside a table are allowed only where the reference stock of the
same list has them too (the 4Z7907551 "r" list: CDTECTS is 0 at the factory);
they are listed per build as "empty_slots".  Everything else is left out
(unknown name set).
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
# the list each reference's zeros belong to (m shares g's stock, which has none)
REF_ZEROS = {lid: {LISTS[lid][j] for j, w in enumerate(ws) if w == 0 and 0 < j < len(ws) - 1}
             for lid, ws in REF_WORDS.items()}
# code -> names carrying it in any reference list (to name an inserted slot)
CODE_NAMES = {}
for lid, ws in REF_WORDS.items():
    for n, w in zip(LISTS[lid], ws):
        if w: CODE_NAMES.setdefault(w, set()).add(n)

def one_insertion(cand, ref):
    """Index at which one word was inserted into ref to give cand, or None."""
    n = len(ref)
    if len(cand) < n + 1 or cand[n] != 0: return None
    for i in range(n):                       # i == n would be an exact match followed by a zero
        if cand[:i] == ref[:i] and cand[i + 1:n + 1] == ref[i:]: return i
    return None

builds = {}
for vs, info in K.items():
    lid, eq, end_ok, cand = info["ref"], info["eq"], info["end_ok"], info["words"]
    if "start_conflict" in info: continue
    base = lid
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
        # one inserted entry relative to a reference list
        d = open(info["file"], "rb").read()
        hit = None
        for lid2, ref2 in REF_WORDS.items():
            cand2 = words(d, info["start"], len(ref2) + 1)
            i = one_insertion(cand2, ref2)
            if i is not None:
                hit = (lid2, i, cand2); break
        if hit is None:
            continue
        base, i, cand2 = hit
        names = LISTS[base]
        lo, hi = names[i - 1], names[i]
        known = sorted(n for n in CODE_NAMES.get(cand2[i], ()) if lo < n < hi and n not in names)
        if len(known) == 1:
            name, lid = known[0], f"{base}+{known[0][3:].lower()}"
        else:
            name, lid = lo + "+?", f"{base}+?{lo[3:].lower()}"
        LISTS.setdefault(lid, names[:i] + [name] + names[i:])
        assert LISTS[lid] == sorted(LISTS[lid], key=str.upper), lid
        conf, codes = "DERIVED", cand2
        print(f"insertion: {vs} = {base} + {name} @ {i} (code {cand2[i]:#06x})")
    empty = [LISTS[lid][j] for j, c in enumerate(codes) if c == 0 and 0 < j < len(codes) - 1]
    if not set(empty) <= REF_ZEROS[base]:
        print("skip (zero inside):", vs, empty); continue
    builds[vs] = {"start": info["start"], "list": lid, "confidence": conf,
                  "part_numbers": sorted(p for p in info["part_numbers"] if p),
                  "codes": codes}
    if empty:
        builds[vs]["empty_slots"] = empty
out = {"_about": "ME7 fault-path code table (CDT*, 'Codewort Tester'): sorted-by-name 16-bit words, "
                 "CDTAAA=0 first, CDTZZZ=0 last. Per build: file offset of CDTAAA, the name list, and the "
                 "stock codes read from the corpus. A name ending in '+?' is an entry whose name is "
                 "in no XDF we have (kept so the other offsets are right); 'empty_slots' lists names "
                 "whose stock code is 0 on that build (unused path, nothing to inhibit). "
                 "Source: docs/me7_cdt_fault_path_block.md.",
       "lists": LISTS, "descriptions": DESC, "builds": builds}
os.makedirs(r"D:\repos\MeSevenTool\reference", exist_ok=True)
json.dump(out, open(r"D:\repos\MeSevenTool\reference\cdt_layouts.json", "w", encoding="utf-8"), indent=0, ensure_ascii=False)
print(len(builds), "builds;", sum(1 for b in builds.values() if b["confidence"] == "CONFIRMED"), "confirmed")
for vs, b in sorted(builds.items(), key=lambda kv: (kv[1]["list"], kv[0])):
    print(f"| `{vs}` | {', '.join(b['part_numbers'])} | {b['start']:#07X} | {b['list']} ({len(LISTS[b['list']])}) | {b['confidence']} |")
