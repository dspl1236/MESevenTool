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
| 06A906032DL | 0261206890 | 1037368009 (also a 1037360227 file) | `fa 00 70 64` | B | **refused** at all 14 levels: NRC 11 outside a session, NRC 10 in 0x81/0x86 | — | KTAG, bench |
| 06A906032HN (OEM file on a Mk4 2.0 ECU) | 0261207440 | 1037363908 | `fa 00 70 64` | B | **refused** (as DL) | — | KTAG, bench |
| 06A906032PL (Unitronic, reports 06AUNI032BT) | 0261208188 (stock file) | 1037367517 (stock file) | `fa 00 70 64` | B | **refused** (as DL) | — | KTAG, bench |
| 06A906032RN | 0261208450 | 1037368613 | `fb 00 70 64` (Unitronic Uni2+ file) | B | not bench-tested | — | KTAG |
| 06A906032LQ | 0261207956 | 1037367519 | `fa 00 70 64` | B | not bench-tested | — | KTAG |
| 06A906032HS | 0261207446 | 1037363354 | `fa 00 70 64` | B | ECU dead (corroded pins) | — | KTAG |
| 06A906032LP | 0261207955 | 1037367518 | — | — | — | — | file only (Unitronic Stage 2) |

What the table shows:

- **Mask ROM follows the startup group exactly**: every `fa 00 cc 76` image pairs with
  mask ROM A, every `fa 00 70 64` image with mask ROM B.
- **The 06A906032 login refusal is not explained by the mask ROM or the startup code.**
  The 4B0906018CM has the same mask ROM (B) and startup bytes as the 06A906032s and
  accepts the login. Open lead: the EEPROM. The DL reported 0x9C precondition bit
  `0x02` (labelled "immobilizer not authenticated" in NefMoto's documentation), but
  the HN refused with that bit clear. Of the 512 B EEPROMs, only the 4B0906018CM's has
  byte 0x0F = `A5` (all others `5A`). **Unverified as a cause.**
- **No K-line read** on any firmware tested: the application refuses 0x23/0x35, and the
  programming loader refuses them with NRC 0x90 in data formats 00/11/01/10. Reading
  needs the C167 bootstrap loader (below).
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

## ME7.1.1 07K906032Q (2.5 BGQ): file only

One OEM image (HW 0261201127, SW 1037383585, 1 MB). It looks like a different
architecture from the ME7.5 images above, consistent with an ST10 with internal flash
(the 07K906032S board above carries an ST10F275):

- Startup is ASCII `\S26AC00` (`5c 5c 53 32 36 41 43 30`), no ERCSU banner, and no
  Bosch bus-configuration block (no `BUSCON0`/`SYSCON` writes in the first 128 KB).
- Code fills only 0x00000–0x3FFFF (and a little at 0xE0000); the rest is `FF`.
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

## Bootstrap loader (bench read path)

- Pin 121 is not needed in boot mode (bench, user report); it only gates the KWP2000
  programming session.
- Entry: P0L.4 low at the end of reset (the boot pad), then host sends `0x00`; the chip
  autobauds and answers its ID byte. 4B0906018CM: `C5` at 9600 baud through the KKL.
- The BSL loads 32 bytes to 00'FA40h–FA5Fh and jumps there (C167CR UM ch. 14); data
  reads in the internal ROM area return the mask ROM.
- Reading the external flash needs the bus registers above set first (external bus is
  off in BSL mode when EA is high).
- VAGFlasher `bsl read` (KKL cable, FT232R): full 1 MB of the 4B0906018CM read in
  2 min 19 s at 125000 baud (S0BG=5), identical to the file flashed over the K-line.
  The 32 KB mask ROM: 41 s at 9600, 7.2 s at 57600, 4.2 s at 125000. At 250000 the
  cable's own echo is corrupt, so this cable's limit is between 125000 and 250000.
