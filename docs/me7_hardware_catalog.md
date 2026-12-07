# ME7 hardware catalog: measured ECU differences

Facts in this file come from KTAG dumps (`.FLS` external flash, `.EPR` 95040 EEPROM,
`.MPC` C167 mask ROM) and from bench sessions with a KKL cable (FT232R) on a bench
harness, December 2026. Dumps are not committed. Anything not measured is marked
**unverified**. Other docs here (e.g. [ecu_compatibility.md](ecu_compatibility.md))
carry older claims; where they disagree, this file says which measurement disagrees.

## Per-ECU table

"Startup" is the first four bytes of the flash image (the reset/startup vectors).
"Mask ROM" is the SHA-1 prefix of the 32 KB `.MPC`: two images have been seen, **A**
(`f213924b12`) and **B** (`88c44877ca`).

| Part number | Bosch HW | Software | Startup | Mask ROM | K-line login (`27 01`, sa2_me7) | K-line read (0x23/0x35) | Source |
|---|---|---|---|---|---|---|---|
| 8E0909518AK (A4 B6 1.8T) | 0261208230 | 1037369307 (stock), 1037378109 (Unitronic Stage 1) | `fa 00 cc 76` | A | **accepted** (levels 01, 03) | refused, NRC 11, in 0x86 and 0x85 | KTAG ×3, bench |
| 4B0906018CM (Passat/A4/A6 1.8T) | 0261207435 | 1037366150 | `fa 00 70 64` | B | **accepted** (levels 01, 03; also in 0x89/0x83) | refused, NRC 11 (0x86); loader: NRC 0x90 | KTAG, bench |
| 06A906032DL | 0261206890 | 1037368009 (also a 1037360227 file) | `fa 00 70 64` | B | application: **stub** (NRC 11 outside a session, NRC 10 in 0x81/0x86); **kernel: accepted** after `10 85` (needs pin 121 and immobilizer precondition clear, see below) | **works** in the 0x85 kernel: 1 MB identical to the KTAG file | KTAG, bench |
| 06A906032HN (OEM file on a Mk4 2.0 ECU) | 0261207440 | 1037363908 | `fa 00 70 64` | B | **refused** (as DL) | — | KTAG, bench |
| 06A906032PL (Unitronic, reports 06AUNI032BT) | 0261208188 (stock file) | 1037367517 (stock file) | `fa 00 70 64` | B | **refused** (as DL) | — | KTAG, bench |
| 06A906032RN | 0261208450 | 1037368613 | `fb 00 70 64` (Unitronic Uni2+ file) | B | application: stub (as DL); **kernel: accepted** after `10 85` (immobilizer already off) | kernel **refuses** RequestUpload (`7F 35 11`); boot mode reads it | KTAG, bench |
| 06A906032LQ | 0261207956 | 1037367519 | `fa 00 70 64` | B | not bench-tested | — | KTAG |
| 06A906032HS | 0261207446 | 1037363354 | `fa 00 70 64` | B | ECU dead (corroded pins) | — | KTAG |
| 06A906032LP | 0261207955 | 1037367518 | — | — | — | — | file only (Unitronic Stage 2) |

What the table shows:

- **Mask ROM follows the startup group exactly**: every `fa 00 cc 76` image pairs with
  mask ROM A, every `fa 00 70 64` image with mask ROM B.
- **The 06A906032 login refusal is explained by the application firmware** (DL, traced
  and bench-tested 2026-12-05; see "06A906032: SecurityAccess stub" below): its
  SecurityAccess handler is a stub, and the real seed/key lives in the programming
  kernel. Not the mask ROM, startup code or EEPROM.
- **K-line read:** the applications refuse 0x23/0x35. The 06A906032DL kernel (after
  `10 85`) serves RequestUpload: the full 1 MB matched the KTAG file. On the 4B0906018CM
  the loader refused uploads with NRC 0x90 in data formats 00/11/01/10, so check per
  image; the C167 bootstrap loader (below) reads any of them.
