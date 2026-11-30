# Whole-tool review — October 2026

Five focused reviews of the codebase, each reading the real code and running
it where possible. Findings are grouped by severity for the tool's purpose:
detect the ECU from its ROM, apply patches safely, and let the stock ECU run
as a standalone.

Tick items off as they are fixed. "Confirmed" means the reviewer reproduced
it by running code; "plausible" means it was read from the source only.

---

## A. Stop-ship: can brick an ECU or silently corrupt a file

- [x] **A1. Checksum module does not implement the ME7 algorithm**
  (`meseventool/checksum.py:188-221`, confirmed). It sums the last 64 KB and
  stores `[sum, ~sum]` at `cal_page + 0xFFF8`. The vendored reference
  (`reference/me7romtool/fixsums.c`) instead needle-locates a region table
  (1–3 start/end ranges) and the storage address; none of those needles exist
  in `needle.py`. The code itself notes the real 06A906032DL checksum is at
  `0x0FFFE0`. On every real ROM, `verify()` reports BAD and `fix()` writes
  8 meaningless bytes while leaving the real checksum stale.
  *Fixed Oct 2026: rebuilt from `fixsums.c` + ME7Sum, all three layers
  needle-located; `fix(adam.bin)` reproduces `me7sum`'s output byte for
  byte. See `docs/checksum_port_handoff.md`.*
- [x] **A2. Multipoint "fix" overwrites the CRC32 polynomial table**
  (`checksum.py:278-291`, confirmed). It uses `NEEDLE_CRC32`, which in the
  reference locates the 256-entry CRC lookup table, not the multipoint block
  list (`needle_4/4aa/4b`). Fed a standard CRC table, `fix()` changed 510
  bytes of it. The walk also has no entry count (`:300-337`) and wrote 252
  bytes past a 2-entry table. Blocks use `zlib.crc32`; the reference uses the
  16-bit word sum.
- [x] **A3. Fallback checksum scan is dead code** (`checksum.py:249-251`,
  confirmed). The standard-offset branch returns unconditionally, so the scan
  that would find `0x0FFFE0` never runs.
- [x] **A4. `MapDef.write` has no bounds check and grows the ROM**
  (`meseventool/maps.py:137-141`, confirmed). Slice-assigning past the end of
  a `bytearray` appends. A 256 KB ROM with a map at `0x3FFFC` becomes
  `0x40004` bytes; saving gives an invalid-size file. Use `rom.write()`.
  *Fixed Oct 2026: `MapDef.write` bounds-checks and goes through `rom.write()`.*
- [x] **A5. `rom.write()` with a negative offset inserts bytes**
  (`meseventool/rom.py:174-180`, confirmed). Only `end > size` is checked.
  Reject `offset < 0`. *Fixed Oct 2026.*
