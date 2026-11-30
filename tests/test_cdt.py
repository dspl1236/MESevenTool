"""
Fault-path code table (CDT*): layout file, locator, FaultPathPatchDef.
docs/me7_cdt_fault_path_block.md
"""
import struct
import pytest
from meseventool import cdt
from meseventool.rom import ROMImage
from meseventool.needle import Searcher
from meseventool.dpp import extract_dpp
from meseventool.ecu_id import identify
from meseventool.patches import (ALL_PATCHES, FAULT_PATH_PATCHES, FaultPathPatchDef,
                                 PatchState, detect_all)
from meseventool.profiles import detect_rom_profile, get_profile
from meseventool.presets import SWAP_RACE, SWAP_KEEP_MAF, PlanAction
from tests.rom_corpus import find_rom

DL      = "06A906032DL_0261206890_v360227_MT_OEM.bin"
DL_VS   = "40/1/ME7.5/3/4019.20//24b/Dst03o/280800"
HN_VS   = "40/1/ME7.5/5/4019.02//24b/Dst01o/210201"
G_VS    = "40/1/ME7.1/5/6001.02//22m/DstT1o/270900"
M_VS    = "40/1/ME7.1/5/6005.01//22m/DstC1o/110700"


def _load(name):
    path = find_rom(name)
    if not path:
        pytest.skip(name)
    rom = ROMImage.load(path)
    ident = identify(rom)
    return rom, Searcher(rom), detect_rom_profile(ident, extract_dpp(rom)), ident


def _fp(cdt_name):
    return next(p for p in FAULT_PATH_PATCHES if p.cdt == cdt_name)


# ── layout file ──────────────────────────────────────────────────────────────

class TestLayoutFile:
    def test_lists_are_sorted_and_delimited(self):
        for lid, names in cdt._data()["lists"].items():
            assert names[0] == "CDTAAA" and names[-1] == "CDTZZZ", lid
            assert names == sorted(names, key=str.upper), lid
            assert len(names) == len(set(names)), lid

    def test_every_build_is_consistent(self):
        for vs, b in cdt.known_builds().items():
            names = cdt._data()["lists"][b["list"]]
            assert len(b["codes"]) == len(names), vs
            assert b["codes"][0] == 0 and b["codes"][-1] == 0, vs
            empty = set(b.get("empty_slots", []))                      # factory-unused paths, code 0
            assert all(0 < c < 0xFF00 for n, c in zip(names[1:-1], b["codes"][1:-1]) if n not in empty), vs
            assert {n for n, c in zip(names, b["codes"]) if c == 0 and n != "CDTAAA" and n != "CDTZZZ"} == empty, vs
            assert b["confidence"] in ("CONFIRMED", "DERIVED"), vs
            assert b["start"] % 2 == 0 and 0x10000 <= b["start"] < 0x20000, vs

    def test_known_addresses(self):
        """XDF addresses for the builds the XDFs were written on."""
        hn = cdt.layout_for(HN_VS)                      # 06A906032HS XDF applies to this build
        assert hn.start == 0x13C3C and hn.address("CDTVFZ") == 0x13D4E
        assert hn.address("CDTBREMS") == 0x13C58 and hn.address("CDTKUPPL") == 0x13CDE
        assert hn.address("CDTCINS") == 0x13C6A and hn.address("CDTWFS") == 0x13D50
        g = cdt.layout_for(G_VS)                        # 8D0907551G XDF
        assert g.start == 0x1382C and g.address("CDTVFZ") == 0x1397C and g.address("CDTBREMS") == 0x13844
        dl = cdt.layout_for(DL_VS)
        assert dl.address("CDTVFZ") == 0x13D34 and dl.stock_code("CDTVFZ") == 0x0078
        assert dl.address("CDTLSHV") is None            # 06A builds have no CDTLSHV

    def test_unknown_build(self):
        assert cdt.layout_for("") is None
        assert cdt.layout_for("40/1/ME7.5/120/X505R//24D/Dst03o/080404") is None   # SL: not validated
        assert cdt.layout_for("45/1/ME7.1.1/120/C1103J//24L/U1M05L60/060704") is None  # RK

    def test_describe(self):
        assert "Fahrzeug" in cdt.describe("CDTVFZ")
        assert cdt.describe("CDTNOPE") == ""

    def test_m_list_is_g_minus_three(self):
        g = set(cdt._data()["lists"]["g"]); m = set(cdt._data()["lists"]["m"])
        assert g - m == {"CDTSGEEW", "CDTWFS", "CDTWFSRC"} and not (m - g)


