"""A: diff tuned-vs-stock pairs; B: code stability across XDFs; C: generic block locator."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import json, glob, os, re, struct, hashlib, sys
from collections import defaultdict
sys.path.insert(0, r"D:\repos\MeSevenTool")
from meseventool.rom import ROMImage
from meseventool.ecu_id import identify
J = json.load(open(_os.path.join(WORK, "cdt_xdf.json")))
C = r"D:\ME7_corpus"
ALL = [f for f in glob.glob(C + r"\**\*", recursive=True)
       if f.lower().endswith((".bin", ".ori")) and os.path.getsize(f) == 0x100000]
def by_name(sub):
    return [f for f in ALL if sub.lower() in os.path.basename(f).lower()]

# ── A: diffs ────────────────────────────────────────────────────────────────
def diff_ranges(a, b, gap=4, limit=40):
    out = []; i = 0; n = len(a)
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and (a[j] != b[j] or any(a[k] != b[k] for k in range(j, min(n, j + gap)))):
                j += 1
            out.append((i, j)); i = j
        else:
            i += 1
    return out[:limit], len(out)

pairs = [("06A906032RK.bin", "06A906032RK_offroad.bin"),
         ("032rk.bin", "032rkh.bin"),
         ("Audi_Audi A6 allroad 2.7T BEL 250HP 4Z7907551R.ori", "4Z7907551R OEM+fix.bin"),
         ("06A906032DL_0261206890_v360227_MT_OEM.bin", "catdelete_at_181A3")]
print("=== A: tuned vs stock diffs ===")
for sa, sb in pairs:
    fa, fb = by_name(sa), by_name(sb)
    if not fa or not fb: print("missing", sa, sb); continue
    a, b = open(fa[0], "rb").read(), open(fb[0], "rb").read()
    rs, total = diff_ranges(a, b)
    print(f"\n{os.path.basename(fa[0])[:40]} -> {os.path.basename(fb[0])[:40]}: {total} ranges")
    for i, j in rs:
        print(f"  {i:#07x}-{j:#07x} ({j-i:3d}B)  {a[i:min(j,i+16)].hex()} -> {b[i:min(j,i+16)].hex()}")

# ── B: code stability ───────────────────────────────────────────────────────
print("\n=== B: name->code stability between XDF/ROM pairs ===")
XR = {"8D0907551G.xdf": "8D0907551G-0001", "8D0907551F.xdf": "8D0907551F.bin",
      "4Z7907551R.xdf": "allroad 2.7T BEL 250HP 4Z7907551R.ori"}
codes = {}
for xdf, sub in XR.items():
    d = open(by_name(sub)[0], "rb").read()
    codes[xdf] = {e["title"]: struct.unpack_from("<H", d, e["addr"])[0]
                  for e in J[xdf]["entries"] if e["bits"] == 16}
ks = list(codes)
for i in range(len(ks)):
    for j in range(i + 1, len(ks)):
        a, b = codes[ks[i]], codes[ks[j]]
        common = sorted(set(a) & set(b))
        diff = [(n, f"{a[n]:#x}", f"{b[n]:#x}") for n in common if a[n] != b[n]]
        print(f"{ks[i]} vs {ks[j]}: {len(common)} common, {len(diff)} differ: {diff[:12]}")

# ── C: generic locator ──────────────────────────────────────────────────────
print("\n=== C: block locator: (03xx word)x8 + 10 zero bytes ===")
pat = re.compile(rb'(?:[\x00-\xff]\x03){8}\x00{10}', re.S)
groups = defaultdict(list)
for f in ALL:
    d = open(f, "rb").read()
    hits = [m.end() - 2 for m in pat.finditer(d)]     # block start = CDTAAA word
    try:
        i = identify(ROMImage.load(f)); vs, pn = i.version_string, i.part_number
    except Exception:
        vs, pn = "?", "?"
    sig = ""
    if len(hits) == 1:
        s = hits[0]
        # block length: words until the next 0x0000 word after start+2
        k = s + 2
        while k < s + 600 and struct.unpack_from("<H", d, k)[0] != 0: k += 2
        words = (k - s) // 2 - 1
        sig = f"start={s:#07x} n={words} h={hashlib.md5(d[s:k+2]).hexdigest()[:8]}"
    groups[(pn, vs, len(hits), sig)].append(os.path.basename(f)[:30])
for k in sorted(groups, key=str):
    print(k, len(groups[k]), groups[k][:2])