- The `ecu_compatibility.md` hardware split "Bosch `0 261 206 8xx` (DL, HN) / VDO
  `0 261 206 9xx` (RN, LP, PL)" does not match these hardware numbers (HN 0261207440,
  RN 0261208450, LP 0261207955, PL 0261208188); the MAF-channel claim attached to it is
  **unverified**.

## CPU

- Bosch-coded Infineon C167-family parts, e.g. `Infineon B59233 1037350115 ©BOSCH FA
  ©SIEMENS 95` (4B0906018CM, date code 0410) and `B59271 10373…` (another 4B0906018
  board). The `1037…` line is in Bosch's software-number format and appears to number
  the mask-ROM contents.
- **Not ST10F27x**, and no internal program flash: the program is in a 1 MB external
  AM29F800BB (bottom boot: 16 K, 8 K, 8 K, 32 K, then 15 × 64 K sectors). KTAG labels
  the micro "ST10C167"; the parts are Infineon.
- The 32 KB mask ROM is factory-programmed (C167CR/CS datasheets: "On-Chip Mask ROM");
  it cannot be reflashed. It can be switched off in software (SYSCON.ROMEN): the Bosch
  startup sets `SYSCON = E604h` then `E204h`, i.e. ROMEN cleared once running from
  external flash.