# ── locator and verify on real ROMs ─────────────────────────────────────────

class TestRealROMs:
    @pytest.mark.parametrize("name,vs", [
        (DL, DL_VS), ("adam.bin", HN_VS), ("8D0907551G-0001.bin", G_VS), ("8D0907551M-0001.bin", M_VS)])
    def test_locator_agrees_with_layout(self, name, vs):
        rom, _, _, ident = _load(name)
        assert ident.version_string == vs
        lay = cdt.layout_for(vs)
        assert cdt.locate_block(rom) == lay.start
        assert lay.verify(rom)
        for n in lay.names:
            assert cdt.read_code(rom, lay, n) == lay.stock_code(n), n

    def test_corpus_builds_read_their_stock_codes(self):
        """Every build in the layout file still matches a corpus ROM word for word."""
        import glob, os
        from tests.rom_corpus import CORPUS_DIRS
        seen = 0
        for d in [d for d in CORPUS_DIRS if os.path.isdir(d)]:
            for f in glob.glob(os.path.join(d, "**", "*"), recursive=True):
                if not f.lower().endswith((".bin", ".ori")) or os.path.getsize(f) != 0x100000:
                    continue
                rom = ROMImage.load(f)
                lay = cdt.layout_for(identify(rom).version_string or "")
                if lay is None:
                    continue
                words = [struct.unpack_from("<H", rom.data, lay.start + 2 * i)[0] for i in range(len(lay.names))]
                if words == list(lay.codes):
                    seen += 1
                else:
                    # tuned copies may differ (Unitronic zeroes paths); the delimiters must still hold
                    assert lay.verify(rom), f
        if seen == 0:
            pytest.skip("no corpus")
        assert seen >= 20


# ── FaultPathPatchDef ────────────────────────────────────────────────────────

