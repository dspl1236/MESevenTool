"""Crude text extraction from the FR PDF streams; dump pages mentioning CDT."""
import os as _os, tempfile as _tempfile
# Work directory for the intermediate JSON/text files (set CDT_WORK to keep them).
WORK = _os.environ.get("CDT_WORK", _os.path.join(_tempfile.gettempdir(), "cdt_study"))
_os.makedirs(WORK, exist_ok=True)

import re, zlib
d = open(r"D:\ME7_corpus\s4wiki\docs\Audi_R4-5V_T_132kW_ME7.pdf", 'rb').read()
def tj_text(t):
    out = []
    for m in re.finditer(rb'\[(.*?)\]\s*TJ|\((.*?)\)\s*Tj|(T\*|Td|TD|ET)', t, re.S):
        if m.group(1) is not None:
            parts = re.findall(rb'\(((?:\\.|[^\\)])*)\)', m.group(1))
            out.append(b''.join(parts))
        elif m.group(2) is not None:
            out.append(m.group(2))
        else:
            out.append(b'\n')
    s = b' '.join(out).replace(b'\\(', b'(').replace(b'\\)', b')')
    return s.decode('latin-1')
pages = []
for m in re.finditer(rb'stream\r?\n', d):
    s = m.end(); e = d.find(b'endstream', s)
    if e < 0: break
    try: t = zlib.decompress(d[s:e])
    except Exception: continue
    if b'CDT' not in t: continue
    pages.append(tj_text(t))
open(_os.path.join(WORK, "fr_cdt_pages.txt"), 'w', encoding='utf-8').write("\n\n=====PAGE=====\n\n".join(pages))
print(len(pages), "pages with CDT")
# semantic hints
keys = ["= 0", "=0", "nicht", "kein", "Fehlerpfad", "DFPM", "Tester", "gesperrt", "abgeschaltet", "Code"]
for i, p in enumerate(pages):
    flat = re.sub(r'\s+', ' ', p)
    for m in re.finditer(r'.{0,160}CDT[A-Z0-9]*.{0,200}', flat):
        seg = m.group(0)
        if any(k in seg for k in ("= 0", "=0", "kein", "nicht", "DFPM", "Fehlerpfad", "gesperrt")):
            print(f"[p{i}] {seg}\n")