- Clock: **f_CPU = 24 MHz, measured** on the 4B0906018CM in boot mode. Async baud is
  f_CPU / (32 × (S0BG+1)) (C167CR UM ch. 11), and S0BG = 18, 12 and 5 talked at
  ~39.5 k, 57600 and 125000 as 24 MHz predicts. (Reading S0BG returns the running baud
  timer, not the reload value, so the BSL's own setting cannot be read back.) An older
  note in `reference/st10f27x` said 16 MHz without a source.
- Crystal: **8 MHz, derived.** RP0H read in boot mode is `00C1`; RP0H latches P0H at
  reset, and CLKCFG = RP0H.7–5 = `110` selects f_CPU = f_OSC × 3 (C167CR UM, table 6-1).
  24 MHz / 3 = 8 MHz. The other RP0H fields: SALSEL `00` (only A19–A16 driven), CSSEL
  `00`, WRC `1`. The crystal marking itself has not been read.
- Scope: these CPU facts are for the **ME7.5** boards above. ME7.1.1 differs: the
  07K906032S board carries an ST10F275-CEA plus a Bosch-coded Infineon second processor
  (see below).

## ME7.1.1 07K906032S (2.5): board photographed

07K906032S, Bosch HW 0261201129, label date 06-08-16, PCB 1 268 314 841-5. Markings:

| Part | Marking |
|---|---|
| Main CPU | **ST ST10F275-CEA** (ST10 with internal flash) |
| Second processor | Infineon `B00017 1037366768 ©BOSCH HA ©SIEMENS 95` (Bosch-coded, like the ME7.5 CPUs) |
| External flash | AMD AM29F800BB-55SE0 |
| SRAM (back) | NEC D431000AGW-80Y (1 Mbit) |
| EEPROM (back) | ST SO-8, marking not legible in the photo |
| Drivers | Infineon TLE7209-2R; Bosch 30578 SL882.1 (×2), 30424, 30397, 30533 |

So at least this ME7.1.1 uses an ST10F275, unlike the ME7.5 boards (Bosch-coded C167 with
mask ROM). The 07K906032Q image below fits that.

## ME7.1.1 07K906032S: bench (K-line), 2026-12-04

FT232R KKL on pin 43 (K-line); CAN not wired.

- **Wake:** fast init at header 0x10, key bytes `EF 8F`. 5-baud at 0x01 and 0x11 got no
  sync. No `55 KB1 KB2` table in the external flash.
- **Ident:** 0x87 is a version record (`P0000 A00.000`), part number from 0x9B
  (`07K906032S  9652`), 0x88 and 0x90 both return the VIN, 0x91 `07K906032Q`
  (hardware part), 0x92 `0261201129`, 0x94 `1037383589`. 0x9C preconditions `0x02`.
- **Login:** `27 01` in the default session (or after `10 89`) with the ME7 key
  (sa2_me7, index 0x3F, five rounds) → `67 02 34`. One unanswered seed or refused key
  makes every later `27 01`, in every session, answer `7F 27 10` until a power cycle
  (still locked after 92 s).
- **Read:** after the login, `10 86` (no baud byte) and RequestUpload (`75 3F`, 63-byte
  blocks). `10 85` with any baud byte answers `7F 10 12`. Upload map: 0x000000–0x00FFFF
  refused (`7F 35 52`); 0x010000–0x0BFFFF code; 0x0C0000–0x0DFFFF mostly `FF`;
  0x0E0000–0x0F7BFF data, with live RAM at 0x0F4000; 0x0F7C00–0x0FFFFF refused;
  0x800000–0x8FFFFF the external 29F800. A single upload of 0x010000+0xF0000 got
  `7F 35 53`; 64 KB pieces worked. About 30 min per MB at 10400.
- **Clock:** `MOV S0BG,#0077h` gives the 10400 rate, so **f_CPU = 40 MHz**
  (40 MHz / (32 × 120) = 10417).
- **Faster session baud: not working.** `10 86 50` and `10 86 64` are accepted
  (`50 86 50`), `10 86 14` is refused (`7F 10 12`), but after the switch the ECU
  answered nothing at any host rate from 9,000 to 136,000 baud (3 % steps).
- **Programming over K-line is refused by design.** The segment-2 KWP stack's session
  handler (0x02B0E4: 0x83, 0x89, 0x85, 0x86) answers `7F 10 12` to `10 85` when the link
  state byte at 0x402C has high nibble 2. The `0x2x` states are set next to the K-line
  (ASC0) code; the `0x3x` states at 0x032AE4–0x032C9A, beside the constants 0x201 and
  0x740 (VW TP 2.0 engine channel), and `0x4x` beside 0x7E0/0x7E8 (OBD CAN). So
  `10 85` is allowed only over CAN. `10 83` is accepted over K-line; inside it `10 85`
  gives `7F 10 33` until a login, then `7F 10 12` for all 256 baud bytes.
- **Boot mode: no answer.** Pin 24 of the 29F800 grounded (the usual ME7.1.1 boot pin),
  ignition-on procedure, `0x00` at 9600 and 57600: only the echo, never the ST10
  acknowledge `D5`. Not resolved (candidates: wrong pad on this board, CAN1_RxD low
  selecting CAN boot, K-line not reaching RxD0 in boot mode).

## ME7.1.1 07K906032Q (2.5 BGQ): file only

One OEM image (HW 0261201127, SW 1037383585, 1 MB). It looks like a different
architecture from the ME7.5 images above, consistent with an ST10 with internal flash
(the 07K906032S board above carries an ST10F275):

- Startup is ASCII `\S26AC00` (`5c 5c 53 32 36 41 43 30`), no ERCSU banner, and no
  Bosch bus-configuration block (no `BUSCON0`/`SYSCON` writes in the first 128 KB).
- Code fills only 0x00000–0x3FFFF (and a little at 0xE0000); the rest is `FF`. This
  is the external flash only: on the 07K906032S the ST10's internal flash
  (0x010000–0x0BFFFF) holds further code that such a file does not contain.
- Far calls (`CALLS seg,caddr`, `DA ss MM MM`) target segments 2, 4, 8–0x0B (~437) as
  well as 0x80–0x83. In the ME7.5 images, calls outside the external flash go almost only
  to segment 0 below 0x8000 (the first 32 KB of flash, mirrored there; see "Mask ROM vs
  flash" below); segments 1–0x3F get none. Code in segments 2–0x0B needs memory that an
  ME7.5 C167 board does not have there.

## Mask ROM vs flash (4B0906018CM)

- The 32 KB mask ROM is **an earlier build of the same Bosch boot code** that occupies
  the first 32 KB of the flash: 28,937 of 32,768 bytes are identical (80 short
  differing runs, e.g. patched addresses and an extra 1,158-byte block at 0x21EE).
- At runtime the segment-0 code is the **flash copy**, not the mask ROM: the startup
  clears SYSCON.ROMEN (`E604h` → `E204h`), and nyetwurk/ghidra-me7-analyzer (MIT) maps
  segment 0 as a mirror of flash 0–0x7FFF on ME7.5. Of the 165 distinct segment-0
  `CALLS` targets in the 4B0906018CM image, 151 follow a `RET`/`RETS` in flash
  0–0x7FFF (148 in the mask ROM, as the code is nearly the same).
- The same tool reports the opposite for a Porsche ME7.2 (512 KB): there segment 0 is the
  mask ROM, not a flash mirror. Check per family.

## Bus configuration (Bosch startup code)

From the mask ROM at offset 0x6474 (mask ROM B; the same bytes sit at 0x6474 of the
4B0906018CM flash image), `MOV reg,#data16` in order:

| Register | Value |
|---|---|
| BUSCON0 (FF0Ch) | 04ADh |
| SYSCON (FF12h) | E604h, then E204h |
| ADDRSEL1 (FE18h) | 3801h |
| BUSCON1 (FF14h) | 040Dh |
| ADDRSEL2 (FE1Ah) | 1007h |
| BUSCON2 (FF16h) | 04ADh |
| ADDRSEL3/4, BUSCON3/4 | 0000h |

The flash image repeats a variant at 0x00DBE0 (BUSCON0 04AEh, ADDRSEL1 3803h,
ADDRSEL2 4800h, BUSCON2 064Eh).

## Connector pins (121-pin): ME7.5 vs ME7.1.1

The same cavity numbers mean different things on the two families. Check which family a
bench guide was written for before wiring: "12 V on 3, 21, 62, 121" mixes them.

| Pin | ME7.5 (1.8T) | ME7.1.1 (Porsche 0261207696 table) |
|---|---|---|
| 3 | KL15 (ignition) | relay-switched DME main power (`U_U_UBR`) |
| 21 | **J271 main-relay drive, ECU output: do not feed 12 V** | **KL15 (ignition), +12 V input** (`U_U_KL15`) |
| 23 | not described in the source | main-relay drive, terminal 85 low side (`A_S_HR`) |
| 43 | K-line | K-line (`DIAK_S`) |
| 62 | KL30 assumed, **unverified** for ME7.5 | KL30, permanent B+ (`U_U_UBD`) |
| 121 | main-relay-switched supply: **needs switched +12 V on the bench** for the programming session (without it `10 85` gives ~100 `7F 10 78` then a reset). **Not needed for boot mode** (bench, user report) | not assigned |

Sources:
- **ME7.5:**
  - pin 21 from HaniCore's 4B0906018DC pin table;
  - pins 3 and 121 from HaniCore's harness-move note ("KL15 3 → 21, relay-switched feed 121 → 3, main-relay drive 21 → 23", moving an ME7.1.1 onto an ME7.5 harness);
  - the pin 121 behaviour measured on the bench 8E0909518AK.
- **ME7.1.1:** HaniCore's generated ME7.1.1 pinout (Porsche board, rows marked VERIFIED there). Other ME7.1.1 boards (e.g. the 07K906032S above) are not checked against it.
- HaniCore (github.com/MartinHani/HaniCore, GPL-3.0) is cited for facts only.

## K-line flashing (VAGFlasher, KWP2000)

Measured on the 4B0906018CM, full 1 MB written and verified:

- fast init at 0x10 → `27 01/02` → `10 85` (with pin 121 fed) → `27 01/02` again (seed
  `00 00 00 00`) → per sector: erase `31 C4`, `34 aaaaaa 11 ssssss`, `36 ...`, `37`,
  checksum `31 C5`.
- **RequestDownload data format must be 0x11** (Bosch compression + XOR "GEHEIM");
  0x00 → `7F 34 40`.
- The ECU's `31 C5` checksum matches the CRC VAGFlasher computes, so unchanged sectors
  can be skipped; the boot sector (0x800000) is writable through the loader.
- Each `10 85` raises the 0x9C attempt counter and sets consistency byte `0x80`, which
  a complete flash did not clear at once; after
  later power cycles the 4B0906018CM reported consistency `0x00` again (attempts 99,
  ok 71). After any 0x85 session the ECU is silent until a key
  cycle. An interrupted flash leaves the loader answering only a 5-baud init at 0x01.
- **`10 85` needs the standard-session login first** on the 4B0906018CM: without it,
  `7F 10 33` (security access denied). After it, the kernel's `27 01` (and `27 03`)
  return a zero seed and accept key `00 00 00 00` (`67 02 34`).

## K-line addresses (5-baud init)

- The ME7 5-baud receiver compares all 8 bits with its address table and ignores parity
  (NefMoto/NefMotoOpenSource#125, docs `ME7-K-line-addresses.md`), so the address must go
  out as 8N1 with bit 7 = 0. Bench A/B on the 4B0906018CM: `0x33` sent as 7O1 (= `0xB3`)
  got no sync; sent as 8N1 it woke the ECU with key bytes `E9 8F`.
- Two table shapes (same NefMoto doc): `0x01` = KWP1281 with `0x11` = KWP2000, or `0x01` =
  KWP2000 and no `0x11`. The 4B0906018CM application table (flash 0x1BA80) has `01`
  (`EF 8F`), `33` (`E9 8F`, OBD; KWP `1A` idents unanswered) and `31`; **no `11`**. The
  `11` entries at flash 0x3D8 are in the boot sector. Entry layout: address, `55`, key
  bytes, expected `~KB2`, KWP1281 flag, address complement, ...

## EEPROM (95040)

- 512 B on the C167 SSC, chip select **P4.7** (active low) on the 4B0906018CM; the
  firmware's driver (flash 0x823134 / 0x823154) sets SSCCON `4637h` and SSCBR `000Bh`
  (1 MHz). NefMoto's docs give the same P4.7 / 512 B for ME7.1 and ME7.5, and **P6.3**
  with a 95040, 95P08 (1 KB) or 95160 (2 KB) for ME7.1.1.
- 32 pages of 16 bytes; bytes 14–15 (little-endian) are a page checksum:
  `-(sum of bytes 0–13 + page index)` (NefMoto `ME7-eeprom-checksum.md`; some pages also
  subtract 1 per a descriptor bit). Holds on pages 1 and 2 of all 11 dumps here.
- Read in boot mode by VAGFlasher `bsl read --what eeprom`: 512 B in 18 s at 125000.
  Against an older KTAG `.EPR` of the same ECU, 395/512 bytes equal; the rest are the
  flashed part number at 0x1C0 (`4B0906018CM 0006`), cleared fault memory (0x170–0x1BF),
  and the tool code records. 0x112–0x115 changed between every read (a running counter,
  **unverified**).
- Immobilizer (NefMoto `ME7-eeprom-immo.md`): status at **0x012** (`01` active, `02`/`04`
  clear; copy at 0x002), login byte at 0x022. Measured:

| ECU (dump) | 0x012 | K-line login |
|---|---|---|
| 4B0906018CM | `04` | accepted |
| 8E0909518AK Uni1 | `02` | accepted |
| 06A906032HN, 06A906032PL | `02` | **refused** |
| 06A906032DL | `01` | **refused** |

  So the immobilizer byte alone does not explain the 06A906032 refusals (the login is a
  stub; see "06A906032: SecurityAccess stub" below), but it does gate the DL's
  programming session: with `01` the 0x9C precondition bit `0x02` is set and `10 85`
  is refused.

## 06A906032: SecurityAccess stub and the immobilizer precondition

06A906032DL (SW 1037368009), bench 2026-12-05, FT232R KKL, pins 3/62/121 fed:

- **SecurityAccess in the application is a stub.** The KWP service map at flash 0x81A858
  (index by service ID) points `0x27` at entry 8 of the handler table at 0x81A7C0, which
  is 0x83A474: a function that only sends `7F 27 10`. Outside a session the reply is
  `7F 27 11`. The real seed/key handler (attempt counter, `67 xx 34`) sits at
  0x80B0F0–0x80B190 in the kernel area. So the order is **`10 85` first, login after**,
  the reverse of the 4B0906018CM.
- **`10 85` checks the programming preconditions** (ident 0x9C byte 3) after accepting
  the request: with bit `0x02` set (NefMoto's label: immobilizer not authenticated) the
  handler (0x83A17C) answered `7F 10 78` three times, then `7F 10 22`. The immediate
  `7F 10 22` path tests a non-zero word at 0xF89C first (engine speed, per NefMoto).
- Changing only the EEPROM immobilizer status (0x012 and 0x022, `01` → `02`, page 1/2
  checksums fixed) cleared the bit: `10 85` → `50 85 14` after six `78`s, kernel login
  granted, `31 C5` on the boot sector matched the stock file (and did not match with
  one byte changed). Boot mode does not check the immobilizer.
- Without pin 121 (older bench) the same request ended in `7F 10 78`s and silence.
- After `10 85` the ECU answers only a 5-baud init at `0x01` until a power cycle.
- **K-line write, bench 2026-12-07:** VAGFlasher `flash` with the stock file skipped all
  19 sectors (`31 C5` matched) and closed with matching checksums. A copy with one byte
  changed (0x8D0080 `FF` → `5A`, checksums corrected) wrote and verified three sectors
  (0x810000 multipoint entry, 0x8D0000, 0x8F0000 main checksum) in 110 s; the ECU
  started, read back the change over K-line, and the stock file then restored the same
  three sectors in 120 s. Consistency read `0x00` after each power cycle. The 0x9C
  "successful" count rose by more than one per session (3 → 16 → 22), so it is not a
  plain session counter (**meaning unverified**).

**06A906032RN** (bench 2026-12-07, Unitronic Uni2+ file, EEPROM immobilizer already `02`):
same stub and kernel login; preconditions `0x00`, so `10 85` opened at once. Its kernel
answers RequestUpload with `7F 35 11` (the stock DL kernel served it), so the backup came
from boot mode: identical to the KTAG `032rn_uni2+.FLS`. In that file multipoint block 1
(0x800000–0x803FFF) is stored one below its calculated value while block 3 over the same
range matches; the ECU runs it. K-line write round trip as on the DL (one byte + corrected
checksums, then the exact file back), and a final `flash` of the file reported all 19
sectors unchanged.

Precondition byte seen per ECU on this bench: 4B0906018CM, 8E0909518AK, 06AUNI032BT,
06A906032HN/RN `0x00`; 06A906032DL (immobilizer on) and 07K906032S `0x02`.

## Programming flag (P0602 / VAG 16986)

- Pages 30 and 31: bytes 2–7 = the flash tool code (`VAGFLA` after a VAGFlasher flash,
  `NEFMTO` in the older KTAG dump), byte 8 bit 7 = the programming flag (NefMoto#5,
  `P1681-P0602.md`: set by the kernel login, cleared by three matching `33 C5` results
  with no upload open; measured there on 06A906032NL / 4B0906018CH).
- **4B0906018CM, bench 2026-12-04: the kernel login did not set it.** `10 85` + kernel
  `27 01/02` (zero seed), with and without a `27 03` seed request first, nothing written:
  byte 8 stayed `00` and byte 9 (the counter the NefMoto doc says login advances) stayed
  `63`. The only change on pages 30/31 was byte 11, `01` → `00`, in the run without
  `27 03` (meaning **unknown**). Likely reason, **unverified**: here the kernel is entered
  already unlocked (zero seed) and NefMoto's flag path follows a real kernel seed/key.
- One dump here has the flag set: `518ak_uni1 (was 018a)`, page 30 byte 8 = `80`.
- **06A906032DL, bench 2026-12-05:** after the `10 85` probes the 0x9C consistency byte
  read `0x80` (attempts rising by one per session). VAGFlasher `clear-flag` (kernel
  closing checksums over the stock image, all matched) and a power cycle brought it back
  to `0x00`, with the successful count up by one.

## Bootstrap loader (bench read path)

- Pin 121 is not needed in boot mode (bench, user report); it only gates the KWP2000
  programming session.
- Entry: P0L.4 low at the end of reset (the boot pad), then host sends `0x00`; the chip
  autobauds and answers its ID byte. 4B0906018CM: `C5` at 9600 baud through the KKL.
  P0L.4 is data-bus line D4 (Port 0 doubles as the bus); the configuration levels on
  Port 0 are set at reset by external pull-downs against the C167's internal pull-ups (C167CR UM,
  PORT0 section and 19.4 "System Startup Configuration"), so grounding the boot pad is what a fitted D4 pull-down would do.
- The BSL loads 32 bytes to 00'FA40h–FA5Fh and jumps there (C167CR UM ch. 14); data
  reads in the internal ROM area return the mask ROM.
- Reading the external flash needs the bus registers above set first (external bus is
  off in BSL mode when EA is high).
- VAGFlasher `bsl read` (KKL cable, FT232R): full 1 MB of the 4B0906018CM read in
  2 min 19 s at 125000 baud (S0BG=5), identical to the file flashed over the K-line.
  The 32 KB mask ROM: 41 s at 9600, 7.2 s at 57600, 4.2 s at 125000. At 250000 the
  cable's own echo is corrupt, so this cable's limit is between 125000 and 250000.

## Boot-mode write and recovery (VAGFlasher)

All on the 4B0906018CM, FT232R KKL, 125000 baud, December 2026.

- `bsl read --what flash|maskrom|eeprom`: 1 MB in 2 min 19 s; 512 B EEPROM in 18 s.
- `bsl write FILE`: ME7 checksum gate, per-sector sums computed on the ECU (all 19
  sectors in 1.1 s), only the sectors that differ are read, erased (AM29F800 word-mode
  cycles as the Bosch kernel uses them: `AA` → 0x80AAAA, `55` → 0x805554), programmed and
  read back. The backup is the complete old flash. Round trip stock → Unitronic Stage 2
  → stock (6 of 19 sectors): 1 min 37 s per write; the ECU booted the Unitronic file;
  each backup equalled the previous file byte for byte.
- `bsl write-eeprom FILE`: only the 16-byte pages that differ (WREN, WRITE `02`/`0A`, WIP
  poll), backup first, refuses a file whose page checksum fails where the ECU's passes.
  Page 31 changed and restored byte for byte.
- So a failed K-line flash or a custom image that does not boot is recoverable with the
  boot pad and a KKL cable, no KTAG.

## Custom firmware: what else runs on the board

From a public NefMoto thread on an ME7.4.4 used as a standalone ECU
(nefariousmotorsports.com/forum/index.php?topic=22623.0, 2024–2025); **not measured on
our ME7.5 boards**:

- A small supervisor MCU ("Überwachungsmodul", identified there as an MC68HC05) talks to
  the C167 over one open-collector line (P2.5 on that ECU) as a pulse-width
  challenge/response at 50 Hz and resets the ECU about 100 ms after a missing answer,
  at once after a wrong one. Firmware that does not answer it resets in a loop. The
  thread lists the 16 challenge/response pulse widths; a reply says the scheme is
  described in Bosch's MED9.1 function frame ("FUUMKOM", EGAS monitoring concept).
- The "30380" chip is the CC650 knock IC with a 16-channel ADC (thread, prj).
- The same thread traces the EEPROM to CS P4.7, CLK P3.13, MTSR P3.9, MRST P3.8, as
  measured here, and quotes the same port-setup function we found in the 4B0906018CM.
- A reply says ME7.1 and ME7.5 boards carry a second C167; the ME7.4.4 has one.
  **Unverified** for the boards here (the 07K906032S ME7.1.1 does have a second
  Bosch-coded processor, photographed).