class TestFaultPathPatch:
    def test_entries_resolve_to_known_names(self):
        names = set(cdt.all_names())
        for p in FAULT_PATH_PATCHES:
            assert p.cdt in names, p.cdt
            assert p.confidence == "PROVISIONAL" and p.warning and p.description
            assert p.patch_bytes == b"\xFF\xFF"
        assert all(isinstance(p, FaultPathPatchDef) for p in FAULT_PATH_PATCHES)
        assert all(any(p is q for q in ALL_PATCHES) for p in FAULT_PATH_PATCHES)

    def test_not_applicable_without_build(self):
        rom = ROMImage(data=bytearray(0x100000))
        p = _fp("CDTVFZ")
        assert p.detect(rom, None, None).state == PatchState.NOT_APPLICABLE
        assert p.detect(rom, None, get_profile("06A906032SL", "40/1/ME7.5/120/X505R//24D/Dst03o/080404")).state \
            == PatchState.NOT_APPLICABLE
        # name not in this build's table
        assert _fp("CDTLSHV").detect(rom, None, get_profile("06A906032DL", DL_VS)).state == PatchState.NOT_APPLICABLE

    def test_delimiters_guard(self):
        rom = ROMImage(data=bytearray(0x100000))
        prof = get_profile("06A906032DL", DL_VS)
        rom.data[0x13C16:0x13C18] = b"\x01\x00"          # CDTAAA not zero
        assert _fp("CDTVFZ").detect(rom, None, prof).state == PatchState.MISSING

    @pytest.mark.parametrize("name,cdt_name", [(DL, "CDTVFZ"), (DL, "CDTKAT"), ("adam.bin", "CDTBREMS"),
                                               ("8D0907551G-0001.bin", "CDTCINS"),
                                               ("8D0907551M-0001.bin", "CDTVFZ")])
    def test_round_trip(self, name, cdt_name):
        rom, s, prof, _ = _load(name)
        p = _fp(cdt_name)
        original = bytes(rom.data)
        r = p.detect(rom, s, prof)
        assert r.state == PatchState.STOCK, r.detail
        assert p.apply(rom, r)
        assert struct.unpack_from("<H", rom.data, r.addr)[0] == 0xFFFF
        r2 = p.detect(rom, s, prof)
        assert r2.state == PatchState.PATCHED and r2.addr == r.addr
        # only those two bytes changed
        diff = {i for i, (a, b) in enumerate(zip(bytes(rom.data), original)) if a != b}
        assert diff == {r.addr, r.addr + 1}
        assert p.revert(rom, r2)
        assert bytes(rom.data) == original

    def test_zeroed_by_other_tool_is_unknown(self):
        rom, s, _, ident = _load("uni 630HN.bin")        # Unitronic: CDTKAT etc. zeroed
        prof = get_profile("06A906032MJ", ident.version_string)   # the file carries no part number
        r = _fp("CDTKAT").detect(rom, s, prof)
        assert r.state == PatchState.UNKNOWN and "Zeroed" in r.detail
        assert not _fp("CDTKAT").apply(rom, r)           # we do not touch it
        assert _fp("CDTVFZ").detect(rom, s, prof).state == PatchState.STOCK   # untouched paths still read stock

    def test_derived_m_layout_on_551m(self):
        rom, s, prof, _ = _load("8D0907551M-0001.bin")
        lay = cdt.layout_for(M_VS)
        assert lay.confidence == "DERIVED" and lay.list_id == "m"
        assert _fp("CDTWFS").detect(rom, s, prof).state == PatchState.NOT_APPLICABLE   # not in the M table
        assert _fp("CDTKAT").detect(rom, s, prof).state == PatchState.STOCK

    def test_detect_all_includes_fault_paths(self):
        rom, s, prof, _ = _load(DL)
        states = {r.patch.cdt: r.state for r in detect_all(rom, s, prof) if isinstance(r.patch, FaultPathPatchDef)}
        assert states["CDTVFZ"] == PatchState.STOCK
        assert states["CDTLSHV"] == PatchState.NOT_APPLICABLE
        assert states["CDTNWS"] == PatchState.NOT_APPLICABLE          # 2.7T-only name


# ── preset ───────────────────────────────────────────────────────────────────

class TestRacePreset:
    def test_members_are_fault_paths(self):
        fp = {p.name for p in FAULT_PATH_PATCHES}
        extra = [m for m in SWAP_RACE.members if m not in SWAP_KEEP_MAF.members]
        assert len(extra) >= 20 and all(set(m.patches) <= fp and not m.required for m in extra)

    def test_plan_on_dl(self):
        rom, s, prof, _ = _load(DL)
        plan = SWAP_RACE.plan(rom, s, prof)
        by_job = {m.member.job: m for m in plan.members}
        assert by_job["Vehicle speed fault path inhibited"].action == PlanAction.APPLY
        assert by_job["Immobiliser fault path inhibited"].action == PlanAction.APPLY
        assert all(m.confidence == "PROVISIONAL" for m in plan.members if "fault path" in m.member.job.lower()
                   and m.action == PlanAction.APPLY)

    def test_plan_on_unvalidated_build_skips_fault_paths(self):
        rom, s, prof, _ = _load("032sl_auto_revo_1.bin")
        plan = SWAP_RACE.plan(rom, s, prof)
        fp = [m for m in plan.members if "fault path" in m.member.job.lower() or "timeout" in m.member.job.lower()]
        assert fp and all(m.action == PlanAction.NOT_APPLICABLE for m in fp)


