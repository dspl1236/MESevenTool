# MESevenTool

[![CI](https://github.com/dspl1236/MESevenTool/actions/workflows/ci.yml/badge.svg)](https://github.com/dspl1236/MESevenTool/actions/workflows/ci.yml)
[![Download](https://img.shields.io/github/v/release/dspl1236/MESevenTool?label=Download&logo=windows)](https://github.com/dspl1236/MESevenTool/releases/latest/download/MESevenTool.exe)

ROM editor and patch tool for Bosch ME7.x ECUs (Bosch Motronic ME7.1, ME7.1.1, ME7.5).

**[⬇ Download MESevenTool.exe (Windows)](https://github.com/dspl1236/MESevenTool/releases/latest/download/MESevenTool.exe)**

**CPU:** Infineon C167CR (16-bit, little-endian) — all supported variants.

> **⚠ Work in Progress — Use at Your Own Risk**
>
> This tool is under active development. Features may be incomplete, map
> addresses may be unverified, and patches may not have been tested on all
> hardware variants. **Always read and back up your original ROM before making
> any changes.** Read it twice, compare the files, keep both copies safe.
>
> If you find a bug, incorrect address, or have a ROM dump to contribute,
> please [open an issue](https://github.com/dspl1236/MESevenTool/issues).

**ROM:** 256KB (ME7.1 early), 512KB (ECUFlash extract), or 1MB (ME7.5 full flash).  
**Memory map:** File offset 0x00000 = C167 address 0x800000. No mirroring.

---

## Where does this live?

The VAG tooling is split so that exactly one program touches the car:

| Job | Tool | Talks to the ECU? |
|-----|------|-------------------|
| Edit, patch and checksum ME7.x ROM files | **MESevenTool** (this repo) | No — files only |
| Edit MED9.x ROM files | [MED9Tool](https://github.com/dspl1236/MED9Tool) | No — files only |
| Edit ME17 / MED17 / EDC17 (TriCore) ROM files | TriCoreTool (not public yet) | No — files only |
| Identify, read and flash the ECU | [VAGFlasher](https://github.com/dspl1236/VAGFlasher) | **Yes** — dumb KKL cable (`--interface kkl`, ME7), J2534 cable (K-line for ME7, CAN for ME17), FunkBridge (CAN) or CerberusCAN (all three). ME7 `identify` bench-verified 2026-12-02 on an ME7.5 over an FT232R KKL cable; that ECU never opened its programming session, so ME7 read/flash and the key schedule stay PROVISIONAL; ME17 security access still PROVISIONAL; MED9.1 read-only over TP 2.0 (PROVISIONAL, no flash write) since 2026-12-01 |
| Live data and part-number badge while editing (ME7, K-line) | [KWPBridge](https://github.com/dspl1236/KWPBridge) | Yes — read-only measuring blocks and fault codes. Bench-verified 2026-12-02 on an ME7.5 over an FT232R KKL cable: KW1281 init, ident, groups (standard formula table, five formulas pinned to the ECU's bytes) and DTCs; KWP2000 fast init at header 0x10, ident record and DTCs (that ECU refuses measuring blocks over KWP2000) |
| Wireless CAN/ISO-TP dongle firmware | [FunkBridge](https://github.com/dspl1236/esp32-isotp-ble-bridge-c7vag) | Hardware layer for VAGFlasher (CAN only) |
| Teensy tri-CAN VCI with a K-line head: request-level UDS/ISO-TP and KWP2000 on-device, plus a lossless bus logger | [CerberusCAN](https://github.com/dspl1236/CerberusCAN) | Hardware layer; VAGFlasher drives it with `--interface cerberus` (UDS and TP 2.0 heads verified on a car, K-line head bench-untested) since 2026-12-01 |

So: open and edit here, **Save and Flash…** hands the finished 1 MB file to
VAGFlasher, VAGFlasher identifies the ECU, checks the part number, and
programs it. If something goes wrong on the car side (cable, DLL, seed/key,
erase), it is a VAGFlasher issue; if a map, patch or checksum is wrong, it is
an issue here. Nothing in this repository opens a serial port or a J2534 DLL:
Save and Flash calls VAGFlasher's library for that.

---

## Supported Profiles

| Profile | Part prefix(es) | Engine | ROM | Notes |
|---------|----------------|--------|-----|-------|
| ME7.5 — 06A 1.8T | `06A906032`, `8N0906018`, `1C0906032` | AWP/AWW/AWD/AUM/AUQ/BAM/APH | 1MB | Golf4/Jetta4/TT/A3/S3/Beetle turbo |
| ME7.5 — 225hp 1.8T | `06A906032`, `8N0906018` | AMU/APX/BFV | 1MB | TT Quattro 225, S3 8L |
| ME7.5 — 180hp AUQ | `06A906032`, `8N0906032` | AUQ | 1MB | TT Roadster, some A4 B6 |
| ME7.5 — 06B/4B0 1.8T | `06B906018`, `4B0906018`, `8E0909518` | AWM/AUG/AWT/ATW/AMB | 512KB | A6/Passat/A4 longitudinal |
| ME7.5 — 2.0T FSI | `06F906056` | BWT/BWA/AXX/BPY | 1MB | Golf5 GTI, A3 8P (placeholder) |
| ME7.5 — 2.3 V5 | `071906018` | AGZ/AQN/AZX | 1MB | Passat/Golf V5 (placeholder) |
| ME7.1 — AGU/AEB early | `06A906018`, `8D0907557`, `8D0907559` | AGU/AEB/ANB/AQY | 256KB | A3 8L, Golf4, A4 B5 early |
| ME7.1 — 2.7T biturbo | `8D0907551`, `4B0907551`, `4Z7907551` | AGB/ARE/BES | 1MB | S4 B5, A6 C5, early Allroad |
| ME7.1.1 — 2.7T biturbo | `4Z7907551` | AGB/ARE/BCY | 1MB | Allroad N/Q/R/S/T/AA |
| ME7.1.1 — V8 biturbo | `4D1907558` | BCY/AKH/AQJ | 1MB | RS4 B5, S8 D2 |
| ME7.1 — 2.8 V6 N/A | `078906018` | ACK/ALG/AQD/AMX | 1MB | A4/A6/Passat 30V (placeholder) |
| **ME7.1 — VR6 N/A** | **`022906032`, `021906018`** | **AHG/AZZ/BDE/AXYP/BFH** | **1MB** | **Golf4/Jetta4 VR6, R32** |

---

## Known Stock ROMs — 25 Confirmed

CRC32 catalog covers OEM/unmodified ROM images. Used for stock detection and as
safe baseline before patching.

| CRC32 | Part number | Bosch number | Engine/Variant |
|-------|-------------|-------------|----------------|
| `0x1e1bc31a` | 06A906032DL | 0261206890 | Golf4/Jetta4 AWW 150hp fw4019 Bosch |
| `0x8bb14b75` | 06A906032DL | 0261206890 | Golf4/Jetta4 AWW 150hp fw4019 Bosch rev2 |
| `0x6262fb03` | 06A906032AR | 0261206436 | Golf4/Jetta4 ARZ 150hp fw4013 VDO |
| `0x9372b946` | 06A906032DS | 0261207080 | Bora 2.0 AZG 115hp fw4220 |
| `0xfab1a067` | 06A906032HP | 0261207441 | Bora/Golf4 AUM 180hp fw4019 |
| `0xa9b537b9` | 06A906032HS | 0261207446 | Golf4 AWP 180hp fw4019 Bosch |
| `0x5c0ceeae` | 4B0906018AG | 0261206453 | Passat B5 ATW 150hp 4B0 fw4016 |
| `0x386dcb34` | 4B0906018AT | 0261206532 | Passat B5 APU 150hp 4B0 fw4016 |
| `0xf7b8ce22` | 4B0906018B  | 0261206050 | Passat B5 APU 150hp 4B0 fw4017 |
| `0x9d9a16c4` | 4B0906018BF | 0261206525 | Passat B5 ANB 150hp 4B0 fw4016 |
| `0x28e1e3cc` | 8L0906018M  | 0261206797 | Audi TT 8L AMU 225hp fw4018 |
| `0x7815dae4` | 8D0907559C  | 0261206315 | Audi A4 B5 AGU 150hp 256KB |
| `0x5bbee924` | 06A906018AQ | 0261204678 | Audi A3 8L AGU 150hp 256KB rev1 |
| `0x6d8d38cb` | 06A906018AQ | 0261204678 | Audi A3 8L AGU 150hp 256KB rev2 |
| `0x85dd801e` | 06A906018R  | 0261204673 | VW Golf4 AGU 150hp 256KB |
| `0xb8c7dbce` | 8D0907551A  | 0261206110 | Audi S4 B5 ARE 265hp fw6005 |
| `0x6044f9dd` | 8D0907551D  | 0261206382 | Audi S4 B5 AGB/ARE 250hp fw6001 |
| `0x1c8e82c6` | 022906032E  | 0261206619 | VW Golf4 VR6 AHG 174hp fw6428 ME7.1 |
| `0x3fb4cfcf` | 022906032CS | 0261207881 | Golf4/Jetta4 VR6 AZZ/BDE 197hp ME7.1.1 |
| `0xbe9ea096` | 022906032CS | 0261207881 | Golf4/Jetta4 VR6 AZZ/BDE 197hp ME7.1.1 r2 |
| `0x6be5a4c5` | 022906032CP | 0261207885 | Golf4 R32 3.2L AXYP 240hp ME7.1.1 |
| `0xbc7b5d85` | 022906032EG | 0261208344 | Golf5/R32 3.2L BFH 250hp fw6432 ME7.1.1 |
| `0x01106d6c` | 021906018R  | 0261206814 | VW Golf4 VR6 174hp 512KB fw6228 ME7.1 |

---

## Patches — 41 Total (36 Original + 5 Immo)

### Categories

| Category | Count | Notes |
|----------|-------|-------|
| Emissions | 19 | O2 monitors, SAP, EVAP, catalyst, knock sensor |
| Performance | 5 | Vmax, knock retard, 5th-gear torque mode |
| Fuelling | 6 | MAF Delete / Alpha-N, MAF diagnosis |
| Ignition | 2 | Knock retard disable (1.8T and 2.7T) |
| Diagnostics | 4 | P1681, VVT cam position monitor (3 variants) |
| **Immobiliser** | **5** | **IMMO-OFF and SKC bypass — see below** |

All patches use **needle-based discovery** — no hardcoded file offsets. Works across
all ROM revisions within each firmware family.

### Immobiliser Patches

> **Important:** ROM reflashing does NOT break IMMO. The ECU's 95040/95080/95160
> EEPROM (SOIC-8) stores the SKC independently. Reflashing the same ECU with a
> different ROM leaves the EEPROM untouched and the car continues starting normally.
>
> These patches are only needed when **physically swapping a donor ECU** into a
> different car whose cluster SKC does not match the donor ECU's EEPROM.

| Patch | Platform | Confidence | Notes |
|-------|----------|------------|-------|
| IMMO-OFF — ME7.5 06A/06B/4B0 fw4013/4016/4017/4019 | `me7.5 mpi` | PROVISIONAL | Kill-branch NOP — injection-kill bypass |
| IMMO-OFF — ME7.5 VDO fw4013 variant | `me7.5 mpi` | PROVISIONAL | Alternate needle for VDO-sourced hw |
| IMMO-OFF — ME7.1 2.7T S4/A6 fw6001/6005 | `me7.1 2.7t` | PROVISIONAL | 8D0907551 family |
| IMMO-OFF — ME7.1.1 Allroad/RS4/VR6 R32 | `me7.1` | PROVISIONAL | 4Z7/4D1/022906032CS/CP/EG |
| IMMO SKC Accept-All — ME7.5 | `me7.5` | UNCONFIRMED | SKC comparison bypass (experimental) |

**PROVISIONAL** = needle structure confirmed from disassembly, bench validation pending.  
**UNCONFIRMED** = needle derived from documentation only.

The C167 CPU NOP is `0x00 0x00` (not the same as HD6303 `0x01` or 8051 `0x00`).
The injection-kill is a `JMPR cc_NE` (opcode `0xC1 0xF4`) replaced with two NOPs.

For **ME7.1.1** ECU swaps, also apply the **P1681 Immobiliser Databus CEL Disable**
patch (already CONFIRMED) to eliminate the fault DTC that logs even after the engine
starts.

### Presets — standalone swap

The Patches tab opens with a **Presets** box. A preset is a bundle of
catalogue entries applied as one step; each member is a job ("catalyst
monitor off") with one entry per ECU family or build, and the preset picks
the one whose `detect()` reports STOCK on the loaded ROM. Nothing is guessed:
the preview dialog lists every member with the chosen entry, its confidence
and what will happen (apply / already patched / not applicable / not found /
skipped because the site is modified) before anything is written.

| Preset | Members |
|--------|---------|
| Standalone swap (keep MAF) | IMMO-OFF (PROVISIONAL, required), P1681 CEL (ME7.1.1), CDKAT, CDLSH / CDLSHV / CDLSV, ESKONF heater (2.7T), rear O2 threshold, SAP, EVAP, CDNWS, 5th-gear torque mode |
| Standalone swap (alpha-N, no MAF) | the above plus MAF Delete / Alpha-N (five fw variants) and CDEHFM |
| Standalone swap (race: no cluster / ABS / switches) | keep-MAF plus the fault-path inhibits (below) for vehicle speed, brake and clutch switches, cluster / ABS / climate / gearbox CAN timeouts, EPC and MIL lamps and the removed emissions hardware |

### Fault-path inhibits (CDT* table)

Every ME7 diagnostic path has a 16-bit fault-path code `CDTxyz` in one
sorted table. Bosch's DFPM description says a code at or above `FF00h` blocks
storage of that path in the fault memory, so it raises no DTC and cannot
light the MIL; `00` is forbidden. The catalogue's **Fault Path Inhibit**
entries write `0xFFFF` over the code and revert to the build's stock code.
The table moves and changes membership per software build, so entries resolve
through `reference/cdt_layouts.json` (exact version string → table start,
name list, stock codes; 57 builds, 33 confirmed against XDFs) and report not
applicable on any other build, and on a path the factory left empty (stock
code 0). All entries are PROVISIONAL until bench-proven.
Study and evidence: `docs/me7_cdt_fault_path_block.md`.

A build the catalogue has not verified (no codeword layout) makes the preset
**incomplete**: the codeword members report not applicable and the status bar
says so. The immobiliser member stays PROVISIONAL until a bench start is done;
the dialog flags every unproven entry it is about to write. Scope and the
follow-on work (fault-path `CDT*` codewords, save-and-flash) are in
`docs/swap_preset_scope.md`.

### Save and Flash

The **Save and Flash…** button (File menu, Ctrl+Shift+F) saves the ROM and
flashes it. It refuses outright, with no "save anyway", when any checksum
layer is invalid, the file is not a full 1 MB ME7 image, or KWPBridge is
running (the two cannot share the K-line cable). It saves first when there are
unsaved edits.

**With VAGFlasher installed** in the same Python (`pip install
"vagflasher @ git+https://github.com/dspl1236/VAGFlasher"`), the flash runs
in-process through VAGFlasher's job layer. MESevenTool carries no protocol code
of its own. The dialog:

- runs VAGFlasher's own checksum check on top of MESevenTool's;
- shows a sector table (matched / erasing / writing / verified) and a
  progress bar, with the library's log and hints (login stub, immobilizer
  precondition, seed lockout);
- has an **Identify ECU** button that reads the ident without writing;
- honours **Cancel** until the first erase; from then on the cancel is refused
  and the write runs to the end;
- in **dry run** mode only checks the file and plans the sectors, without
  connecting to the ECU.

Set the interface (**KKL cable** with its COM port, or J2534) under
**Tools → Flasher Settings**.

**Without VAGFlasher**, or with back end "command" or a custom command, the
file goes to a command template instead (default
`vagflasher flash --ecu {ecu} --interface {interface} {file}`; `{ecu}` is
`me7` or `me711` from the loaded ROM; `--host` / `--dll` / `--port` /
`--dry-run` are added from the settings). It runs in a log dialog whose Start
button is the confirmation, and any exit code other than 0 is shown as
"flash NOT confirmed".

VAGFlasher's ME7 K-line path has read, written and restored 06A906032DL and RN
ECUs on an FT232R KKL cable (2026-12-05 to 12-07). On a new ECU, still run
Identify, a dry run and a read on the bench before trusting Save and Flash on
a car. Programming ME7.1.1 (07K) over K-line is refused by the ECU (CAN TP 2.0
only). Details: `docs/swap_preset_scope.md` §5.

---

## Checksum

Three layers, all located by machine-code needles (never a fixed offset).
Ported from me7romtool `fixsums.c` and ME7Sum; validated byte-for-byte
against real ME7.5 ROMs (see `docs/checksum_port_handoff.md`).

1. **Main checksum** — 16-bit LE word sum over 1-3 regions read from a table
   in the ROM (on ME7.5: `0x00000-0x0FBFF` and `0x20000-0xFFFFF`), stored as
   `[sum:u32][~sum:u32]` (at `0xFFFE0` on a 1 MB image).
2. **Multipoint block sums** — a table of `[start][end][sum][~sum]` entries
   (66 on ME7.5) using the same word sum, **not** CRC32.
3. **Main CRC32** — up to four regions CRC32'd in a chain (a short pre-block
   seeds region 1, each result seeds the next) against three constants
   embedded in the verify routine. Absent on some ROMs, which is reported
   as "not present".

`ChecksumManager.verify()` reports each layer; a layer whose needles are
missing is "not verified", never OK, and `fix()` will not write it.
`fix()` runs CRC32 → multipoint → main and returns a fresh `verify()`.
The GUI asks before saving a ROM whose checksums are not all OK.

Calibration page offsets (used for maps and patches, not checksums):
- 256KB ROM (ME7.1 early): `0x30000`
- 512KB ECUFlash extract: `0x70000`
- 1MB full flash: `0xF0000`

---

## ROM Architecture

```
C167 address  File offset   Content
0x800000      0x00000       Start of flash, reset/startup vectors
0x8F0000      0xF0000       Calibration page (1 MB image; 0x70000 in a 512 KB image)
0x8FFFFF      0xFFFFF       End of flash
```

No A15 mirroring — the full flash is live. XDF offsets are flat file offsets.

### Hardware variants

Two PCB sources exist for ME7.5 06A906032:

| Source | Bosch number prefix | MAF ADC | Examples |
|--------|-------------------|---------|---------|
| **Bosch** | `0 261 206 8xx` | AN0 (ch0) | DL, HN, A, B, C |
| **VDO** | `0 261 206 9xx` | AN14 | RN, LP, PL, HL, GL, SL |

Cross-flashing Bosch firmware onto VDO hardware (or vice versa) puts the MAF
signal on the wrong ADC channel → no load signal → won't run correctly.

---

## KWPBridge Integration

When KWPBridge is running and connected:
- ECU part number matched against loaded ROM — mismatch flagged as warning
- Live data channels: RPM, boost pressure, lambda (per bank for V6/V8),
  ignition advance, knock retard, MAF g/s, coolant temp, TPS

---

## Python API

```python
import zlib
from meseventool.rom import ROMImage
from meseventool.ecu_id import identify
from meseventool.dpp import extract_dpp
from meseventool.profiles import detect_profile
from meseventool.known_roms import lookup_rom, is_known_stock
from meseventool.patches import ALL_PATCHES, detect_all
from meseventool.checksum import ChecksumManager

# Load and identify
rom   = ROMImage.load("my_awp.bin")
ecu   = identify(rom)
dpp   = extract_dpp(rom)
prof  = detect_profile(ecu, dpp)
crc   = zlib.crc32(rom.data) & 0xffffffff

print(f"Part:    {ecu.vmecuhn}")
print(f"Bosch:   {ecu.bosch_number}")
print(f"Version: {ecu.version_string}")
print(f"Profile: {prof.name}")
print(f"Stock:   {is_known_stock(crc)}")
known = lookup_rom(crc)
if known:
    print(f"Known:   {known.label}")

# Check all patches
results = detect_all(rom, profile=prof)
for r in results:
    print(f"  {r.patch.name}: {r.state.name}")

# Verify checksums (main sum, multipoint sums, main CRC32)
cm = ChecksumManager(rom)
result = cm.verify()
print(result.summary())
print("All OK" if result.all_ok else "Checksums need fixing")

# Fix checksums after editing; fix() returns a fresh verify()
result = cm.fix()
assert result.all_ok
rom.save("my_awp_patched.bin")
```

---

## Version History

Reconstructed from git in October 2026. `meseventool/version.py` reports
0.2.0 (the first bump since the March numbering slip noted below).

| Version | Date | Changes |
|---------|------|---------|
| main (unreleased) | 2026-11-30 | Fault-path table extended to 57 builds (33 confirmed) from the enlarged corpus: single-insertion lists (`f+tol`, `hs+?dk2p`, `cb+?dk2p`, `r+?ev6`), factory empty slots (`empty_slots`, the allroad `r` builds' `CDTECTS`) reported not applicable |
| main (unreleased) | 2026-11-30 | Save and Flash: checksum-gated save plus hand-over to an external flasher command (VAGFlasher template, Flasher Settings dialog, log dialog with explicit Start). VAGFlasher's ME7 platform landed the same day (clean-room, MIT); first bench run pending. README gains "Where does this live?" |
| main (unreleased) | 2026-11-30 | Fault-path (`CDT*`) layout study: table structure, Bosch inhibit semantics (>= FF00h) from the FR, 42 builds resolved in `reference/cdt_layouts.json`; 37 Fault Path Inhibit entries (PROVISIONAL); third preset "Standalone swap (race)"; immobiliser fault paths added to the swap presets |
| main (unreleased) | 2026-11-30 | Review B7/B8/A8/C10 closed: readiness-flags entry gated to its one confirmed DL build; 2.7T knock-retard code needle carries its context; 2.7T MSLUB entry re-anchored and revertable (early-1999 builds excluded by version string); 06A906032RK gets an ME7.1.1 2.0 N/A profile. Patches can now be gated on exact version strings (`builds` / `exclude_builds`) |
| main (unreleased) | 2026-11-25 | Standalone-swap presets (keep-MAF and alpha-N): plan / apply / revert over the catalogue with a preview dialog, per-member confidence, incomplete-build reporting; swap scope doc; review A8 recorded (2.7T MSLUB entry undetectable after apply) |
| v0.2.0 | 2026-10-15 | October review closed (`docs/review_findings_2026-10.md`): checksum module rebuilt from me7romtool + ME7Sum (all three layers needle-located, `fix(adam.bin)` reproduces me7sum byte for byte); emissions codeword block resolved per software build (06A, ME7.1, ME7.1.1 layouts — fixed "universal" addresses were wrong on 06A and ME7.1.1); patches gated to the ECU they were validated on; multi-site limiter patches write every site; identification by version string and Bosch number, no DPP guessing; map cell precision follows the raw step; 512 KB builds get no 1 MB fallback maps; GUI never loses or mis-saves edits; KWPBridge live data read from the real ME7 groups off the UI thread; EXE ships the XDF data and self-tests in CI; real-ROM tests run against a local corpus (782 passed) |
| | 2026-10 | No patches or maps on an unidentified ROM; Save warns on bad checksums |
| | 2026-09 | Fixed-address patches gated on the ROM's part number; NMAXF kept at NMAXDV + 300 RPM; M3.8/M5.9 datasheet entries moved out of the ME7 catalogue |
| v0.1.16 (version.py) | 2026-04-15 | 4B0907558M CDTES patch |
| v0.1.17 | 2026-03-20 | Universal Vmax hits VR6 ME7.1; 6 patches for the VR6 profile |
| v0.1.16 | 2026-03-20 | Universal patch fixes, Vmax VR6 support, 342 tests |
| v0.1.15 | 2026-03-20 | KFDLULS scale fix (S4M U8 not U16), DigiTool scan |
| v0.1.14 | 2026-03-20 | XDF routing fix, 2.7T axis labels, 12-map S4M pipeline |
| v0.1.13 | 2026-03-20 | 119 known ROMs, axis labels in map table, PROFILE_V8_S4_B6; single-job CI (03-29) |
| v0.1.12 | 2026-03-20 | 17 profiles; only applicable patches shown for the loaded ROM (03-27) |
| v0.1.11 | 2026-03-20 | 106 known ROMs: VW collection complete, DSG/fw4518/T4/Phaeton |
| v0.1.10 | 2026-03-20 | 89 known ROMs, map diff/compare view |
| v0.1.9 | 2026-03-20 | 73 known ROMs, 16 profiles, V8/RS6/W12 families |
| v0.1.8 | 2026-03-20 | 49 known ROMs, confirmed 2.7T map addresses from XDF, 342 tests |
| v0.1.7 | 2026-03-20 | S8 write fix, maps test suite, Ghidra import tool, 339 tests |
| v0.1.6 | 2026-03-20 | 40 known ROMs, confirmed map addresses, heatmap UI, biturbo routing |
| v0.1.5 | 2026-03-20 | VR6 profile (022906032/021906018), V5 profile, KNOWN_ROMS catalog, immo patches (UNCONFIRMED), 316 tests |
| v0.1.4 | 2026-03-16 | ESKONF rear O2 heater patches, P1681 scope fix, CDNWS 4B0906018CM, 262 tests |
| v0.1.3 | 2026-03-16 | OffsetPatchDef + MultiOffsetPatchDef, confirmed O2 delete patches, MAF Delete Alpha-N, Fuel Cut Resume RPM scalar |
| v0.1.2 | 2026-03-16 | Correct ME7.5 flash size (1 MB native, not 512 KB); 2.7T biturbo patches, ME7.1.1 Allroad variants, K-box logging |
| v0.1.1 | 2026-03-16 | KWP integration + Tools menu; Vmax disable (ME7.5 + ME7.1), 5th-gear torque mode |
| v0.1.0 | 2026-03-16 | Initial release: emissions patches, checksum, DPP, ECU ID, 136 tests |

Note: the March commit messages counted up to v0.1.17 while `version.py`
lagged behind and was later set to 0.1.16, so "v0.1.16" appears twice.
v0.2.0 is the first release numbered past that slip.

Current counts: 118 known ROMs, 17 profiles, 41 patches, 608 tests.
The real-ROM tests find their files through `tests/rom_corpus.py`: set
`MESEVENTOOL_ROM_DIR` to a folder of `.bin` dumps (the test names list the
files they want; upload-timestamp prefixes and spacing differences are
ignored). Without a corpus they skip.

---

## Known Limitations

| Area | Issue | Status |
|------|-------|--------|
| **CDKAT address conflict** | Two catalyst monitor patches target 0x0181A1 vs 0x0181A2 — one is wrong. Verify against DAMOS | Needs verification |
| **Profile ambiguity** | AWP/AMU/AUQ share `06A906032` prefix — first match wins. Profile ordering is load-bearing | Document / improve |
| **IMMO SKC Accept-All** | Patch bytes == stock bytes (deliberate no-op until bench validated) | UNCONFIRMED |
| **No atomic save** | `rom.save()` overwrites original without backup or temp-file rename | TODO |
| **Overlapping part prefixes** | `detect_profile()` first-match can pick wrong profile for shared prefixes | TODO |
| **No signed scalar patches** | `ScalarPatchDef` assumes unsigned values only | TODO |

---

## Ghidra Bridge (External)

MESevenTool does not embed Ghidra. The correct workflow is:

1. Open 1MB ROM in Ghidra: Language = **Infineon C167**, base = `0x800000`
   (see also nyetwurk/ghidra-me7-analyzer, MIT, which imports at the same base)
2. Auto-analyze
3. Export confirmed symbol addresses to JSON (`File → Export → JSON`)
4. *(planned)* `tools/ghidra_import.py` will read the JSON and update `known_roms.py`
   map addresses for that specific part number

This keeps Ghidra external and MESevenTool lightweight.
