"""
Review items closed 2026-11-30:
  B7  Readiness Flags gated to the one DL build it was confirmed on
  B8  2.7T Knock Retard Code Disable needle carries its surrounding code
  A8  2.7T MSLUB entry re-anchored, revertable, early-1999 builds excluded
  C10 06A906032RK is ME7.1.1 2.0 N/A, not ME7.5 1.8T
"""
import pytest
from meseventool.rom import ROMImage
from meseventool.needle import Searcher
from meseventool.dpp import extract_dpp
from meseventool.ecu_id import identify, ECUIdentity
from meseventool.patches import ALL_PATCHES, PatchState, OffsetPatchDef, PatchCategory
from meseventool.profiles import detect_rom_profile, get_profile, PROFILE_AWP, PROFILE_20_ME711_06A
from tests.rom_corpus import find_rom


def _patch(name):
    return next(p for p in ALL_PATCHES if p.name == name)


def _load(name):
    path = find_rom(name)
    if not path:
        pytest.skip(name)
    rom = ROMImage.load(path)
    ident = identify(rom)
    return rom, Searcher(rom), detect_rom_profile(ident, extract_dpp(rom)), ident


DL = "06A906032DL_0261206890_v360227_MT_OEM.bin"
DL_BUILD = "40/1/ME7.5/3/4019.20//24b/Dst03o/280800"


# ── build-level gate ─────────────────────────────────────────────────────────

class TestBuildGate:
    def _entry(self, **kw):
        return OffsetPatchDef(name="t", description="", category=PatchCategory.EMISSIONS,
                              anchor_bytes=b"ANCHOR", anchor_offset=6,
                              stock_bytes=b"\x01", patch_bytes=b"\x00",
                              applies_to={"me7.5", "1.8t"}, **kw)

    def test_profile_carries_version_string(self):
        prof = get_profile("06A906032DL", DL_BUILD)
        assert prof.version_string == DL_BUILD
        assert PROFILE_AWP.version_string == ""          # shared object untouched

    def test_allow_list(self):
        e = self._entry(builds={DL_BUILD})
        assert e.check_applicable(get_profile("06A906032DL", DL_BUILD))
        assert not e.check_applicable(get_profile("06A906032DL", "40/1/ME7.5/3/4019.20//24b/Dst02o/090600"))
        assert not e.check_applicable(get_profile("06A906032DL", ""))     # unknown build fails an allow-list

    def test_deny_list(self):
        e = self._entry(exclude_builds={"X"})
        assert not e.check_applicable(get_profile("06A906032DL", "X"))
        assert e.check_applicable(get_profile("06A906032DL", DL_BUILD))
        assert e.check_applicable(get_profile("06A906032DL", ""))        # unknown build passes a deny-list


# ── B7 ───────────────────────────────────────────────────────────────────────

class TestB7ReadinessFlags:
    P = "Rear O2 OBD Readiness Flags"

    def test_confirmed_dl_build_still_stock(self):
        rom, s, prof, ident = _load(DL)
        assert ident.version_string == DL_BUILD
        r = _patch(self.P).detect(rom, s, prof)
        assert r.state == PatchState.STOCK and r.addr == 0x010751

    @pytest.mark.parametrize("name", ["8N0906018J.bin", "06A906032HN.bin", "18CM.Bin"])
    def test_other_fw40_builds_not_applicable(self, name):
        rom, s, prof, _ = _load(name)
        assert "1.8t" in prof.platforms and "me7.5" in prof.platforms
        assert _patch(self.P).detect(rom, s, prof).state == PatchState.NOT_APPLICABLE

    def test_same_bytes_other_build_not_applicable(self):
        """A ROM whose seven sites happen to read 03 on another build is still N/A."""
        rom, s, _, _ = _load(DL)
        other = get_profile("06A906032DL", "40/1/ME7.5/3/4019.20//24b/Dst02o/090600")
        assert _patch(self.P).detect(rom, s, other).state == PatchState.NOT_APPLICABLE


# ── B8 ───────────────────────────────────────────────────────────────────────