# ── 2026-11-30 extension: single-insertion lists and factory empty slots ─────

Q_VS  = "40/1/ME7.1/5/6024.02//23g/DstW1o/051000"      # 8D0907551Q: f + CDTTOL
SG_VS = "40/1/ME7.5/5/4013.00//24C/Dst01o/101003"      # 06A906032SG: hs + one unnamed entry
R_VS  = "42/1/ME7.1.1/5/6030.03//25A/DstU2o/200602"    # 4Z7907551R: r, CDTECTS is 0 at the factory


class TestExtendedBuilds:
    def test_counts(self):
        b = cdt.known_builds()
        assert len(b) >= 57
        assert sum(1 for x in b.values() if x["confidence"] == "CONFIRMED") >= 33

    def test_single_insertion_lists(self):
        L = cdt._data()["lists"]
        assert L["f+tol"] == L["f"][:149] + ["CDTTOL"] + L["f"][149:]
        assert L["hs+?dk2p"] == L["hs"][:28] + ["CDTDK2P+?"] + L["hs"][28:]
        assert L["cb+?dk2p"] == L["cb"][:28] + ["CDTDK2P+?"] + L["cb"][28:]
        assert L["r+?ev6"] == L["r"][:56] + ["CDTEV6+?"] + L["r"][56:]
        assert "CDTDK2P+?" not in cdt.all_names() and "CDTTOL" in cdt.all_names()

    def test_q_build_has_tol(self):
        lay = cdt.layout_for(Q_VS)
        assert lay.list_id == "f+tol" and lay.confidence == "DERIVED"
        assert lay.address("CDTTOL") == 0x13A24 + 2 * 149 and lay.stock_code("CDTTOL") == 0x007D
        rom, s, prof, _ = _load("Audi_Audi RS4 2.7T 380HP 8D0907551Q 0261207141 360388.ori")
        assert lay.verify(rom)
        assert cdt.read_code(rom, lay, "CDTTOL") == 0x007D
        assert cdt.read_code(rom, lay, "CDTTUM") == lay.stock_code("CDTTUM")
        assert _fp("CDTKAT").detect(rom, s, prof).state == PatchState.STOCK

    def test_sg_build_placeholder_keeps_offsets(self):
        lay = cdt.layout_for(SG_VS)
        assert lay.names[28] == "CDTDK2P+?" and lay.address("CDTDPL") == 0x13C00 + 2 * 29
        rom, s, prof, _ = _load("Skoda_Skoda octavia RS 1.8T AUQ 06A906032SG 0261208532 369039.ori")
        assert lay.verify(rom)
        assert cdt.read_code(rom, lay, "CDTDK2P+?") == 0x016E
        assert cdt.read_code(rom, lay, "CDTDPL") == lay.stock_code("CDTDPL")
        assert _fp("CDTKAT").detect(rom, s, prof).state == PatchState.STOCK

    def test_r_build_empty_slot_is_not_applicable(self):
        lay = cdt.layout_for(R_VS)
        assert lay.confidence == "CONFIRMED" and lay.list_id == "r"
        assert lay.stock_code("CDTECTS") == 0
        assert cdt.known_builds()[R_VS]["empty_slots"] == ["CDTECTS"]
        rom, s, prof, _ = _load("Audi_Audi A6 allroad 2.7T BEL 250HP 4Z7907551R.ori")
        p = FaultPathPatchDef(name="ECTS (test)", description="", cdt="CDTECTS")
        assert not p.check_applicable(prof)
        r = p.detect(rom, s, prof)
        assert r.state == PatchState.NOT_APPLICABLE and "empty slot" in r.detail
        assert _fp("CDTKAT").detect(rom, s, prof).state == PatchState.STOCK
