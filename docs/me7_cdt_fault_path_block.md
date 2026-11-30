# The ME7 fault-path code table (`CDT*`) — layout study (November 2026)

Follow-on to `docs/swap_preset_scope.md` §2. Question: where do the
"Codewort Tester" fault-path constants live on each build, what do they
mean, and what value turns a fault path off. Evidence: the 06A906032HS/LP,
8N0906018CB, 8D0907551F/G, 4Z7907551R XDFs (files.s4wiki.com), the
Audi R4 5V 132 kW ME7.1 Funktionsrahmen (`Audi_R4-5V_T_132kW_ME7.pdf`,
same source), and the local corpus (`D:\ME7_corpus`, 1 MB images only).
Machine-readable result: `reference/cdt_layouts.json`; code:
`meseventool/cdt.py`, `FaultPathPatchDef` in `meseventool/patches.py`.

## 1. What the constants are

Every diagnostic fault path *xyz* (DFPM = Diagnose-Fehlerpfad-Management)
has a fixed set of calibration constants. From the FR, DFPM 3.40 §4.2
("Fehlerpfadbezogene Daten"):

| constant | meaning |
|---|---|
| `CLAxyz` | fault class (debounce / MIL behaviour) |
| `TSFxyz` | severity threshold |
| `FFTxyz` | freeze-frame table |
| **`CDTxyz`** | **"Festwert (16 bit); Fehlernummer für Ausgabe an Kundendiensttester nach RB-Standard"** — the number the dealer tester shows for this path |
| `CDCxyz` | 4 × 16 bit SAE code block for the OBD scan tool |

And the two special values, same paragraph, verbatim:

> Besonderheiten: Nummer 00 ist verboten, da Kennzeichen für leeren
> Speicher. Nummer >= 65280 (FF00h) ist Sperrbedingung für
> Fehlerabspeicherung.

So:

- **`0000` is forbidden.** It marks an empty fault-memory slot. The scope
  doc's guess ("silencing is probably writing 0") was wrong. Two Unitronic
  files in the corpus (`uni 630HN.bin`, `uni870_032pl.bin`, build
  `41/1/ME7.5/51/4019.02//24C/Dst03o/030702`) nevertheless zero 16 entries
  (`CDTKAT`, `CDTLSH`, `CDTSLS/SLV/SLPE/SLVE`, `CDTTESF/TESG/TEVE`,
  `CDTLDP/LDO/LDRA/LDUV/LKVDK`, `CDTLM`, `CDTUVSE`). Whatever that does in
  practice, it is not the documented switch and the catalogue does not write
  it; such entries are reported UNKNOWN.
- **`>= FF00h` blocks storage of the path.** A fault path whose code is in
  that range is never written to the fault memory. The MIL-on counter
  (`flc`) is part of the fault-memory entry (§5.1.1), so no entry means no
  DTC and no MIL from that path. The path's error flag `E_xyz` still sets,
  so the ECU's own fallback for the missing signal (substitute values, limp
  modes) is unchanged. The catalogue writes **`0xFFFF`**.

Also from the FR (DFPMEEP 3.50, p. 1732): after a power fail the stored
faults are restored only where the EEPROM `CDTdfp` still equals the ROM
`CDTdfp`; changing a code therefore just drops old entries for that path.

## 2. Table structure