- [x] **A7. The "stable codeword block" is not one layout — fixed-address
  codeword patches write the wrong byte on 06A906032 and on ME7.1.1**
  (found 2026-10-08 from the files.s4wiki.com XDFs for 06A906032HS/LP,
  8N0906018CB, 8D0907551M/F/G, 4Z7907551R/AA, 4D1907558; base offsets all 0;
  cross-checked against stock bytes). `docs/me7_stable_codeword_block.md`
  describes only the ME7.1 2.7T layout. Three layouts exist for the
  `0x0181A0–0x0181B2` range:

  | codeword | ME7.1 2.7T (8D0907551M/G, 4B0907551), 4B0906018, 8N0906018CB | 06A906032 (HS/LP XDF) | ME7.1.1 (4Z7 N+, 4D1907558, 4D0907559E) |
  |---|---|---|---|
  | CDKAT  | 0x1A2 | **0x1A3** (0x1A2 is CDHSVSA) | **0x1A0** |
  | CDKVS  | 0x1A3 | 0x1A4 | 0x1A1 |
  | CDLSH  | 0x1AA | **0x1AB** (0x1AA is CDLSA) | 0x1A8 |
  | CDLSHV | 0x1AB | absent | 0x1A9 |
  | CDLSV  | 0x1AC | 0x1AC | 0x1AA |
  | CDNWS  | 0x1AF | 0x1AF | **0x1AD** (0x1AF is CDTANKL) |
  | CDSLS  | 0x1B0 | 0x1B0 | 0x1AE |
  | CDTES  | 0x1B2 | 0x1B2 | 0x1B0 (0x1B2 is CWADRES) |
  | CDEHFM | 0x19C | 0x19C | 0x19A |

  Stock bytes agree: late 4Z7/4D1 show CDNWS=3 at `0x1AD` and CWADRES=2 at
  `0x1B2`; 06A files show CDNWS=3 at `0x1AF`; 18CM shows CDKVS=3 at `0x1A3`.
  8D0907551F (RS4 B5) is a fourth layout, shifted −5. Consequences today:
  the "universal" CDKAT entry clears CDHSVSA on 06A and CDLASH on ME7.1.1;
  the CDLSH/CDLSHV/CDLSV trio clears CDLSA/CDLSH/CDLSV on 06A and
  CDLSV/CDLSVV/CDMD on ME7.1.1; the ME7.1/ME7.1.1 CDNWS entry clears
  CDTANKL on ME7.1.1; CDTES clears CWADRES on ME7.1.1. The 4B0906018
  entries and the 2.7T ME7.1 anchors are correct. **Fix:** codeword
  patches need a per-layout address table selected by a layout tag derived
  from the part-number prefix (06A906032 → 06a layout; 4Z7 N+/4D1/4D0
  ME7.1.1 → me7.1.1 layout; everything else validated → me7.1 layout),
  and must be NOT_APPLICABLE where the layout is unknown. Until then the
  universal entries should be gated to the layout they were validated on.
  *Fixed Oct 2026: `meseventool/codewords.py` holds the four verified layouts
  keyed on the version-string build; `FixedAddressPatchDef.codeword/layouts`
  resolve the address per ROM; unverified builds get NOT_APPLICABLE and the
  ROM Info panel shows the layout. See `docs/me7_stable_codeword_block.md`.*
- [x] **A6. Fallback map widths are wrong for several maps**
  (`maps.py:197-199, 292-336, 490-503`, confirmed against
  `reference/xdf_tables.json`). KFLBTS, LAMFA and KFDLULS (1.8T) and KFDLULS
  (2.7T) are declared U16 but the XDF says U8. Reads show garbage; a write
  clobbers the bytes after the map. Hits every part number without an exact
  XDF match (e.g. 06A906032HN, every 2.7T PN except 8D0907551M/557P).
  *Fixed Oct 2026: all four are U8; `tests/test_maps.py` now checks every
  fallback map's width and shape against `xdf_tables.json`.*

- [x] **A8. "SAP MSLUB Airflow Table Zero (2.7T)" is undetectable and
  irreversible once applied** (found 2026-11-25 while building the swap preset).
  Its `anchor_bytes` are the first 10 bytes of the stock table, so after the
  table is zeroed the anchor is gone and `detect()` reports MISSING, not
  PATCHED; Revert then has nothing to write back. A stable 16-byte run
  precedes the table in all 70 corpus files that carry it
  (`0A 07 33 23 66 46 9A 69 CD 8C 00 B0 85 B3 00 00`, unique per file), but
  13 early-1999 builds (8D0907551A/D, 4B0907551F/G/K, build strings
  `42/1/ME7.1/5/60xx.01//X22k*`) hold all-zero bytes at that site in stock
  form, so re-anchoring there would report those stock files as PATCHED and
  a revert would write a table into a build that stores MSLUB elsewhere.
  Fix needs a per-build gate (the X22k* early builds) before the anchor can
  move. Until then the preset marks the member one-way (`tests/test_presets.py`).
  *Fixed 2026-11-30.* Anchor moved to the preceding 16 bytes
  (`anchor_offset=16`); the eight version strings of the zero-table builds are
  in `exclude_builds`, so those stock files report NOT_APPLICABLE instead of
  PATCHED. The entry now re-detects after apply and reverts; the preset
  round trip restores the ROM byte for byte.

