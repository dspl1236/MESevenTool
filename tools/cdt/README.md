# CDT fault-path table survey scripts

The scripts behind `docs/me7_cdt_fault_path_block.md` and
`reference/cdt_layouts.json`. They expect the corpus at `D:\ME7_corpus`
(XDFs in `s4wiki\defs`, the FR PDF in `s4wiki\docs`) and write their
intermediate files to `$CDT_WORK` (default: a `cdt_study` folder in the temp
directory). Run from the repository root with the project venv, in order:

1. `cdt_xdf.py` - every `CDT*` constant per XDF -> `cdt_xdf.json`
2. `cdt_values.py` - stock values, name-set comparison, block delimiters
3. `cdt_survey2.py` - tuned-vs-stock diffs, code stability, generic locator over the corpus
4. `cdt_layouts.py` - per version string: start, codes, best name list -> `cdt_corpus.json`
5. `cdt_align.py` - Unitronic diff, LCS alignment of unmatched builds
6. `gen_cdt_json.py` - writes `reference/cdt_layouts.json` (CONFIRMED / DERIVED rules in its docstring)
7. `fr_text.py` - pulls the FR pages that mention `CDT` out of the PDF (zlib streams, crude text)