class TestB8KnockRetardCode:
    P = "Knock Retard Code Disable (2.7T ME7.1)"

    def test_bare_three_loads_do_not_match(self):
        """The old needle matched any F2F4 .. F6F4 .. F2F4 .. 6844 run and, worse,
        reported the patched form on any three loads in a row."""
        rom = ROMImage(data=bytearray(0x100000))
        rom.data[0x40000:0x4000E] = bytes([0xF2, 0xF4, 0x10, 0x20, 0xF6, 0xF4, 0x30, 0x40,
                                           0xF2, 0xF4, 0x50, 0x60, 0x68, 0x44])
        rom.data[0x50000:0x5000E] = bytes([0xF2, 0xF4, 0x10, 0x20, 0xF2, 0xF4, 0x30, 0x40,
                                           0xF2, 0xF4, 0x50, 0x60, 0x68, 0x44])
        r = _patch(self.P).detect(rom, Searcher(rom), None)
        assert r.state == PatchState.MISSING

    def test_real_site_round_trip(self):
        rom, s, prof, _ = _load("8D0907551M-0001.bin")
        p = _patch(self.P)
        r = p.detect(rom, s, prof)
        assert r.state == PatchState.STOCK
        assert bytes(rom.data[r.addr:r.addr + 2]) == b"\xF6\xF4"
        original = bytes(rom.data)
        assert p.apply(rom, r)
        r2 = p.detect(rom, Searcher(rom), prof)
        assert r2.state == PatchState.PATCHED and r2.addr == r.addr
        assert p.revert(rom, r2)
        assert bytes(rom.data) == original

    def test_patched_form_only_detected_with_context(self):
        rom, s, prof, _ = _load("8D0907551M-0001.bin")
        p = _patch(self.P)
        r = p.detect(rom, s, prof)
        # corrupt one context byte: the site must no longer be claimed
        rom.data[r.addr - 16] ^= 0xFF
        assert p.detect(rom, Searcher(rom), prof).state == PatchState.MISSING


# ── A8 ───────────────────────────────────────────────────────────────────────

class TestA8MSLUB:
    P = "SAP MSLUB Airflow Table Zero (2.7T)"
    STOCK = bytes([0x00, 0x0B, 0x00, 0x26, 0x00, 0x3D, 0x00, 0x4C,
                   0x00, 0x54, 0x00, 0x57, 0x00, 0x57])

    def test_apply_redetects_and_reverts(self):
        rom, s, prof, _ = _load("8D0907551M-0001.bin")
        p = _patch(self.P)
        r = p.detect(rom, s, prof)
        assert r.state == PatchState.STOCK
        assert bytes(rom.data[r.addr:r.addr + 14]) == self.STOCK
        original = bytes(rom.data)
        assert p.apply(rom, r)
        r2 = p.detect(rom, Searcher(rom), prof)
        assert r2.state == PatchState.PATCHED and r2.addr == r.addr
        assert p.revert(rom, r2)
        assert bytes(rom.data) == original

    @pytest.mark.parametrize("name", ["8D0907551A-0002.bin", "8D0907551D-0001.bin",
                                      "4B0907551F.bin", "4B0907551K-0003.bin"])
    def test_early_1999_builds_not_applicable(self, name):
        """Stock bytes at the site are zeros on these builds: never PATCHED."""
        rom, s, prof, ident = _load(name)
        assert ident.version_string.startswith("42/1/ME7.1/5/60")
        assert _patch(self.P).detect(rom, s, prof).state == PatchState.NOT_APPLICABLE

    def test_late_1999_build_with_stock_table_applies(self):
        """8D0907551B is also an X22k* build but carries the real table."""
        rom, s, prof, ident = _load("8D0907551B-0001.bin")
        assert "X22ka" in ident.version_string
        r = _patch(self.P).detect(rom, s, prof)
        assert r.state == PatchState.STOCK


# ── C10 ──────────────────────────────────────────────────────────────────────

class TestC10RK:
    VS = "45/1/ME7.1.1/120/C1103J//24L/U1M05L60/060704"

    def test_profile_by_identity(self):
        prof = get_profile("06A906032RK", self.VS)
        assert prof.name == PROFILE_20_ME711_06A.name
        assert prof.ecu_hw == "ME7.1.1"
        assert "na" in prof.platforms and "me7.1.1" in prof.platforms
        assert "1.8t" not in prof.platforms and "turbo" not in prof.platforms
        assert prof.codeword_layout is None               # C1103J unverified

    def test_other_06a_still_awp(self):
        assert get_profile("06A906032DL", DL_BUILD).name == PROFILE_AWP.name
        assert get_profile("06A906032RN", "40/1/ME7.5/5/4013.00//24b/Dst02o/250900").name == PROFILE_AWP.name

    def test_real_rk_rom(self):
        rom, s, prof, ident = _load("06A906032RK.bin")
        assert ident.version_string == self.VS
        assert prof.name == PROFILE_20_ME711_06A.name
        # no ME7.5 1.8T entry may be offered on it
        for p in ALL_PATCHES:
            if {"me7.5", "1.8t"} & set(p.applies_to) and p.applies_to:
                assert p.detect(rom, s, prof).state == PatchState.NOT_APPLICABLE, p.name

    def test_identity_without_version_string_is_not_1_8t(self):
        """Even by part number alone the RK prefix lands on the ME7.1.1 profile."""
        prof = detect_rom_profile(ECUIdentity(vmecuhn="06A906032RK"), extract_dpp(ROMImage(data=bytearray(0x100000))))
        assert prof.name == PROFILE_20_ME711_06A.name