## B. Wrong patch on the wrong ECU

- [x] **B1. Universal fixed-address patches fire on 256 KB AGU ROMs**
  (`patches.py:1491-1559`, `applies_to=set()`, confirmed). On
  `PROFILE_AGU_ME71` (cal page at `0x30000`) address `0x0181A2` is code.
  Gate on ROM size or family. *Fixed Oct 2026: every fixed-address patch
  carries the image size its address is valid for (1 MB for the catalogue)
  and is NOT_APPLICABLE on other sizes.*
- [x] **B2. 4B0906018 codeword labels are shifted one byte**
  (`patches.py:1434, 1448, 1462`). XDF and `docs/me7_stable_codeword_block.md`
  put CDHSVE=`0x0181A1`, CDKAT=`0x0181A2`, CDKVS=`0x0181A3`. The 4B0 entries
  call `0x0181A1` "CDKAT", `0x0181A2` "CDKVS", `0x0181A3` "CDKVS2" (not a real
  name). So "Catalyst Monitor Disable CDKAT (4B0906018)" clears CDHSVE, and
  `0x0181A2` is written by two entries with different meanings. Needs an
  18CM ROM to settle which is right; the universal entry matches the docs.
  *Fixed Oct 2026: the 18CM dump has the same block layout as 06A, so the
  XDF names apply: 0x0181A1 is CDHSVE, 0x0181A2 CDKAT (universal entry only),
  0x0181A3 CDKVS (stock 0x03 on 4B0). A test rejects two names at one address.*
- [x] **B3. Two CDNWS entries at `0x0181AF` with different stock bytes**
  (`patches.py:1606-1654`, confirmed). Both are gated `{me7.5, 1.8t}`; after
  applying either, both show PATCHED, and reverting through the other writes
  the wrong stock byte (0x03 vs 0x02). *Fixed Oct 2026: profiles carry a
  `transverse` (06A) or `longitudinal` (06B/4B0/8E) tag and each entry is gated
  on one of them.*
- [x] **B4. IMMO-OFF ME7.1.1 gated backwards** (`patches.py:1804`, confirmed).
  `applies_to={"me7.1"}`; the "prefix check" the comment mentions doesn't
  exist. Applicable on 2.7T/VR6 ME7.1, not on the 4Z7/4D1 ME7.1.1 ECUs it was
  written for. *Fixed Oct 2026: gated `{me7.1.1}`.*
- [x] **B5. Three patches can never be offered** (`patches.py:791, 1365,
  1603`, confirmed). `applies_to={"me7.1","me7.1.1","2.7t"}` is an AND-set and
  no profile carries both `me7.1` and `me7.1.1`. Split into two entries.
  *Fixed Oct 2026: ME7.1 and ME7.1.1 profiles carry a shared `me7.1x` tag and
  the three entries are gated `{me7.1x, 2.7t}`.*
- [x] **B6. ESKONF "newer" excludes the ROMs it claims** (`patches.py:951`).
  Requires `me7.1`, so NOT_APPLICABLE on ME7.1.1 4Z7 and V8. *Fixed Oct 2026:
  `me7.1x`.*
- [x] **B7. Readiness Flags patch is DL-specific but gated to all ME7.5 1.8T**
  (`patches.py:891`, confirmed). The anchor matches every fw40 ROM; the notes
  admit the offsets differ per version.
  *Fixed 2026-11-30.* Corpus survey over every fw40 1 MB ROM: the seven sites
  read 03 only on DL build `40/1/ME7.5/3/4019.20//24b/Dst03o/280800`; a second
  DL build (Dst02o/090600) reads 7F at all seven, 8N0/8L0/BJ/DR/FC read 03 at
  six of seven, 4B0/8E0 hold unrelated bytes. `OffsetPatchDef` and
  `MultiOffsetPatchDef` gained `builds` / `exclude_builds` (exact version
  strings, checked against the new `ROMProfile.version_string`); the entry is
  gated to the one confirmed build and is NOT_APPLICABLE everywhere else.