The `CDT*` constants of a build form one table of 16-bit words, **sorted by
name**, with a dummy `CDTAAA = 0` first and `CDTZZZ = 0` last ("Dummy:
Tabellenanfang / Tabellenende" in the XDF). Immediately before `CDTAAA` are
eight zero bytes, and before those a run of `0x03xx` words. The pattern
`(xx 03){8} 00{10}` occurs exactly once in 92 % of the 1 MB corpus images and
lands on `CDTAAA` (`cdt.locate_block()`); it is used as a cross-check, never
as the address source.

Values are small integers (Bosch-internal fault numbers, e.g.
`CDTBREMS = 0x016C`, `CDTVFZ = 0x0078`, `CDTKAT = 0x0028`), stable for most
names across families but renumbered for a handful (`CDTATRD`, `CDTBKVP`,
`CDTCGRA`, `CDTCKLA`, `CDTMFA`, `CDTNX`, `CDTWFSRC` differ between the 06A
and the 2.7T families; `CDTAATUN` and nine others differ between 06A builds).
Codes are therefore *per build*, not per name.

## 3. Layouts

Because the table is sorted, a build's layout is fully described by its
start offset and its name list. Name lists come from the XDFs; a list is
accepted for a build when the ROM's code sequence matches the XDF's own ROM
word for word (CONFIRMED), or has the same length with the mismatches at
identical positions (same names, renumbered codes: DERIVED). The
8D0907551M/L list is G's list minus `CDTSGEEW`, `CDTWFS`, `CDTWFSRC`
(longest-common-subsequence alignment matches all 177 remaining codes in
order: DERIVED). Cross-check between families: the HS list applied to an HN
ROM and the CB list applied to a DL ROM disagree with the G list on exactly
the same 16 names, which is what family-specific renumbering looks like and
what a misaligned list would not.

Two rules were added on 2026-11-30, after the rar half of the ECU-flash
collection (36 more images) joined the corpus:

- **One inserted entry.** A build whose code sequence is a reference list
  with exactly one word inserted (every other code equal and in order,
  `CDTZZZ` one slot later) gets that list plus the entry: DERIVED. The entry
  is named when exactly one known name sorts into the gap *and* carries that
  code in another list: 8D0907551Q is `f` plus `CDTTOL` (code 0x007D, the
  same code `CDTTOL` has in the G list, between `CDTTMKI` and `CDTTUM`).
  When no known name fits, the slot is kept as `<previous name>+?` so the
  offsets of every named entry stay right: 06A906032SG/SJ and 8N0906018BR
  are `hs` plus an entry after `CDTDK2P` (code 0x016E), 8N0906018CG is `cb`
  plus the same entry, 4Z7907551AA/S are `r` plus an entry after `CDTEV6`
  (code 0x0327). The placeholder is not a patch target and is left out of
  `all_names()`.
- **Factory empty slots.** A stock zero inside the table is accepted only
  where the list's XDF-validated reference has it too, and is recorded per
  build as `empty_slots`. The `r` list has `CDTECTS` = 0 at the factory
  (allroad 4Z7907551R, N, Q and the AA/S variants), so those builds are now
  in, and a fault-path entry for an empty slot reports NOT_APPLICABLE
  ("nothing to inhibit") instead of being offered.

| name list | source XDF | entries incl. dummies | typical start |
|---|---|---|---|
| `hs` | 06A906032HS | 145 | 0x13C3C (also 0x13BE8, 0x13BF2) |
| `cb` | 8N0906018CB | 155 | 0x13C16 / 0x13C2A / 0x13C26 / 0x13BE2 |
| `g`  | 8D0907551G  | 180 | 0x1382C |
| `f`  | 8D0907551F  | 167 | 0x13A2C |
| `r`  | 4Z7907551R  | 177 | 0x1CE0A (ME7.1.1) |
| `m`  | derived (G − 3) | 177 | 0x137D4 |
| `f+tol` | derived (F + `CDTTOL`) | 168 | 0x13A24 |
| `hs+?dk2p` | derived (HS + one unnamed entry after `CDTDK2P`) | 146 | 0x13C00 |
| `cb+?dk2p` | derived (CB + the same entry) | 156 | 0x13C3E |
| `r+?ev6` | derived (R + one unnamed entry after `CDTEV6`) | 178 | 0x1CE1E |

Builds resolved (exact version string → start, list, confidence), 57 in all,
33 CONFIRMED; the full list with stock codes is `reference/cdt_layouts.json`:

| build | part numbers | start | list | confidence |
|---|---|---|---|---|
| `40/1/ME7.5/3/4019.20//24b/Dst03o/280800` | 06A906032DL | 0x13C16 | cb | CONFIRMED |
| `40/1/ME7.5/3/4019.20//24B/Dst06o/110303` | 06A906032DL | 0x13C16 | cb | CONFIRMED |
| `40/1/ME7.5/3/4013.00//24b/Dst02o/180700` | 06A906032DR | 0x13C16 | cb | DERIVED |
| `41/1/ME7.5/51/4019.02//24b/Dst01o/260700` | 06A906032DE | 0x13C16 | cb | DERIVED |
| `40/1/ME7.5/5/4013.00//24b/Dst02o/250900` | 06A906032FC | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4019.02//24b/Dst02o/220900` | 06A906032BJ | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.10//24b/Dst04o/061000` | 8N0906018H | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.20//24B/Dst01o/140801` | 8N0906018BH | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.20//24B/Dst02o/290702` | 8N0906018BP | 0x13C26 | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.20//24B/Dst05o/140203` | 8N0906018CH | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.20//24b/Dst03o/210900`, `…Dst04o/061000` | 8N0906018J | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4018.20//24b/Dst04o/091000` | 8N0906018AG | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4019.00//24b/Dst02o/220900` | 8L0906018Q | 0x13C2A | cb | CONFIRMED |
| `40/1/ME7.5/5/4019.00//24b/Dst01o/210700` | 8L0906018Q | 0x13C2A | cb | DERIVED |
| `41/1/ME7.5/51/4518.05//24B/Dst01o/131201`, `…4518.06//24B/Dst01o/131102` | Seat 1.8T (Bosch 0261207952 / 0261208221) | 0x13C2A | cb | CONFIRMED |
| `42/1/ME7.5/120/4518.KE//24b/Dst5So/121000` | 06A906032GQ | 0x13BE2 | cb | DERIVED |
| `40/1/ME7.5/5/4019.02//24b/Dst01o/210201` | 06A906032HN, HP | 0x13C3C | hs | CONFIRMED |
| `40/1/ME7.5/5/4013.00//24b/Dst02o/210201` | 06A906032HJ | 0x13C3C | hs | CONFIRMED |
| `42/1/ME7.5/120/4013.00//24B/Dst01o/290102` | 06A906032RN | 0x13C3C | hs | CONFIRMED |
| `42/1/ME7.5/120/4518.KE//24b/DstE3o/140301` | 06A906032FT | 0x13C3C | hs | DERIVED |
| `40/1/ME7.5/5/4019.02//24C/Dst02o/220202` | 06A906032HN | 0x13BE8 | hs | CONFIRMED |
| `40/1/ME7.5/5/4013.00//24C/Dst03o/110702` | 06A906032HJ | 0x13BE8 | hs | CONFIRMED |
| `40/1/ME7.5/5/4019.00//24C/Dst01o/030702` | 8N0906018BR | 0x13BE8 | hs | CONFIRMED |
| `41/1/ME7.5/51/4019.02//24C/Dst03o/030702` | 06A906032MJ | 0x13BE8 | hs | CONFIRMED (stock MJ; the Unitronic copies are zeroed) |
| `40/1/ME7.5/5/4019.00//24C/Dst02o/041201` | 8N0906018AQ | 0x13BF2 | hs | CONFIRMED |
| `40/1/ME7.1/5/6001.02//22m/DstT1o/270900`, `…DstT2o/011200` | 8D0907551G, N | 0x1382C | g | CONFIRMED |
| `40/1/ME7.1/5/6005.02//22m/DstE1o/110700`, `…DstF1o/110700` | 4B0907551AA, T | 0x1382C | g | CONFIRMED |
| `40/1/ME7.1/5/6010.02//22m/DstA1o/130700`, `…DstB1o/110700` | 4B0907551R, S | 0x1382C | g | DERIVED |
| `40/1/ME7.1/5/6025.02//22m/…` (6 builds) | 4Z7907551, D, E, H, K | 0x1382C | g | DERIVED |
| `40/1/ME7.1/5/6024.02//23g/DstW1o/160300` | 8D0907551F | 0x13A2C | f | CONFIRMED |
| `40/1/ME7.1/5/6005.01//22m/DstC1o/110700`, `…DstC2o/011200`, `…DstD1o/110700` | 8D0907551M, L | 0x137D4 | m | DERIVED |
| `40/1/ME7.5/3/4019.20//24B/Dst06o/020501` | 06A906032HS (0006) | 0x13C3C | hs | CONFIRMED (2026-11-30) |
| `40/1/ME7.5/3/4013.00//24B/Dst01o/171201` | 06A906032LT | 0x13C3C | hs | CONFIRMED (2026-11-30) |
| `40/1/ME7.5/5/4013.00//24b/Dst01o/210700` | 06A906032FC | 0x13C2A | cb | DERIVED (2026-11-30) |
| `42/1/ME7.1.1/5/6030.03//25A/DstU2o/200602`, `43/1/ME7.1.1/5/6011.02//A25an/Dst5A/150502` | 4Z7907551R | 0x1CE0A | r | CONFIRMED (`CDTECTS` empty) |
| `42/1/ME7.1.1/5/6030.03//25A/DstP2o/200602`, `…DstJ4o/090702` | 4Z7907551N, Q | 0x1CE0A | r | CONFIRMED (`CDTECTS` empty) |
| `42/1/ME7.1.1/5/6030.03//25A/Dst02o/230903`, `…Dst48o/030603` | 4Z7907551AA, S | 0x1CE1E | r+?ev6 | DERIVED (`CDTECTS` empty) |
| `40/1/ME7.1/5/6024.02//23g/DstW1o/051000` | 8D0907551Q | 0x13A24 | f+tol | DERIVED |
| `40/1/ME7.5/5/4013.00//24C/Dst01o/101003` | 06A906032SG | 0x13C00 | hs+?dk2p | DERIVED |
| `41/1/ME7.5/51/4019.02//24C/Dst01o/141003` | 06A906032SJ | 0x13C00 | hs+?dk2p | DERIVED |
| `40/1/ME7.5/5/4019.00//24C/Dst02o/021003` | 8N0906018BR | 0x13C00 | hs+?dk2p | DERIVED |
| `40/1/ME7.5/5/4018.10//24B/Dst05o/071003` | 8N0906018CG | 0x13C3E | cb+?dk2p | DERIVED |

Not resolved (table found but the name set is unknown): 4Z7907551T (six
entries differ, not one), 8D0907551AA/T/H/J/K, 4B0907551AH/AL/M/N,
4Z7907551B/C/L/M, the whole 4B0906018 / 8E0909518 family (no XDF; 88–146
entries; the rar pass added stock DA/DP/G/BA/AQ images to work from),
06A906032 X505R (SK/SL/SM/RP/QN), DS/MS/QJ/GT/RN-160603/LP/LQ/PL, the DL
090600 build (table at 0x13CDC, codes differ from the cb reference at 32
positions), 06A906032RK, 022906032CP/CS/B and the other VR6 builds,
0261201235 / 0261207378 (ME7.5.10 1.4 and the 2.3 VR5), and every 1999
`X22k*` build. Several of the new ME7.1.1 images (8H0910560A/J V8,
4D0907558 ME7.1 V8, 022906032GE/BE, 06A906032QK/CC, 8N0906018CA X505I) give
no hit for the locator at all: their table is not preceded by the 0x03xx
run, so even its position is unknown. Each needs an XDF or a bench-confirmed
alignment; the LCS alignment in the survey scripts gives candidates but is
not evidence.

## 4. What the corpus says about tuners

No file in the corpus writes `>= FF00` into a validated table. The "O2
Delete Rev2" DL tune, the "SAI and rear O2 delete" FC tune, the
4Z7907551R OEM+ files and the RK "offroad" file all leave the `CDT*` table
untouched (they use the 0x0181xx `CD*` codewords; the RK offroad file
changes three bytes at 0x02A01A–C, which is the ME7.1.1 equivalent). Only
the two Unitronic files touch it, and they write 0. So the inhibit route is
documented but, in this corpus, unused by the aftermarket — hence
PROVISIONAL until bench-proven.

## 5. What was built

- `reference/cdt_layouts.json`: the six name lists, the XDF descriptions,
  and per build: start, list, confidence, part numbers, stock codes.
- `meseventool/cdt.py`: `layout_for(version_string)`, `CDTLayout.address /
  stock_code / verify`, `locate_block(rom)`.
- `FaultPathPatchDef` (patches.py): STOCK when the word equals the build's
  stock code, PATCHED when `>= FF00`, UNKNOWN on 0 or any other value,
  NOT_APPLICABLE without a validated build or when the name is not in that
  build's table, MISSING when the delimiters are not where the layout says.
  Apply writes `0xFFFF`; revert writes the stock code.
- 37 **Fault Path Inhibit** entries (missing vehicle-side signals,
  immobiliser paths, removed emissions hardware, VVT), all PROVISIONAL.
- Preset "Standalone swap (race: no cluster / ABS / switches)" = keep-MAF
  members plus 25 optional fault-path members; the two existing swap
  presets gain the three immobiliser fault paths as optional members.

## 6. Still open

1. **Bench proof** of the inhibit: one ME7.5 06A ECU on the bench, unplug
   the vehicle speed input (or any path in the table), confirm no DTC is
   stored and the MIL stays off with `CDTVFZ = FFFF`, then confirm the DTC
   returns on revert. This single test promotes every entry from
   PROVISIONAL.
2. The unresolved builds above; 8D0907551M is the most used 2.7T ECU and
   is currently DERIVED, so a bench check there is worth doing.
3. Stock zeros inside tables (`CDTECTS` on 4Z7 ME7.1.1, several on the
   4B0906018 family): the FR forbids 0, yet Bosch shipped it; probably
   paths compiled out of that build. Not touched by the tool.
4. Configuration codewords (`CWCANKBI`, `CWMSRCAN`, `CWKUPPL`, …) from the
   scope doc are still unstudied; they change behaviour, not just reporting,
   and need the FR text per codeword.
