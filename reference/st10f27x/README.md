# ST10F27x Application Note Reference

Source: STMicroelectronics AN2353 Rev 2 (September 2013)  
Covers: ST10F276 / ST10F275 / ST10F273 / ST10F272 / ST10F271  
> **Correction (2026-12-02).** This page used to say ME7.5 ECUs run an ST10F269/275
> with internal program flash. The ME7.5 boards examined since are **Bosch-coded
> Infineon C167-family parts with no internal flash** — see
> [docs/me7_hardware_catalog.md](../../docs/me7_hardware_catalog.md):
> - CPU markings `Infineon B59233 1037350115 ©BOSCH FA ©SIEMENS 95` (4B0906018CM) and
>   `B59271 10373…` (a second 4B0906018-type board);
> - KTAG reads of ME7.5 ECUs give a 32 KB **mask ROM** (`.MPC`) plus the full program in
>   a 1 MB external AM29F800BB (`.FLS`); the C167 bootstrap loader answers `C5`
>   ("C167 derivatives", C167CR UM ch. 14) on a bench 4B0906018CM.
>
> The ST10 material below is kept as a reference for the C167 core it shares; the
> ME7.5-specific statements in it have been corrected inline.

The ST10F27x is STMicroelectronics' licensed C167 implementation. The instruction set
and memory model are identical to the Infineon C167CR — differences are peripheral and
timing only. The ME7.5 1.8T boards examined here use Infineon C167 parts. **ME7.1.1 has
not been examined**: later ME7.1.1 units (40 MHz class) may use an ST10F27x or a 40 MHz
Infineon C167 variant. A CPU photo or a KTAG read that shows an internal flash area
(instead of a 32 KB `.MPC` mask ROM) would settle it per ECU.

---

## CPU Clock / PLL

Port0 P0H.7:5 sampled at power-on reset selects the PLL multiplier:

| P0H.7 | P0H.6 | P0H.5 | Multiplier | ME7.5 XTAL | CPU clock |
|-------|-------|-------|-----------|------------|-----------|
| 1     | 1     | 1     | ×4        | 4 MHz      | 16 MHz    |
| 1     | 0     | 1     | ×8        | 4 MHz      | 32 MHz    |
| 0     | 1     | 1     | ×1        | 16 MHz     | 16 MHz    | direct drive

**ME7.5 clock: not measured here.** An earlier version of this page claimed 16 MHz (4 MHz
×4); that was not sourced. The open-source HaniCore project lists its ME7.5 4B0906018DC
target as a C167CR at 24 MHz and an 8E0909518AQ at 32 MHz. The bench reader can derive
the clock from the baud-rate register the bootstrap loader sets (S0BG, C167CR UM ch. 11);
until then treat any clock-dependent constant as unverified.

**Implication:** Any timer-based period in the ROM (TVUB, injection pulse width, delay
loops) is in CPU clock ticks. At 16 MHz: 1 tick = 62.5 ns. Consistent across ME7.1
and ME7.5 when both run at 16 MHz. Verify BUSCON startup code if clock differs.

---

## External Memory Interface

ST10F27x external bus → STMicro M29Fxx series NOR Flash (see AN1155).

In ME7.5 ECUs:
- **Program and calibration**: one external AM29F800BB (1 MB, bottom boot) holds the
  whole program; the C167's 32 KB mask ROM holds Bosch startup code. (The ST10F27x
  internal-flash layout does not apply to the ME7.5 boards examined.)

BUSCON0 is SFR **FF0Ch** (C167CR UM, register table; an earlier version of this page
said 0xFF04). The Bosch startup code in the mask ROM (offset 0x6474 in the 018CM/
06A906032 mask ROM) writes, in order: `BUSCON0 = 04ADh`, `SYSCON = E604h` then
`E204h`, `ADDRSEL1 = 3801h`, `BUSCON1 = 040Dh`, `ADDRSEL2 = 1007h`,
`BUSCON2 = 04ADh`, `ADDRSEL3/4 = BUSCON3/4 = 0` (`MOV reg,#data16`, `E6 RR ## ##`).

---

## ADC — MAF Signal Sampling

10-bit SAR ADC. Key parameters for MAF sampling:

| Parameter | Value |
|-----------|-------|
| Sample capacitance Cin | max 5 pF |
| Series input resistance R1 | max 1.5 kΩ |
| Input leakage IOZ1 | max ±200 nA |
| Recommended source impedance | < 1.5 kΩ |

The MLHFM table maps raw ADC counts → airflow (g/s). The ADC transfer is linear
after the input RC filter — MLHFM nonlinearity comes from the MAF sensor curve, not
ADC error. At very high airflow (top 5–10 cells), RC rolloff at high signal slew can
introduce ~2–3 LSB error, but this is below calibration sensitivity.

**MLHFM scaling note:** Scaling all cells by a fixed factor is equivalent to scaling
injector flow — valid because the ADC is not the bottleneck here.

---

## EA/VSTBY — Bench Flash Mode

- EA selects internal ROM vs external memory at reset; it does **not** select the
  bootstrap loader.
- The **bootstrap loader** is entered when **P0L.4 is low at the end of a hardware
  reset** (C167CR UM ch. 14; P0L.2/3/5 also need defined levels, ch. 19). On the bench
  4B0906018CM the boot pad is a via between the Bosch 30380 ASIC and the flash; grounded
  at power-on, the chip answered `C5` at 9600 baud over a KKL cable.

Bench "boot mode" tools (KTAG, Galletto, FGTech, ...) use this P0L.4 bootstrap entry to
read and write the external flash, EEPROM and mask ROM without KWP2000 authentication.

---

## Port0 at Reset

All Port0 pins have internal pull-ups active during reset only. The ECU PCB has fixed
resistors on P0H to permanently select clock config and bus width. After reset, Port0
reverts to normal GPIO.

---

## Oscillator

- **Wide-swing** (ST10F276/275/273): gm 8–35 mA/V
- **Low-power** (ST10F272/271): gm 0.7–6 mA/V
- (ST10F27x oscillator options; the ME7.5 crystal frequency is not measured here — see
  the clock note above.)

---

## ST10F27x vs Infineon C167CR Comparison

| Feature           | Infineon C167CR    | ST10F27x           |
|-------------------|--------------------|--------------------|
| Instruction set   | Full C167          | **Identical**      |
| SFR addresses     | 0xFF00–0xFFFF      | **Identical**      |
| DPP model         | 16 KB pages        | **Identical**      |
| Reset vector      | 0x000000           | **Identical**      |
| Internal RAM      | 2 KB               | 2–16 KB (variant)  |
| Internal Flash    | None               | 256–512 KB         |
| External bus      | Yes                | Yes                |
| CAN               | On-chip            | Via L4969 SPI      |
| Used in           | ME7.5 1.8T (measured: Bosch-coded mask-ROM parts); ME7.1 2.7T per HaniCore (C167CR) | possibly ME7.1.1 (unverified) |

**Bottom line:** The firmware binary format, memory map, and patch approach are
identical. Needle sequences and EXTP/MOV patterns from one family apply to the other.