- [x] **B8. 2.7T Knock Retard alt-needle is too generic** (`patches.py:741`,
  confirmed on a synthetic site). Three `MOV R4,mem` in a row reports PATCHED
  and `revert()` writes a store into foreign code.
  *Fixed 2026-11-30.* The 12 bytes before and 14 after the site are identical
  in all 76 corpus files that carry it (only RAM operands differ), so the
  needle now spans 40 bytes with that context; the bare three-load form no
  longer matches.
- [x] **B9. CDEHFM reports PATCHED on stock DL/RN/LP** (`patches.py:1561`),
  which already hold 0x00. *Fixed Oct 2026: `factory_off` / `factory_off_ecus`
  on the entry; DL/RN/LP/HN report NOT_APPLICABLE ("already 00 from the
  factory"), apply/revert still round-trip elsewhere.*

## C. Detection: wrong profile, wrong family

- [x] **C1. Unreachable profiles** (`profiles.py:258-285, 599`, confirmed).
  `PROFILE_AMU` and `PROFILE_AUQ` share prefixes with `PROFILE_AWP`, listed
  first, so they're never returned. `8N0906032` in AUQ looks like a typo.
  *Fixed Oct 2026: AMU/APX/BFV variants folded into PROFILE_AWP, the names
  kept as aliases; RS6 narrowed to `4D1907558F` and listed before RS4. A test
  checks every profile is reachable for its own prefix + version string.*
- [x] **C2. ME7.1.1 ROMs land on ME7.1 profiles** (confirmed). 022906032
  CS/CP/EG/BN/GE and 4D0907559E (all ME7.1.1 in `known_roms`) get the `me7.1`
  tag, so the ME7.1.1 Vmax patch ("confirmed on 022906032CS/EG") is
  NOT_APPLICABLE on R32 ROMs. *Fixed Oct 2026: PROFILE_VR6_ME711 and
  PROFILE_V8_D2_ME711 are chosen when the version string says ME7.1.1.*
- [x] **C3. Known ROMs with no profile:** 8L0906018 (5 entries), 8E0906018,
  4D0907560. *Fixed Oct 2026: 8L0906018 → AWP, 8E0906018 → 06B, 4D0907560 →
  V8 D2 (ME7.1 and ME7.1.1), plus 8D0907558 → AGU ME7.1.*
- [x] **C4. DPP fallback is meaningless** (`profiles.py:627-651`, confirmed).
  Every profile's DPP1 range overlaps; with no version string any 2.7T/VR6/V8
  ROM falls to the ME7.5 1.8T profile. *Fixed Oct 2026: the DPP fallback is
  removed; a ROM without a part number is UNKNOWN. The Bosch number now
  recovers the part number through `known_roms` when the PN string is gone.*
- [x] **C5. Engine-code scan takes the first run with any 3-letter code**
  (`ecu_id.py:183-196`, confirmed). Codes like `ACK`, `APP`, `AUG`, `BES`
  collide with ordinary text; an early spurious hit beats the real descriptor
  and blocks the part-number-suffix fallback. *Fixed Oct 2026: a code is
  accepted only from a run that looks like an ECU descriptor (part number,
  displacement, power or MOTRONIC alongside it).*
- [x] **C6. Part-number vote prefers the suffix-less base** (`ecu_id.py:156-
  162`, confirmed). `06A906032` and `06A906032DL` are different keys; the
  base often wins, which defeats part-number gating. *Fixed Oct 2026: vote by
  9-char family, then prefer a suffixed form over the bare base.*
- [x] **C7. `identify_from_filename` only matches `0[6-9][A-Z]…`**
  (`ecu_id.py:245`, confirmed). `8D0907551M_oem.bin`, `4Z7907551AA.bin`,
  `022906032CP.bin` return nothing. *Fixed Oct 2026: same families as the ROM
  parser, not glued to neighbouring digits.*
- [x] **C8. Version-string regex hard-codes `40|42|43|44`** (`ecu_id.py:48`).
  A `41/1/ME7.1/…` string is missed and degrades ME7.1 vs ME7.5 detection.
  *Fixed Oct 2026: any two-digit field. The corpus has 36, 39, 41 and 45.*
- [x] **C9. `is_me75`/`is_me71` are size-based** (`ecu_id.py:103-110`). 1 MB
  ME7.1/ME7.1.1 ROMs report `is_me75=True`. Only used in tests today. *Fixed
  Oct 2026: `ECUIdentity.ecu_hw` from the version string; size is a fallback.*
- [x] ~~Unknown ROMs were offered every ME7.5-tagged patch~~ — fixed:
  `profile.unknown` makes everything NOT_APPLICABLE and the GUI loads no maps.
- [x] ~~`get_profile()` ignored the part number for gating~~ — fixed.

- [x] **C10. 06A906032RK (ME7.1.1 fw C1103J, Bosch 0261208567) profiled as
  ME7.5 1.8T.** The 06A906032 prefix routed it to PROFILE_AWP, so every
  ME7.5 1.8T patch and the fallback maps were offered on a 2.0 N/A ME7.1.1
  build. *Fixed 2026-11-30:* `PROFILE_20_ME711_06A` (prefix 06A906032RK,
  ME7.1.1, N/A, no maps) precedes PROFILE_AWP; the displacement comes from the
  source archive's `2.0l` folder, the engine code is not in the ROM.

## D. Patch mechanics

- [x] **D1. "Apply to both sites" patches only write the first hit**
  (`patches.py:1186-1209` universal Vmax — comment says `all_hits=True`, it
  isn't; scalars `:1860` Hard Rev Limit and `:1963` NKILL, confirmed).
  `ScalarPatchDef.write` uses `search_one`. Leaves an inconsistent limiter
  pair. *Fixed Oct 2026: Vmax universal is `all_hits=True` and `PatchDef.sites()`
  finds sites in stock or patched form (the old revert searched only the stock
  needle, which no longer matched); scalars have `all_hits` and Hard Rev Limit
  and NKILL write both call sites. A test checks every two-site entry.*
- [x] **D2. Two scalars resolve to the same byte** (`patches.py:1928` Hard Rev
  Limit alt path and `:1999` Fuel Cut Resume, confirmed). One name is wrong.
  *Fixed Oct 2026: the Fuel Cut Resume entry is removed; the alt-path entry's
  description records both hypotheses. A test asserts no two scalars share a
  site on real ROMs.*
- [x] **D3. `write_u16/u32` silently truncate out-of-range values**
  (`rom.py:182-198`, confirmed). A bad scaling result becomes a plausible
  wrong value. *Fixed Oct 2026: `write_u16/u32` raise `ValueError` instead.*
- [x] **D4. `dpp1_to_file` double-corrects** (`needle.py:222-234`,
  `dpp.py:26-35`, plausible). Subtracts a page and masks; correct only
  because ME7 always has dpp0 = dpp1 − 1. *Fixed Oct 2026: operands are
  translated by their own window bits (`data_addr_to_file`); a DPP0-window
  operand uses dpp0, or dpp1 − 1 when DPP0 is unset at startup.*
- [x] **D5. Form-1 DPP needle is not valid C167** (`needle.py:154-180`). It
  never matches; every DPP test exercises only this fake form, so the real
  Form-2 path is untested. *Fixed Oct 2026: the indirect form is removed
  (0 of 284 corpus images matched it; 269 match the direct form); tests and
  the exported `NEEDLE_DPP` use the direct form; a real-ROM test reads 0x205.*
- [x] **D6. `rom.read()` past end returns short data** while `read_u16/u32`
  raise (`rom.py:153-155`). *Fixed Oct 2026: `read()` raises `ValueError`.*

## E. GUI: losing or mis-saving work

- [x] **E1. Save / Save As / close-Save write a stale checksum with no warning**
  (`app/main.py:1243-1266, 1317-1330`, confirmed). No save path calls
  `verify()`. (Moot until A1 is fixed, then essential.)
  *Fixed Oct 2026: Save and Save As verify first and ask before writing a
  ROM whose checksums are bad or unverified.*
- [x] **E2. Opening another ROM while dirty discards edits silently**
  (`main.py:1159-1175`, confirmed). *Fixed Oct 2026: `_confirm_discard()`
  asks Save/Discard/Cancel; Save must succeed before the new ROM loads.*
- [x] **E3. Analysis exception leaves the window half-switched**
  (`main.py:1172-1175` vs `1222-1227`, confirmed). `self._rom/_searcher/
  _profile` are replaced before the `try`; on failure the widgets still
  describe the old ROM while Save writes the new one. Assign after success.
  *Fixed Oct 2026: analysis runs on locals and the window switches only
  after it succeeds.*
- [x] **E4. Failed patch apply leaves the checkbox out of sync**
  (`main.py:1297-1298`, confirmed). Call `refresh_states()` on failure.
  *Fixed Oct 2026: always refreshed; apply/revert exceptions are caught.*
- [x] **E5. `refresh_states` never updates scalar spinners; scalar writes
  don't refresh at all** (`main.py:471-486, 1300-1310`). *Fixed Oct 2026:
  `refresh_states()` re-reads every spinner from the ROM; scalar writes call it.*
- [x] **E6. Close accepts even when the save failed or was cancelled**
  (`main.py:1325-1330`, confirmed). Edits are lost. *Fixed Oct 2026: close is
  refused unless nothing is dirty, Discard was chosen, or the save succeeded.
  The KWP monitor is stopped on close (G3).*
- [x] **E7. Save As doesn't retarget later Saves** (`rom.py:212-216`,
  `main.py:1254-1264`, confirmed). The next Ctrl+S overwrites the original
  file, often the stock dump.
  *Fixed Oct 2026: `ROMImage.save_as()` retargets `path` and clears the
  modified flag; the window title and path label follow.*
- [x] **E8. Cell display `.2f` is coarser than the raw step** (`main.py:767,
  825-831`, confirmed for KFMIOP/KFLBTS/LAMFA). Re-committing the displayed
  text shifts the raw value by up to ±3 counts. Unedited cells round-trip
  exactly. *Fixed Oct 2026: cells show `MapDef.display_decimals` (one more
  than the step's magnitude) and an edit that encodes to the same raw count
  is not an edit.*
- [x] **E9. `_parse_math` drops the additive offset** in `"scale * X+ offset"`
  form (`xdf.py:120-134`, confirmed). IAT axes read 0…191 instead of −48…143.
  *Fixed Oct 2026: one linear-form parser; a test checks every expression in
  `xdf_tables.json`.*
- [x] **E10. XDF map order is non-deterministic** (`xdf.py:296-302`,
  confirmed). `hash(name) % 100` changes per process; the GUI's map buttons
  shuffle between runs. *Fixed Oct 2026: catalogue order, then alphabetical.*
- [x] **E11. 512 KB ECUFlash extracts aren't rebased** — XDF/fallback offsets
  are 1 MB-based, so they're `0x80000` too high on a 512 KB file
  (`xdf.py` docstring vs `maps.py`; plausible). *Resolved Oct 2026, differently:
  the corpus shows 512 KB files are separate early-ME7.5 builds, not halves
  of a 1 MB image (version string at 0x14256 vs 0x10005, multipoint table at
  0x1FC00 vs 0x1FBDE, DPP1 0x205 in both), so no rebase is right. The XDF
  already carries correct CL/CM addresses; `make_maps(rom_size=…)` withholds
  the 1 MB fallback on other sizes instead of showing garbage.*

## F. Build and packaging

- [x] **F1. CI build ignores the spec and bundles no data files**
  (`.github/workflows/ci.yml:35-51` vs `meseventool_gui.spec:8-11`). The EXE
  has no `reference/xdf_tables.json`; `XDFLoader()` raises, `profiles.py:197`
  swallows it, and every ROM silently gets the PROVISIONAL fallback map set,
  including the ones with confirmed XDF offsets. "Verify EXE" only checks the
  file exists. *Fixed Oct 2026: CI builds from `meseventool_gui.spec` and runs
  `MESevenTool.exe --selftest`, which loads the bundled XDF data and checks
  the confirmed DL tables; a build without the data now fails.*
- [x] **F2. CI lints only `meseventool/`, not `app/`.** *Fixed Oct 2026: `app/`
  linted too, after clearing its four findings.*

## G. KWPBridge live data (plausible; `kwpbridge` not installed here)

- [x] **G1.** `kwpbridge_running()` and `KWPClient.connect()` run on the UI
  thread every 1–2 s (`kwp.py:168-189`, `main.py:954-956`); a TCP timeout
  stalls the UI each tick while KWPBridge is absent. *Fixed Oct 2026: the
  probe runs on a background thread and the GUI reads `KWPMonitor.bridge_running`;
  `KWPClient.connect()` already starts its own thread.*
- [x] **G2.** After a drop, `_poll` builds a new `KWPClient` without
  disconnecting the old one; a client leaks per reconnect. *Fixed Oct 2026:
  a dropped client is disconnected and released before a new one is made,
  with a 3 s reconnect back-off.*
- [x] **G3.** `KWPMonitor.stop()` is never called on close. *Fixed Oct 2026 (in closeEvent).*
- [x] **G4.** `LiveValues` cell indices are hard-coded to group 0 and nothing
  maps them to ROM axis units yet. *Fixed Oct 2026: read against the
  KWPBridge repo — ME7 has no group 0; values are matched by cell label across
  the polled groups (RPM/load/coolant/ignition/boost/knock retard/IAT/battery),
  group 1's "Lambda Controller" is a % correction and is no longer presented
  as λ. An integration test drives the real client against KWPBridge's ME7
  mock server when the package is installed.*

## H. Tests that can't catch the above

- ~~The checksum tests build ROMs with the same invented formula the checker
  uses, so they're tautological. No multipoint coverage.~~ *Fixed Oct 2026:
  `tests/synthetic_rom.py` embeds the real needles and tables;
  `tests/test_checksum_real.py` runs against the real corpus when present.*
- ~~All 149 skipped tests are the real-ROM tests; they have never run in CI
  because the corpus isn't in the repo.~~ They are the only tests that would
  have caught A1/A2. *Oct 2026: `tests/rom_corpus.py` resolves the files from
  a local corpus (`D:\ME7_corpus`, 290 images from Z:, `D:\ECU FLASH\Bins`
  and files.s4wiki.com `stock/`); 23 still skip for dumps not in hand
  (06A906032HS/HN/DR/BJ stock, 021906018Q/R, 022906032CS/EG/GE, 4D0907558/559).*
- `CONFIRMED` is documented as "tested on real ROM files", but these entries
  cite no patched reference: P1681, both CDNWS ME7.5 entries, MAF Delete
  LP/18CM and SL DSG, Knock Retard 2.7T, SAP CDSLS 4B0, KRMXN, Overrev
  Protection, NKILL, Knock Retard 1.8T.

---

## Suggested order

1. **A1–A3** (rebuild checksums from `fixsums.c`, validate on one real stock
   dump) — nothing saved by the tool is flashable until this is done.
2. **A4–A6, D3** — bounds and width bugs that corrupt files.
3. **B1–B5, C1–C2** — patches on the wrong ECU, and the detection order that
   causes it.
4. **E1–E7** — losing or mis-saving work.
5. **F1** — the shipped EXE silently lacks the XDF data.
6. The rest.
