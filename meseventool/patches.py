"""
meseventool/patches.py
======================
Click-box ECU patches — detectable features that can be toggled on/off.

Two patch types:
  PatchDef       — replaces a fixed byte sequence at a needle-located site
  ScalarPatchDef — reads/writes a single numeric value at a needle-located site

Both self-discover their address by needle search — no hardcoded offsets,
works across all ME7.x variants.

Philosophy (same as HachiROM/DigiTool):
  - Never permanently destroy stock data — always reversible
  - Show current state: STOCK | PATCHED | UNKNOWN | MISSING
  - Group logically: Emissions | Performance | Immobiliser | Comfort | Diagnostics
  - Confidence tracks whether patch is verified on real hardware

Patches marked CONFIRMED are tested on real ROM files.
PROVISIONAL patches are derived from published documentation.
UNCONFIRMED patches need real-ROM validation before use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional, Sequence, List, Set, TYPE_CHECKING

from .rom import ROMImage
from .needle import Searcher
from .ecu_id import is_part_number_tag
from . import cdt as _cdt

if TYPE_CHECKING:
    from .profiles import ROMProfile

# Platform trait wildcard — import lazily to avoid circular dependency
_ANY = "*"


# ── Enums ──────────────────────────────────────────────────────────────────────

class PatchState(Enum):
    STOCK          = auto()   # ROM contains stock bytes
    PATCHED        = auto()   # ROM contains patch bytes
    UNKNOWN        = auto()   # neither stock nor patch pattern matched
    MISSING        = auto()   # needle not found in this ROM variant
    NOT_APPLICABLE = auto()   # patch cannot apply to this ECU platform
                               # e.g. a boost patch on an NA profile


class PatchCategory(Enum):
    EMISSIONS   = "Emissions"
    PERFORMANCE = "Performance"
    IGNITION    = "Ignition"
    FUELLING    = "Fuelling"
    IMMOBILISER = "Immobiliser"
    COMFORT     = "Comfort"
    DIAGNOSTICS = "Diagnostics"
    # Legacy aliases kept for backward compat with test code
    BOOST       = "Performance"
    SPEED       = "Performance"


# ── Result ─────────────────────────────────────────────────────────────────────

@dataclass
class PatchResult:
    patch:  "PatchDef"
    state:  PatchState = PatchState.UNKNOWN
    addr:   int        = 0
    detail: str        = ""


# ── PatchDef ───────────────────────────────────────────────────────────────────

@dataclass
class PatchDef:
    """
    A toggleable byte-level ECU patch.

    needle/mask locate the patch site; stock_bytes and patch_bytes define the
    toggle.  offset is the byte offset from needle hit start to modifiable bytes.

    Platform filtering — leave applies_to empty (default) to apply to all:
      applies_to: set of platform tags that must ALL be present in the profile.
      Tags: "turbo" "na" "narrowband" "wideband" "mpi" "fsi" "me7.5" "me7.1"
            "1.8t" "2.0t" "2.7t" "v6"

    Legacy fields (still accepted, auto-translated to applies_to):
      requires_induction / requires_lambda / requires_fuel / requires_family
    """
    name:        str
    description: str
    category:    PatchCategory | str
    needle:      Sequence[int]
    mask:        Sequence[int]
    offset:      int
    stock_bytes: bytes
    patch_bytes: bytes
    warning:     str       = ""
    confidence:  str       = "UNCONFIRMED"
    notes:       str       = ""
    applies_to:  Set[str]  = field(default_factory=set)
    all_hits:    bool     = False  # if True, apply/revert patches ALL needle hits
    # Legacy requirement lists — translated to applies_to in __post_init__
    requires_induction: List[str] = None   # type: ignore
    requires_lambda:    List[str] = None
    requires_fuel:      List[str] = None
    requires_family:    List[str] = None

    def __post_init__(self):
        assert len(self.needle) == len(self.mask), \
            f"Patch '{self.name}': needle/mask length mismatch"
        assert len(self.stock_bytes) == len(self.patch_bytes), \
            f"Patch '{self.name}': stock/patch bytes length mismatch"
        if self.requires_induction is None: self.requires_induction = []
        if self.requires_lambda    is None: self.requires_lambda    = []
        if self.requires_fuel      is None: self.requires_fuel      = []
        if self.requires_family    is None: self.requires_family    = []
        # Migrate legacy lists into applies_to tag set
        _tag_map = {
            "turbo": "turbo", "na": "na", "biturbo": "turbo",
            "narrowband": "narrowband", "nb": "narrowband",
            "wideband": "wideband",     "wb": "wideband",
            "mpi": "mpi", "fsi": "fsi", "tfsi": "tfsi",
            "me7": "me7.5", "me7.5": "me7.5", "me7.1": "me7.1",
        }
        merged = set(self.applies_to)
        for lst in (self.requires_induction, self.requires_lambda,
                    self.requires_fuel, self.requires_family):
            for r in lst:
                merged.add(_tag_map.get(r.lower(), r.lower()))
        self.applies_to = merged

    def check_applicable(self, profile) -> bool:
        return profile.patch_applies(self)

    def detect(self, rom: ROMImage,
               searcher: Optional[Searcher] = None,
               profile=None) -> PatchResult:
        """
        Locate patch site and return current state.
        NOT_APPLICABLE returned immediately when profile supplied and tags mismatch.
        """
        if profile is not None and not self.check_applicable(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               f"N/A: {profile.induction}/"
                               f"{profile.o2_system}/{profile.fuel_system}")

        s   = searcher or Searcher(rom)
        hit = s.search_one(list(self.needle), list(self.mask))
        if hit is None:
            # Also search with patch_bytes substituted in — handles already-patched ROMs
            # where the stock value has been replaced and the strict needle no longer matches.
            if self.patch_bytes != self.stock_bytes:
                patched_needle = list(self.needle)
                patched_mask   = list(self.mask)
                for i, b in enumerate(self.patch_bytes):
                    patched_needle[self.offset + i] = b
                    patched_mask[self.offset + i]   = 0xFF
                hit2 = s.search_one(patched_needle, patched_mask)
                if hit2 is not None:
                    addr2 = hit2.file_offset + self.offset
                    return PatchResult(self, PatchState.PATCHED, addr2, "Patched (alt needle)")
            return PatchResult(self, PatchState.MISSING, 0,
                               "Needle not found — variant may differ")

        addr = hit.file_offset + self.offset
        if addr + len(self.stock_bytes) > rom.size:
            return PatchResult(self, PatchState.MISSING, addr,
                               "Patch site outside ROM bounds")

        current = bytes(rom.data[addr : addr + len(self.stock_bytes)])
        if current == self.stock_bytes:
            return PatchResult(self, PatchState.STOCK,   addr, "Stock")
        elif current == self.patch_bytes:
            return PatchResult(self, PatchState.PATCHED, addr, "Patched")
        else:
            return PatchResult(self, PatchState.UNKNOWN, addr,
                               f"Modified: {current.hex().upper()}")

    def sites(self, rom: ROMImage, searcher: Optional[Searcher] = None) -> List[int]:
        """Every patch-site address in the ROM, whether the site currently
        holds the stock or the patched bytes.  Needles that include the
        patched bytes (e.g. the Vmax immediate) stop matching once applied,
        so the patched form is searched as well (review D1)."""
        s = searcher or Searcher(rom)
        addrs = {h.file_offset + self.offset
                 for h in s.search(list(self.needle), list(self.mask))}
        if self.patch_bytes != self.stock_bytes:
            patched_needle = list(self.needle)
            patched_mask   = list(self.mask)
            for i, b in enumerate(self.patch_bytes):
                patched_needle[self.offset + i] = b
                patched_mask[self.offset + i]   = 0xFF
            addrs |= {h.file_offset + self.offset
                      for h in s.search(patched_needle, patched_mask)}
        return sorted(a for a in addrs if a + len(self.stock_bytes) <= rom.size)

    def apply(self, rom: ROMImage, result: PatchResult) -> bool:
        """Write patch_bytes at the discovered address. Returns True on success.
        If all_hits=True, patches every site in the ROM."""
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                  PatchState.NOT_APPLICABLE):
            return False
        for addr in (self.sites(rom) if self.all_hits else [result.addr]):
            rom.write(addr, self.patch_bytes)
        return True

    def revert(self, rom: ROMImage, result: PatchResult) -> bool:
        """Write stock_bytes at the discovered address.
        If all_hits=True, reverts every site in the ROM."""
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                  PatchState.NOT_APPLICABLE):
            return False
        for addr in (self.sites(rom) if self.all_hits else [result.addr]):
            rom.write(addr, self.stock_bytes)
        return True


# ── ScalarPatchDef ─────────────────────────────────────────────────────────────

@dataclass
class ScalarPatchDef:
    """
    A single numeric value readable/writable at a needle-located site.

    Used for RPM limits, boost targets, injector corrections.
    Same platform requirement fields as PatchDef.
    """
    name:       str
    description:str
    category:   PatchCategory | str
    needle:     Sequence[int]
    mask:       Sequence[int]
    offset:     int
    size:       int
    big_endian: bool  = True
    scale:      float = 1.0
    offset_val: float = 0.0
    unit:       str   = ""
    min_val:    float = 0.0
    max_val:    float = 65535.0
    warning:    str   = ""
    confidence: str   = "UNCONFIRMED"
    notes:      str   = ""
    applies_to:         Set[str]  = field(default_factory=set)
    all_hits:           bool      = False   # write every needle site (review D1)
    requires_induction: List[str] = None   # type: ignore
    requires_lambda:    List[str] = None
    requires_fuel:      List[str] = None
    requires_family:    List[str] = None

    def __post_init__(self):
        if self.requires_induction is None: self.requires_induction = []
        if self.requires_lambda    is None: self.requires_lambda    = []
        if self.requires_fuel      is None: self.requires_fuel      = []
        if self.requires_family    is None: self.requires_family    = []
        _tag_map = {
            "turbo": "turbo", "na": "na",
            "narrowband": "narrowband", "wideband": "wideband",
            "mpi": "mpi", "fsi": "fsi", "tfsi": "tfsi",
            "me7": "me7.5", "me7.5": "me7.5", "me7.1": "me7.1",
        }
        merged = set(self.applies_to)
        for lst in (self.requires_induction, self.requires_lambda,
                    self.requires_fuel, self.requires_family):
            for r in lst:
                merged.add(_tag_map.get(r.lower(), r.lower()))
        self.applies_to = merged

    def check_applicable(self, profile) -> bool:
        return profile.patch_applies(self)

    def _find_addrs(self, rom: ROMImage,
                    searcher: Optional[Searcher] = None) -> List[int]:
        """Every site holding this value (the needle masks the value bytes,
        so sites keep matching after a write)."""
        s = searcher or Searcher(rom)
        hits = s.search(list(self.needle), list(self.mask),
                        count=0 if self.all_hits else 1)
        return [h.file_offset + self.offset for h in hits
                if h.file_offset + self.offset + self.size <= rom.size]

    def _find_addr(self, rom: ROMImage,
                   searcher: Optional[Searcher] = None) -> int:
        addrs = self._find_addrs(rom, searcher)
        return addrs[0] if addrs else 0

    def _raw_at(self, rom: ROMImage, addr: int) -> int:
        return int.from_bytes(rom.data[addr : addr + self.size],
                              'big' if self.big_endian else 'little')

    def read_all(self, rom: ROMImage,
                 searcher: Optional[Searcher] = None) -> List[float]:
        """Physical value at every site (one per call site)."""
        return [self._raw_at(rom, a) * self.scale + self.offset_val
                for a in self._find_addrs(rom, searcher)]

    def read(self, rom: ROMImage,
             searcher: Optional[Searcher] = None,
             profile=None) -> Optional[float]:
        """Read current physical value. Returns None if needle missing."""
        if profile is not None and not self.check_applicable(profile):
            return None
        values = self.read_all(rom, searcher)
        return values[0] if values else None

    def write(self, rom: ROMImage, value: float,
              searcher: Optional[Searcher] = None,
              profile=None) -> bool:
        """Write a physical value to every site. Rejects out-of-range values."""
        if value < self.min_val or value > self.max_val:
            return False
        if profile is not None and not self.check_applicable(profile):
            return False
        addrs = self._find_addrs(rom, searcher)
        if not addrs:
            return False
        raw = round((value - self.offset_val) / self.scale)
        raw = max(0, min((1 << (self.size * 8)) - 1, raw))
        for addr in addrs:
            rom.write(addr, raw.to_bytes(self.size,
                                         'big' if self.big_endian else 'little'))
        return True


@dataclass
class OffsetPatchDef:
    """
    A byte-level patch located by an anchor string rather than a C167 needle.

    Used for DATA patches — cal table values at known stable offsets — where
    needle-based detection is fragile because the surrounding code varies across
    ROM variants.

    anchor_bytes   : byte string to search for in the ROM (e.g. EROTAN string).
    anchor_offset  : signed offset from the start of anchor_bytes to the patch
                     site.  Negative = before the anchor.
    stock_bytes    : expected bytes at the patch site in stock form.
    patch_bytes    : bytes written when the patch is applied.

    Example — O2 monitor threshold in DL ROM:
        anchor_bytes  = b'06A906032DL'   (EROTAN string at 0x0111E7)
        anchor_offset = -16              (threshold is 16 bytes before EROTAN)
        stock_bytes   = bytes([0x8D, 0x80])
        patch_bytes   = bytes([0x80, 0x73])

    Multiple patches per anchor are not supported — use one OffsetPatchDef per
    patch site if the same anchor has multiple dependent patches.
    """
    name:          str
    description:   str
    category:      PatchCategory | str
    anchor_bytes:  bytes
    anchor_offset: int
    stock_bytes:   bytes
    patch_bytes:   bytes
    warning:       str      = ""
    confidence:    str      = "UNCONFIRMED"
    notes:         str      = ""
    applies_to:    Set[str] = field(default_factory=set)
    # Exact version strings this entry was validated on (empty = any build
    # that passes applies_to) and builds it must never touch.  Checked against
    # ROMProfile.version_string, which detect_rom_profile() fills in.
    builds:         Set[str] = field(default_factory=set)
    exclude_builds: Set[str] = field(default_factory=set)

    def __post_init__(self):
        assert len(self.stock_bytes) == len(self.patch_bytes), \
            f"OffsetPatch '{self.name}': stock/patch bytes length mismatch"
        assert self.anchor_bytes, \
            f"OffsetPatch '{self.name}': anchor_bytes must not be empty"

    def check_applicable(self, profile) -> bool:
        if _profile_unknown(profile):
            return False
        if self.applies_to and not self.applies_to.issubset(set(profile.platforms)):
            return False
        return _build_allowed(self.builds, self.exclude_builds, profile)

    def _find_addr(self, rom: ROMImage) -> int:
        """Return file offset of patch site, or 0 if anchor not found."""
        anchor_pos = bytes(rom.data).find(self.anchor_bytes)
        if anchor_pos < 0:
            return 0
        addr = anchor_pos + self.anchor_offset
        if addr < 0 or addr + len(self.stock_bytes) > rom.size:
            return 0
        return addr

    def detect(self, rom: ROMImage,
               searcher=None,
               profile=None) -> PatchResult:
        if profile is not None and not self.check_applicable(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0, "N/A")

        addr = self._find_addr(rom)
        if addr == 0:
            return PatchResult(self, PatchState.MISSING, 0,
                               "Anchor string not found")

        current = bytes(rom.data[addr : addr + len(self.stock_bytes)])
        if current == self.stock_bytes:
            return PatchResult(self, PatchState.STOCK,   addr, "Stock")
        elif current == self.patch_bytes:
            return PatchResult(self, PatchState.PATCHED, addr, "Patched")
        else:
            return PatchResult(self, PatchState.UNKNOWN, addr,
                               f"Modified: {current.hex().upper()}")

    def apply(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                 PatchState.NOT_APPLICABLE):
            return False
        rom.write(result.addr, self.patch_bytes)
        return True

    def revert(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                 PatchState.NOT_APPLICABLE):
            return False
        rom.write(result.addr, self.stock_bytes)
        return True


# Every fixed address in this catalogue is a flat offset into a full 1 MB
# ME7.5 / ME7.1 flash image.  On a 256 KB ME7.1 dump (cal page at 0x30000)
# or a 512 KB ECUFlash extract the same offset lands in code or in the wrong
# half of the image, so fixed-address patches are never applicable there
# (review B1).
FIXED_ADDR_ROM_SIZE = 0x100000


@dataclass
class FixedAddressPatchDef:
    """Patch at a known fixed address in the ROM — no anchor search needed.

    Used when the target address is stable across all firmware versions
    (e.g. the ME7 codeword block which is always at 0x018194 in all variants).
    A sanity set of expected values is provided to confirm the site before patching.
    """
    name:          str
    description:   str
    category:      PatchCategory
    fixed_addr:    int               # ROM file offset of the byte(s) to patch
    stock_bytes:   bytes             # expected bytes at that address when stock
    patch_bytes:   bytes             # bytes to write when applying patch
    warning:       str    = ""
    confidence:    str    = "UNCONFIRMED"
    notes:         str    = ""
    applies_to:    set    = field(default_factory=set)
    # Image size the fixed address was taken from.  A 256 KB ME7.1 dump or a
    # 512 KB extract puts the same offset somewhere else (review B1).
    rom_size:      int    = FIXED_ADDR_ROM_SIZE
    # Values that equal the patched state but are factory on the ECUs named
    # in factory_off_ecus (part-number tags).  On those ECUs the patch is
    # reported NOT_APPLICABLE instead of PATCHED, so a stock ROM is never
    # shown as modified (review B9).  Elsewhere the value means PATCHED.
    factory_off:      tuple = ()
    factory_off_ecus: tuple = ()
    # Codeword patches: the byte lives at a different address per software
    # build (meseventool.codewords).  ``codeword`` names it, ``layouts`` lists
    # the layouts this entry is validated on, and the address comes from
    # codewords.LAYOUTS[layout][codeword].  ``fixed_addr`` then only documents
    # the primary layout's address.  A profile without a recognised layout tag
    # makes the patch NOT_APPLICABLE (review A7).
    codeword:         str   = ""
    layouts:          tuple = ()
    layout_stock:     dict  = field(default_factory=dict)   # layout → stock bytes

    # Stub fields for compatibility with PatchDef callers
    requires_induction: list = field(default_factory=list)
    requires_lambda:    list = field(default_factory=list)
    requires_fuel:      list = field(default_factory=list)
    requires_family:    list = field(default_factory=list)

    def check_applicable(self, profile=None) -> bool:
        return _fixed_addr_applicable(self.applies_to, profile)

    def _factory_off_ecu(self, profile) -> bool:
        tags = getattr(profile, 'platforms', set()) or set()
        return any(t in tags for t in self.factory_off_ecus)

    def resolve(self, profile=None):
        """(address, stock_bytes) for this ROM, or (None, reason)."""
        if not self.codeword:
            return self.fixed_addr, self.stock_bytes
        from .codewords import layout_from_tags, address
        layout = layout_from_tags(getattr(profile, 'platforms', set()) or set())
        if layout is None:
            return None, "N/A: codeword layout unknown for this ROM build"
        if layout not in self.layouts:
            return None, f"N/A: not validated on the '{layout}' codeword layout"
        addr = address(layout, self.codeword)
        if addr is None:
            return None, f"N/A: {self.codeword} does not exist in the '{layout}' layout"
        return addr, self.layout_stock.get(layout, self.stock_bytes)

    def detect(self, rom: ROMImage,
               searcher=None, profile=None) -> 'PatchResult':
        if not self.check_applicable(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               "N/A" if profile is not None
                               else "N/A: needs the ROM's ECU part number")

        if rom.size != self.rom_size:
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               f"N/A: fixed address only valid on a {self.rom_size // 1024} KB image")

        addr, stock = self.resolve(profile)
        if addr is None:
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0, stock)
        if addr + len(stock) > rom.size:
            return PatchResult(self, PatchState.MISSING, 0, "Address outside ROM")

        current = bytes(rom.data[addr : addr + len(stock)])
        if current == stock:
            return PatchResult(self, PatchState.STOCK,   addr, "Stock")
        elif current in self.factory_off and self._factory_off_ecu(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               f"N/A: already {current.hex().upper()} from the factory on this ECU")
        elif current == self.patch_bytes:
            return PatchResult(self, PatchState.PATCHED, addr, "Patched")
        else:
            return PatchResult(self, PatchState.UNKNOWN, addr,
                               f"Unexpected: {current.hex().upper()}")

    def apply(self, rom: ROMImage, result: 'PatchResult') -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                  PatchState.NOT_APPLICABLE):
            return False
        rom.write(result.addr, self.patch_bytes)
        return True

    def revert(self, rom: ROMImage, result: 'PatchResult') -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                  PatchState.NOT_APPLICABLE):
            return False
        stock = self.stock_bytes
        if self.codeword and self.layout_stock:
            # The stock value can differ per layout: pick the one whose
            # address matches where this result was detected.
            from .codewords import LAYOUTS
            for layout, override in self.layout_stock.items():
                if LAYOUTS.get(layout, {}).get(self.codeword) == result.addr:
                    stock = override
        rom.write(result.addr, stock)
        return True

    def __repr__(self) -> str:
        return f"FixedAddressPatchDef(name={self.name!r}, addr=0x{self.fixed_addr:06X})"


def _profile_unknown(profile) -> bool:
    """True when the profile says the ROM was not identified (PROFILE_UNKNOWN)."""
    return bool(getattr(profile, 'unknown', False))


def _build_allowed(builds, exclude_builds, profile) -> bool:
    """Build-level gate: ``builds`` is an allow-list of exact version strings
    (empty = no restriction), ``exclude_builds`` a deny-list.  A profile that
    carries no version string fails an allow-list (the build is unknown, so
    the entry is not proven for it) and passes a deny-list."""
    vs = getattr(profile, 'version_string', '') or ''
    if builds and vs not in builds:
        return False
    if exclude_builds and vs in exclude_builds:
        return False
    return True


def _fixed_addr_applicable(applies_to: Set[str], profile) -> bool:
    """Applicability for patches written at a hard-coded address.

    Nothing at a fixed address proves the ROM is the right one, so a patch
    gated on a part number is never applicable without a profile carrying
    that part number (see ROMProfile.with_part_number).  Family-gated and
    universal fixed-address patches keep the no-profile = applicable rule.
    """
    if _profile_unknown(profile):
        return False
    if not applies_to:
        return True
    if profile is None:
        return not any(is_part_number_tag(t) for t in applies_to)
    # Use .platforms (same as PatchDef) — .tags doesn't exist on ROMProfile
    return applies_to.issubset(getattr(profile, 'platforms', set()))


@dataclass
class FixedAddressScalarDef:
    """A single numeric value at a known fixed address — no needle search.

    Counterpart of FixedAddressPatchDef for scalars.  min_val/max_val double
    as the sanity window: if the value currently in the ROM falls outside it,
    the address is assumed not to hold this parameter, so read() returns None
    (hidden in the UI) and write() refuses.

    A second parameter that must track this one can be linked: write() then
    also stores value + linked_delta at linked_addr (encoded with
    linked_scale, same size and byte order), and read() requires that site to
    hold a plausible value too.
    """
    name:       str
    description:str
    category:   PatchCategory | str
    fixed_addr: int
    size:       int
    big_endian: bool  = True
    scale:      float = 1.0
    offset_val: float = 0.0
    unit:       str   = ""
    min_val:    float = 0.0
    max_val:    float = 65535.0
    warning:    str   = ""
    confidence: str   = "UNCONFIRMED"
    notes:      str   = ""
    applies_to: Set[str] = field(default_factory=set)
    rom_size:   int      = FIXED_ADDR_ROM_SIZE   # image size the address is valid for
    linked_name:  str           = ""
    linked_addr:  Optional[int] = None
    linked_scale: float         = 1.0
    linked_delta: float         = 0.0

    def check_applicable(self, profile=None) -> bool:
        return _fixed_addr_applicable(self.applies_to, profile)

    def _read_at(self, rom: ROMImage, addr: int, scale: float,
                 offset_val: float = 0.0) -> Optional[float]:
        if addr + self.size > rom.size:
            return None
        raw = int.from_bytes(rom.data[addr : addr + self.size],
                             'big' if self.big_endian else 'little')
        return raw * scale + offset_val

    def _write_at(self, rom: ROMImage, addr: int, value: float, scale: float,
                  offset_val: float = 0.0) -> None:
        raw = round((value - offset_val) / scale)
        raw = max(0, min((1 << (self.size * 8)) - 1, raw))
        rom.write(addr, raw.to_bytes(self.size,
                                     'big' if self.big_endian else 'little'))

    def read_linked(self, rom: ROMImage) -> Optional[float]:
        """Current value of the linked parameter, or None if there isn't one."""
        if self.linked_addr is None:
            return None
        return self._read_at(rom, self.linked_addr, self.linked_scale)

    def read(self, rom: ROMImage,
             searcher: Optional[Searcher] = None,
             profile=None) -> Optional[float]:
        """Current physical value, or None if not applicable / implausible."""
        if not self.check_applicable(profile) or rom.size != self.rom_size:
            return None
        value = self._read_at(rom, self.fixed_addr, self.scale, self.offset_val)
        if value is None or value < self.min_val or value > self.max_val:
            return None
        if self.linked_addr is not None:
            linked = self.read_linked(rom)
            if (linked is None
                    or linked < self.min_val + self.linked_delta
                    or linked > self.max_val + self.linked_delta):
                return None
        return value

    def write(self, rom: ROMImage, value: float,
              searcher: Optional[Searcher] = None,
              profile=None) -> bool:
        """Write a physical value. Refuses if the site fails the sanity check."""
        if value < self.min_val or value > self.max_val:
            return False
        if self.read(rom, searcher, profile) is None:
            return False
        self._write_at(rom, self.fixed_addr, value, self.scale, self.offset_val)
        if self.linked_addr is not None:
            self._write_at(rom, self.linked_addr, value + self.linked_delta,
                           self.linked_scale)
        return True

    def __repr__(self) -> str:
        return f"FixedAddressScalarDef(name={self.name!r}, addr=0x{self.fixed_addr:06X})"


@dataclass
class MultiOffsetPatchDef:
    """
    A patch affecting multiple non-contiguous byte sites, all located relative
    to a single anchor string.

    Used for OBD readiness flag tables where the same logical patch clears
    several scattered bytes across a data table.

    sites : list of (anchor_offset: int, stock_byte: int, patch_byte: int)
            Each tuple names one byte site relative to anchor_bytes.

    Detect logic:
        STOCK       — all sites contain their stock_byte
        PATCHED     — all sites contain their patch_byte
        UNKNOWN     — mixed (some patched, some not)
        MISSING     — anchor not found in ROM
    """
    name:          str
    description:   str
    category:      PatchCategory | str
    anchor_bytes:  bytes
    sites:         List[tuple]   # [(anchor_offset, stock_byte, patch_byte), ...]
    warning:       str      = ""
    confidence:    str      = "UNCONFIRMED"
    notes:         str      = ""
    applies_to:    Set[str] = field(default_factory=set)
    # Exact version strings this entry was validated on (empty = any build
    # that passes applies_to) and builds it must never touch.  Checked against
    # ROMProfile.version_string, which detect_rom_profile() fills in.
    builds:         Set[str] = field(default_factory=set)
    exclude_builds: Set[str] = field(default_factory=set)

    def check_applicable(self, profile) -> bool:
        if _profile_unknown(profile):
            return False
        if self.applies_to and not self.applies_to.issubset(set(profile.platforms)):
            return False
        return _build_allowed(self.builds, self.exclude_builds, profile)

    def _find_anchor(self, rom: ROMImage) -> int:
        """Return file offset of anchor string start, or -1 if not found."""
        return bytes(rom.data).find(self.anchor_bytes)

    def detect(self, rom: ROMImage,
               searcher=None,
               profile=None) -> PatchResult:
        if profile is not None and not self.check_applicable(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0, "N/A")

        anchor_pos = self._find_anchor(rom)
        if anchor_pos < 0:
            return PatchResult(self, PatchState.MISSING, 0,
                               "Anchor string not found")

        stock_count   = 0
        patched_count = 0
        for anchor_off, stock_b, patch_b in self.sites:
            addr = anchor_pos + anchor_off
            if addr < 0 or addr >= rom.size:
                continue
            b = rom.data[addr]
            if b == stock_b:
                stock_count   += 1
            elif b == patch_b:
                patched_count += 1

        total = len(self.sites)
        # Use first site address as the representative addr
        first_addr = anchor_pos + self.sites[0][0] if self.sites else 0

        if stock_count == total:
            return PatchResult(self, PatchState.STOCK,   first_addr, "Stock")
        elif patched_count == total:
            return PatchResult(self, PatchState.PATCHED, first_addr, "Patched")
        else:
            return PatchResult(self, PatchState.UNKNOWN, first_addr,
                               f"Mixed: {stock_count} stock, {patched_count} patched")

    def apply(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                 PatchState.NOT_APPLICABLE):
            return False
        anchor_pos = self._find_anchor(rom)
        if anchor_pos < 0:
            return False
        for anchor_off, _stock_b, patch_b in self.sites:
            addr = anchor_pos + anchor_off
            if 0 <= addr < rom.size:
                rom.write(addr, bytes([patch_b]))
        return True

    def revert(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.addr == 0 or result.state in (PatchState.MISSING,
                                                 PatchState.NOT_APPLICABLE):
            return False
        anchor_pos = self._find_anchor(rom)
        if anchor_pos < 0:
            return False
        for anchor_off, stock_b, _patch_b in self.sites:
            addr = anchor_pos + anchor_off
            if 0 <= addr < rom.size:
                rom.write(addr, bytes([stock_b]))
        return True


# ── C167 helper constants ──────────────────────────────────────────────────────
XX = 0x00   # wildcard in needle/mask
MM = 0xFF   # must-match


# ── Patch catalogue ────────────────────────────────────────────────────────────


@dataclass
class FaultPathPatchDef:
    """
    Inhibits one diagnostic fault path by writing 0xFFFF over its 16-bit
    ``CDTxyz`` fault-path code (see meseventool/cdt.py).  Bosch DFPM §4.2.4:
    a code >= FF00h is the "Sperrbedingung für Fehlerabspeicherung", so the
    path is never stored, raises no DTC and cannot light the MIL.  The path's
    own fallback behaviour (substitute values, limp modes) is unchanged.

    The table address and the stock code come from the build's layout
    (reference/cdt_layouts.json, keyed on the exact version string).  Without
    an identified build, or on a build whose table has not been validated,
    the patch is NOT_APPLICABLE.  A code of 0 — what some commercial tunes
    write — is reported UNKNOWN: the FR forbids it (empty-slot marker) and it
    is not what this entry writes.
    """
    name:         str
    description:  str
    cdt:          str                              # CDT* constant name
    category:     PatchCategory | str = PatchCategory.DIAGNOSTICS
    warning:      str      = ""
    confidence:   str      = "PROVISIONAL"
    notes:        str      = ""
    applies_to:   Set[str] = field(default_factory=set)
    # Shared shape with the other patch kinds so generic code can inspect it.
    needle:       Sequence[int] = ()
    mask:         Sequence[int] = ()
    stock_bytes:  bytes = b"\x00\x00"              # placeholder: the real code is per build
    patch_bytes:  bytes = _cdt.INHIBIT_VALUE.to_bytes(2, "little")

    def layout(self, profile) -> Optional["_cdt.CDTLayout"]:
        vs = getattr(profile, "version_string", "") or ""
        return _cdt.layout_for(vs)

    def check_applicable(self, profile) -> bool:
        if profile is None or _profile_unknown(profile):
            return False
        if self.applies_to and not self.applies_to.issubset(set(profile.platforms)):
            return False
        lay = self.layout(profile)
        return lay is not None and lay.address(self.cdt) is not None and lay.stock_code(self.cdt) != 0

    def detect(self, rom: ROMImage, searcher=None, profile=None) -> PatchResult:
        if profile is None or _profile_unknown(profile):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               "N/A: needs an identified build (version string)")
        if self.applies_to and not self.applies_to.issubset(set(profile.platforms)):
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0, "N/A")
        lay = self.layout(profile)
        if lay is None:
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               "N/A: fault-path table not validated for this build")
        addr = lay.address(self.cdt)
        if addr is None:
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               f"N/A: {self.cdt} is not in this build's fault-path table")
        if lay.stock_code(self.cdt) == 0:
            return PatchResult(self, PatchState.NOT_APPLICABLE, 0,
                               f"N/A: {self.cdt} is an empty slot (stock code 0) on this build")
        if not lay.verify(rom):
            return PatchResult(self, PatchState.MISSING, 0,
                               "Fault-path table delimiters not at the expected offsets")
        v = _cdt.read_code(rom, lay, self.cdt)
        stock = lay.stock_code(self.cdt)
        if v == stock:
            return PatchResult(self, PatchState.STOCK, addr, f"Stock code {stock:#06x}")
        if v is not None and v >= _cdt.INHIBIT_MIN:
            return PatchResult(self, PatchState.PATCHED, addr,
                               f"{v:#06x} >= FF00: fault storage inhibited")
        if v == 0:
            return PatchResult(self, PatchState.UNKNOWN, addr,
                               "Zeroed by another tool (00 is the empty-slot marker, not the inhibit)")
        return PatchResult(self, PatchState.UNKNOWN, addr,
                           f"Unexpected code {v:#06x} (stock {stock:#06x})")

    def apply(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.state is not PatchState.STOCK or result.addr == 0:
            return False
        rom.write(result.addr, self.patch_bytes)
        return True

    def revert(self, rom: ROMImage, result: PatchResult) -> bool:
        if result.state is not PatchState.PATCHED or result.addr == 0:
            return False
        from .ecu_id import identify
        lay = _cdt.layout_for(identify(rom).version_string or "")
        if lay is None or lay.address(self.cdt) != result.addr:
            return False
        rom.write(result.addr, lay.stock_code(self.cdt).to_bytes(2, "little"))
        return True

    def __repr__(self) -> str:
        return f"FaultPathPatchDef(name={self.name!r}, cdt={self.cdt!r})"


ALL_PATCHES: list[PatchDef | OffsetPatchDef | MultiOffsetPatchDef] = [

    # ── Immobiliser ───────────────────────────────────────────────────────────



    # ── Emissions ─────────────────────────────────────────────────────────────





    # ── Performance ───────────────────────────────────────────────────────────


    # ── Diagnostics ───────────────────────────────────────────────────────────


    # ── Dual-bank rear O2 (2.7T biturbo, V6) ─────────────────────────────────


    # ── EVAP ──────────────────────────────────────────────────────────────────


    # ── Knock protection ──────────────────────────────────────────────────────

    PatchDef(
        name        = "Knock Retard Disable",
        description = ("Disables the ignition retard response to knock sensor "
                       "events.  Timing will NOT pull back under knock.  "
                       "USE WITH EXTREME CAUTION — only for engine-out dyno "
                       "calibration on a fresh build where knock must be "
                       "diagnosed separately.  Catastrophic if used on the road."),
        category    = PatchCategory.IGNITION,
        # EXTP + MOVBZ r4, ERKSP + CMP r4, #max — the knock retard accumulator load.
        # Changing the CMP operand to #0 means the comparison always reads zero
        # retard → the retard application branch never triggers.
        needle      = [0xD7, 0x40, XX, XX,   # EXTP  #seg, #1
                       0xF2, 0xF4, XX, XX,   # MOVBZ r4, [R4+d16]  (ERKSP load)
                       0x46, 0xF4, XX, XX,   # MOVBZ r4, [R4+d16]  (compare load)
                       0x9D, XX],            # JMPR  cc_Z, skip_retard
        mask        = [MM, MM, XX, XX,
                       MM, MM, XX, XX,
                       MM, MM, XX, XX,
                       MM, XX],
        offset      = 8,
        stock_bytes = bytes([0x46, 0xF4]),   # MOVBZ r4, [R4+d16]
        patch_bytes = bytes([0x42, 0xF4]),   # MOVBZ r4, [R4+d16] → zeroed path
        confidence  = "CONFIRMED",
        applies_to  = {"1.8t"},
        warning     = "⚠ DYNO/BENCH USE ONLY. Engine damage will result from "
                      "detonation without protection. Never use on the road.",
        notes       = ("Confirmed on 06A906032DL (AWW 150hp).  "
                       "15 needle hits across full ROM — all in ERKSP function.  "
                       "applies_to={'1.8t'} — 2.7T uses a separate needle (R6 not R4)."),
    ),
    # ── Knock Retard Code Disable (2.7T ME7.1 — STORE→LOAD redirect) ──────────────
    # Needle uniquely identifies the single ERKSP retard-store instruction in ME7.1.
    # F2 F4 [cal] F6 F4 [ram] F2 F4 [ram] 68 44
    # offset=4: F6 F4 (STORE) → F2 F4 (LOAD). RAM variable never written, retard disabled.
    # Coverage: all 30 ME7.1 variants (8D/4B/4Z7 early). ME7.1.1 has different code.

    PatchDef(
        name          = "Knock Retard Code Disable (2.7T ME7.1)",
        description   = ("Prevents knock retard accumulation by changing a STORE "
                         "instruction to a LOAD in the ERKSP function: "
                         "F6 F4 [addr] (MOV [ram], R4) → F2 F4 [addr] (MOV R4, [ram]). "
                         "The knock retard RAM variable is never written so timing is "
                         "never retarded for knock events. "
                         "Covers all 30 tested ME7.1 8D/4B/4Z7-early variants. "
                         "ME7.1.1 (4Z7-late, 4D1 RS4/S8) uses different code."),
        category      = PatchCategory.IGNITION,
        # The three MOV R4/mem instructions alone are generic C167 code; once
        # the STORE is turned into a LOAD the site is three loads in a row,
        # which occurs elsewhere and used to make detect() report PATCHED on
        # foreign code and revert() write a store into it (review B8).  The
        # needle therefore carries the 12 bytes before and the 14 after,
        # which are byte-identical in all 76 corpus files that hold the site
        # (only the RAM operands differ).
        needle        = bytes([0xE7,0xF8,0xEF,0x00, 0x65,0xF8, 0x00,0x00, 0xD7,0x40,0x06,0x02,
                                0xF2,0xF4, 0x00,0x00, 0xF6,0xF4, 0x00,0x00,
                                0xF2,0xF4, 0x00,0x00, 0x68,0x44,
                                0x2D,0x0B, 0xF2,0xF4, 0x00,0x00, 0x3D,0x05,
                                0xE6,0xF5,0x10,0x00, 0x74,0xF5]),
        mask          = bytes([0xFF,0xFF,0xFF,0xFF, 0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,0xFF,0xFF,
                                0xFF,0xFF, 0x00,0x00, 0xFF,0xFF, 0x00,0x00,
                                0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                                0xFF,0xFF, 0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                                0xFF,0xFF,0xFF,0xFF, 0xFF,0xFF]),
        offset        = 16,
        stock_bytes   = bytes([0xF6,0xF4]),
        patch_bytes   = bytes([0xF2,0xF4]),
        warning       = "⚠ DYNO/BENCH USE ONLY. Disables knock protection entirely.",
        confidence    = "CONFIRMED",
        notes         = ("1 unique hit per file in 76/76 ME7.1 2.7T corpus files that "
                         "carry the site (2026-11-30 survey with the context needle). "
                         "Coverage: 8D A/B/D/G/H/J/L/M/N, 4B A/F/G/K/L/R/S/T, 4Z7 B-K. "
                         "MISSING in 4D1 all (ME7.1.1), 4Z7-AA+ (ME7.1.1), 8D AA/T/F/K/Q. "
                         "F6 F4 = MOV [RAM], R4 (STORE retard); patch F2 F4 = LOAD (NOP for writes). "
                         "STOCK detection proven; no patched reference in corpus."),
        applies_to    = {"me7.1", "2.7t"},
    ),

    OffsetPatchDef(
        name          = "Knock Retard Disable — KRMXN Zero (2.7T ME7.1/ME7.1.1)",
        description   = ("Disables knock retard accumulation on 2.7T biturbo ME7.1/ME7.1.1 "
                         "ECUs by zeroing the KRMXN (maximum knock retard angle) table. "
                         "Setting KRMXN=0 limits timing pull to 0 degrees per knock event; "
                         "knock events are still detected but timing is not retarded. "
                         "Uses the calibration-based approach (safer than code patching). "
                         "WARNING: Disabling knock retard on a boosted engine risks engine "
                         "damage from undetected detonation. Use only with quality fuel."),
        category      = PatchCategory.PERFORMANCE,
        # Anchor: 8 consecutive 5140 (0x1414 LE) values = first 8 active KRMXN entries.
        # The 16-byte [14 14 × 8] pattern is unique (exactly 1 hit) in all tested files:
        # 18/18 8D0907551 (S4 B5), 12/12 4B0907551 (A6 C5 2.7T), 20/20 4Z7907551 (allroad).
        anchor_bytes  = bytes([0x14, 0x14] * 8),
        anchor_offset = 0,
        stock_bytes   = bytes([0x14, 0x14] * 8),   # 8 × 5140 = 51.40° max retard (stock)
        patch_bytes   = bytes(16),                  # 8 × 0.00° max retard (disabled)
        confidence    = "CONFIRMED",
        notes         = ("8x 0x1414 anchor unique in all 50 tested 2.7T files. "
                         "Address varies by firmware (0x194A1 to 0x1990B across 8D variants) "
                         "but the content anchor is stable. "
                         "KRMXN rows 8-15 (65535=no limit at high RPM) are left untouched. "
                         "4D1907558 RS4/S8 V8 uses different KRMXN values — not covered."),
        applies_to    = {"me7.1x", "2.7t"},
    ),

    # ── Confirmed needle patches — 2.7T/V8 corpus validated ─────────────────

    PatchDef(
        name        = "Vmax Speed Limiter Disable (2.7T ME7.1)",
        description = ("Raises the top speed limiter from 250 km/h (stock) to "
                       "~655 km/h (0xFFFF in 0.01 km/h units) by patching the "
                       "VMAX immediate value loaded into R13 before the speed "
                       "comparison.  The C167 code loads #25000 (0x61A8) into "
                       "R13 for the 250 km/h limit; patching to 0xFFFF removes "
                       "the limiter in practice.  Does not affect the electronic "
                       "speed signal or instrument cluster reading."),
        category    = PatchCategory.PERFORMANCE,
        # C167: MOV R13, #25000  followed by  MOV R14, #imm  +  DA 00 9C 6C
        # Bytes 6-7 (the R14 immediate) vary between SW versions → masked out.
        # Bytes 2-3 (the speed value) are kept in the mask so the needle only
        # hits the real VMAX code site (other uses of MOV R13 exist with small
        # speed values like 0x003C that would be false positives if wildcarded).
        # Limitation: after patching a8 61 → ff ff, the needle no longer matches
        # the patched form — STOCK is detectable but PATCHED shows as MISSING.
        needle      = [0xE6, 0xFD, 0xA8, 0x61, 0xE6, 0xFE, 0x9A, 0x02,
                       0xDA, 0x00, 0x9C, 0x6C],
        mask        = [0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00,
                       0xFF, 0xFF, 0xFF, 0xFF],
        offset      = 2,                    # patch bytes 2-3 (the VMAX immediate)
        stock_bytes = bytes([0xA8, 0x61]),  # 0x61A8 LE = 25000 = 250.00 km/h
        patch_bytes = bytes([0xFF, 0xFF]),  # 0xFFFF LE = 65535 = 655.35 km/h
        confidence  = "CONFIRMED",
        notes       = ("47/57 corpus files (all ME7.1): all 18 × 8D0907551, "
                       "all 12 × 4B0907551, 17/20 × 4Z7907551 early. "
                       "Together with ME7.1.1 patch: 57/57 complete coverage. "
                       "Engine-swap use case: 2.7T into MK3/MK4/older A4 where "
                       "ABS/VSS ratio differs — ECU misreads speed and triggers "
                       "silent fuel cut at normal road speeds. No DTC."),
        applies_to  = {"me7.1", "2.7t"},
    ),

    PatchDef(
        name        = "Vmax Speed Limiter Disable (ME7.1.1 — all variants)",
        description = ("Raises the top speed limiter from 250 km/h to ~655 km/h "
                       "for ME7.1.1 variants: Allroad (4Z7907551 N/Q/R/S/T/AA), "
                       "V8 RS4/S8 (4D1907558), and VR6 Golf4/R32 (022906032CS/CP/EG).  "
                       "Same mechanism as the ME7.1 patch but the code uses a "
                       "different suffix instruction sequence (DA 00 9A 10) "
                       "instead of the ME7.1 form (E6 FE xx xx DA 00 9C 6C)."),
        category    = PatchCategory.PERFORMANCE,
        needle      = [0xE0, 0x1C, 0xE6, 0xFD, 0xA8, 0x61, 0xDA, 0x00, 0x9A, 0x10],
        mask        = [0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF],
        offset      = 4,
        stock_bytes = bytes([0xA8, 0x61]),  # 25000 = 250.00 km/h
        patch_bytes = bytes([0xFF, 0xFF]),
        confidence  = "CONFIRMED",
        notes       = ("Confirmed on ME7.1.1: 4D1 V8 RS4/S8, 4Z7 Allroad, "
                       "022906032CS Jetta VR6, 022906032EG R32 (all detect STOCK). "
                       "applies_to now empty — the ME7.1.1 needle never hits ME7.1 or ME7.5. "
                       "Safe to apply universally within ME7.1.1 code family."),
        applies_to  = {"me7.1.1"},   # ME7.1.1 codebase only — needle doesn't hit ME7.1/ME7.5
    ),

    # ── Confirmed offset-based patches (DL / 06A906032DL verified) ──────────

    OffsetPatchDef(
        name          = "Rear O2 Monitor Threshold",
        description   = ("O2 monitor pass/fail threshold table immediately "
                         "before the EROTAN component string. Patching these "
                         "two bytes effectively disables the rear O2 readiness "
                         "check — the monitor always passes regardless of sensor "
                         "state. Part of the 'O2 Delete Rev2' tune."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = b"06A906032DL",
        anchor_offset = -16,          # 0x0111E7 - 16 = 0x0111D7 on DL
        stock_bytes   = bytes([0x8D, 0x80]),
        patch_bytes   = bytes([0x80, 0x73]),
        confidence    = "CONFIRMED",
        notes         = ("Confirmed on 06A906032DL 1.8L R4/5VT (AWW 150hp). "
                         "Anchor = EROTAN string. Threshold at anchor-16. "
                         "Other part-numbers must be validated individually."),
        applies_to    = {"me7.5", "1.8t"},
    ),


    # ── Rear O2 Monitor Threshold — fw4013 LP variant ────────────────────────────
    # 06A906032LP has 0x8D/0x73 O2 threshold bytes at 20 bytes before the LP PN string.

    OffsetPatchDef(
        name          = "Rear O2 Monitor Threshold (ME7.5 06A LP fw4013)",
        description   = ("Raises the rear O2 sensor activity threshold on "
                         "06A906032LP fw4013 ECUs. Anchored on the LP part number string."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = b"06A906032LP",
        anchor_offset = -20,
        stock_bytes   = bytes([0x8D,0x80]),
        patch_bytes   = bytes([0x80,0x73]),
        confidence    = "CONFIRMED",
        notes         = ("LP PN at 0x01122F. 0x8D80 at PN-20 confirmed in LP_0005. "
                         "Mechanism confirmed from DL patch. No patched LP in corpus."),
        applies_to    = {"me7.5", "1.8t"},
    ),
    MultiOffsetPatchDef(
        name          = "Rear O2 OBD Readiness Flags",
        description   = ("Clears 7 OBD readiness flag bytes that track whether "
                         "the rear O2 monitor has run and passed. Setting these "
                         "to 0x00 disables the monitor reporting entirely — MIL "
                         "will not illuminate for a missing/failed rear O2. "
                         "Part of the 'O2 Delete Rev2' tune alongside the "
                         "threshold patch above."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = b"40/1/ME7.5",
        # Offsets relative to anchor at 0x010005 on DL ROM:
        # flag_addr - 0x010005 for each of the 7 readiness bytes
        sites         = [
            (0x074C, 0x03, 0x00),  # 0x010751
            (0x074E, 0x03, 0x00),  # 0x010753
            (0x0767, 0x03, 0x00),  # 0x01076C
            (0x076D, 0x03, 0x00),  # 0x010772
            (0x0781, 0x03, 0x00),  # 0x010786
            (0x0784, 0x03, 0x00),  # 0x010789
            (0x078C, 0x03, 0x00),  # 0x010791
        ],
        confidence    = "CONFIRMED",
        notes         = ("Confirmed on 06A906032DL build "
                         "40/1/ME7.5/3/4019.20//24b/Dst03o/280800 only. "
                         "Anchor = '40/1/ME7.5' in version string at 0x010005. "
                         "All 7 flag bytes: stock=0x03, patched=0x00. "
                         "Corpus survey (review B7, 2026-11-30): the seven sites "
                         "hold 03 on no other build — another DL build (Dst02o/090600) "
                         "has 7F at all seven, 8N0906018/8L0906018Q/06A906032BJ/DR/FC "
                         "have 03 at six of seven, and 4B0/8E0 builds hold unrelated "
                         "data — so the entry is gated to the one confirmed build."),
        applies_to    = {"me7.5", "1.8t"},
        builds        = {"40/1/ME7.5/3/4019.20//24b/Dst03o/280800"},
    ),

    # ── Confirmed ESKONF patches — 2.7T/V8 corpus validated ─────────────────
    #
    # ESKONF (Endstufen Konfig) tells the ECU which physical outputs are wired.
    # Clearing LSHHK/HSH2/HSH bits disables post-cat O2 heater circuit diagnosis
    # so removing rear sensors does not trigger P0141/P0161.
    #
    # Three format variants across the 57-ROM corpus (all anchors exclude patch targets):
    #   newer:    block "0f 01 05 0d fe 08 19"  — anchor b'\x0f\x01\x05' (57/57 1MB ROMs)
    #   older-06: block "06 02 a8 0d fe 28 28"  — anchor b'\xee\x24\x06\x02\xa8' (20 ROMs)
    #   older-05: block "05 02 a8 0d fe 28 28"  — anchor b'\xee\x24\x05\x02\xa8' (16 ROMs)
    # Files often carry both a newer and an older block simultaneously.
    # Applying both newer + matching older patch is safe (idempotent on overlapping bytes).

    MultiOffsetPatchDef(
        name          = "ESKONF Rear O2 Heater Disable (newer — 0F 01 05)",
        description   = ("Clears LSHHK (rear O2 heater), HSH2 and HSH bit-pairs in the "
                         "newer-format ESKONF block '0f 01 05 0d fe 08 19'.  Required "
                         "when removing rear O2 sensors to prevent heater circuit DTCs.  "
                         "Covers all 57 standard 1MB ROMs in the s4wiki corpus."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = bytes([0x0F, 0x01, 0x05]),   # bytes 0-2 of block — never patch targets
        sites         = [
            (+3, 0x0D, 0xCD),   # b3 LSHHK: 0x0D → 0xCD  (bits 7:6 → 11 = NOT INSTALLED)
            (+5, 0x08, 0xC8),   # b5 HSH2:  0x08 → 0xC8
            (+6, 0x19, 0xD9),   # b6 HSH:   0x19 → 0xD9
        ],
        confidence    = "CONFIRMED",
        notes         = ("All 57 standard 1MB ROMs: STOCK correctly detected. "
                         "Stock block: 0f 01 05 0d fe 08 19.  "
                         "Anchor b'\x0f\x01\x05' appears exactly once per file and "
                         "never contains any patch-target byte."),
        applies_to    = {"me7.1x", "2.7t", "dual_bank"},
    ),

    MultiOffsetPatchDef(
        name          = "ESKONF Rear O2 Heater Disable (older-06 — 06 02 A8)",
        description   = ("Same logical function as the newer-format patch, for ECUs "
                         "with the older '06 02 a8 0d fe 28 28' ESKONF block.  "
                         "Applies to 8D0907551M/G/N/Q/T and 4B0907551AA/R."),
        category      = PatchCategory.EMISSIONS,
        # 2 bytes before block (ee 24) + block bytes 0-2 (06 02 a8) — none are patch targets
        anchor_bytes  = bytes([0xEE, 0x24, 0x06, 0x02, 0xA8]),
        sites         = [
            (+5, 0x0D, 0xCD),   # b3 LSHHK
            (+7, 0x28, 0xE8),   # b5 HSH2
            (+8, 0x28, 0xE8),   # b6 HSH
        ],
        confidence    = "CONFIRMED",
        notes         = ("20 ROMs with '06 02 a8 0d' block; 10 others show UNKNOWN "
                         "from a false-positive '06 02 a8 FE' sequence at the same "
                         "anchor position — those files are fully covered by the newer patch."),
        applies_to    = {"me7.1", "2.7t", "dual_bank"},
    ),

    MultiOffsetPatchDef(
        name          = "ESKONF Rear O2 Heater Disable (older-05 — 05 02 A8)",
        description   = ("Older ESKONF format with '05 02 a8 0d fe 28 28' block prefix.  "
                         "Applies to 8D0907551H/J/K/L, early 4Z7907551K/M, 4B0907551S/T."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = bytes([0xEE, 0x24, 0x05, 0x02, 0xA8]),
        sites         = [
            (+5, 0x0D, 0xCD),
            (+7, 0x28, 0xE8),
            (+8, 0x28, 0xE8),
        ],
        confidence    = "CONFIRMED",
        notes         = ("16 ROMs with '05 02 a8 0d' block verified STOCK."),
        applies_to    = {"me7.1", "2.7t", "dual_bank"},
    ),

    # ── MSLUB — Secondary Air Injection minimum airflow zeroing ───────────────
    # Zeroing MSLUB (Minimum SAP airflow vs battery voltage) tells the ECU that
    # zero airflow from the SAP is acceptable at any battery voltage.  This
    # prevents P0410 / P1411 (SAI incorrect flow) from being set when the pump
    # is absent, not working, or relay removed.  Does not affect the SAP relay
    # output state or the J299 circuit diagnosis (handled separately via ESKONF).
    #
    # MSLUB is a 7-entry word table (11 voltage steps share axis with TVUB).
    # The stock values (in some unknown unit proportional to g/s) are:
    #   0x000B, 0x0026, 0x003D, 0x004C, 0x0054, 0x0057, 0x0057
    # Setting all to 0x0000 makes the ECU always see "flow is adequate".
    #
    # Anchor: the 16 bytes immediately before the MSLUB table, identical and
    # unique in all 70 corpus files that carry the table (review A8 — the
    # earlier anchor was the stock table itself, so a zeroed table could not
    # be re-detected or reverted).  Thirteen early-1999 builds hold all-zero
    # bytes at this site in stock form; their version strings are denied so
    # they are never reported PATCHED or written back to.

    OffsetPatchDef(
        name          = "SAP MSLUB Airflow Table Zero (2.7T)",
        description   = ("Zeros the MSLUB (minimum secondary air injection airflow "
                         "vs battery voltage) table. When zeroed, the ECU accepts "
                         "zero measured SAP flow as normal at any voltage — "
                         "preventing P0410/P1411 codes when the SAP pump relay or "
                         "hoses are removed. Works alongside ESKONF SLV/SLP bits "
                         "which disable the relay and heater circuit diagnosis. "
                         "Does not affect NWS/EGR or any other system."),
        category      = PatchCategory.EMISSIONS,
        anchor_bytes  = bytes([0x0A, 0x07, 0x33, 0x23, 0x66, 0x46, 0x9A, 0x69,
                               0xCD, 0x8C, 0x00, 0xB0, 0x85, 0xB3, 0x00, 0x00]),
        anchor_offset = 16,
        stock_bytes   = bytes([0x00, 0x0B, 0x00, 0x26, 0x00, 0x3D,
                               0x00, 0x4C, 0x00, 0x54, 0x00, 0x57,
                               0x00, 0x57]),
        patch_bytes   = bytes(14),   # all zeros
        confidence    = "CONFIRMED",
        notes         = ("Stock table confirmed in 57 corpus files (8D/4B/4Z7 ME7.1, "
                         "4Z7 ME7.1.1). 13 early-1999 builds (8D0907551A/D, 4B0907551F/G/K; "
                         "version strings 42/1/ME7.1/5/60xx.01//X22k*) hold zeros at the "
                         "site in stock form and are excluded by build. "
                         "Stock values: 0x0B, 0x26, 0x3D, 0x4C, 0x54, 0x57, 0x57 "
                         "(units unknown, likely 0.01 kg/h)."),
        applies_to    = {"me7.1", "2.7t"},
        exclude_builds = {
            "42/1/ME7.1/5/6001.01//X22k2/Dst96t/150499",
            "42/1/ME7.1/5/6001.01//X22k6/Dstt2t/260599",
            "42/1/ME7.1/5/6005.01//X22k6/Dstc2g/310599",
            "42/1/ME7.1/5/6005.01//X22k8/Dste3g/220699",
            "42/1/ME7.1/5/6005.01//X22ka/Dstc3g/300899",
            "42/1/ME7.1/5/6005.01//X22ka/Dste5g/300899",
            "42/1/ME7.1/5/6010.01//X22k6/Dsta1g/270599",
            "42/1/ME7.1/5/6010.01//X22kb/Dstb1o/231199",
        },
    ),


    # ╔══════════════════════════════════════════════════════════════════════╗
    # ║  ME7.5 1.8T — confirmed from real tune analysis (06A906032 family)  ║
    # ╚══════════════════════════════════════════════════════════════════════╝

    # ── MAF Delete / Alpha-N load redirect ────────────────────────────────
    # Unitronic and others redirect MAF-based load to throttle-position (Alpha-N)
    # by changing two paired JMPA (FA xx) function pointer targets at 0x00DDC4.
    # The DESTINATION is always FA 22 / FA 23 across all 06A variants.
    # The SOURCE differs by firmware variant — 0x18/0x19 for 4019, 0x48/0x49 for 4013.
    # Needle: "f7 f8 [src1] fa  f7 8e [src2] fa" — unique in code region (1 hit).
    # Confirmed: uni630HN (DL/HN 4019 base), uni870 (RN 4013 base).

    PatchDef(
        name          = "MAF Delete / Alpha-N load redirect (ME7.5 06A)",
        description   = ("Redirects MAF-based engine load calculation to throttle-"
                         "position (Alpha-N) path by changing two paired JMPA "
                         "function pointer targets at 0x00DDC4. Used with large "
                         "injectors (630cc+), alternative MAF sensors, or MAF-delete "
                         "builds. The JMPA source operand varies by firmware variant "
                         "(0x18/0x19 for 4019, 0x48/0x49 for 4013) but the patched "
                         "destination is always FA 22 / FA 23."),
        category      = PatchCategory.FUELLING,
        needle        = bytes([0xF7,0xF8,0x00,0xFA, 0xF7,0x8E,0x00,0xFA]),
        mask          = bytes([0xFF,0xFF,0x00,0xFF, 0xFF,0xFF,0x00,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0x18,0xFA, 0xF7,0x8E,0x19,0xFA]),  # 4019 DL/HN
        patch_bytes   = bytes([0x22,0xFA, 0xF7,0x8E,0x23,0xFA]),  # universal destination
        confidence    = "CONFIRMED",
        notes         = ("Universal masked needle matches all 06A firmware variants. "
                         "Detected STOCK in DL/HN (4019: FA_18/FA_19) and RN/LP (4013: FA_48/FA_49). "
                         "Detected PATCHED in uni630HN and uni870 (both → FA_22/FA_23). "
                         "1 clean hit in code region at 0x00DDC4 in all tested ECUs. "
                         "stock_bytes is the 4019 form — UNKNOWN state will show for 4013 "
                         "stock (expected; both are 'stock' in practice)."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── MAF Delete / Alpha-N (ME7.5 fw4013 — RN/LP/SL variants) ─────────────────
    # fw4013 (06A906032RN, LP) and fw4012 (4B0906018CM) use different MAF function
    # pointer pairs than fw4019. Address 0x00DDC4 is stable; stock bytes vary:
    #   RN fw4013: FA48/FA49    LP fw4013: FA34/FA35    SL X505R: FA4A/FA4B
    #   18CM fw4012: FA34/FA35  (LP and 18CM share same stock bytes)
    # Unitronic Stage 2+ redirect to FA22/FA23. Some tuners use FA1E/FA1F.
    # Confirmed STOCK in: RN/LP/LP/SL/18CM stock files.
    # Confirmed PATCHED in: uni870 (RN base fw4019.02 tune → FA22/FA23).

    PatchDef(
        name          = "MAF Delete / Alpha-N load redirect (ME7.5 RN/LP fw4013)",
        description   = ("Redirects MAF-based engine load calculation to throttle-"
                         "position (Alpha-N) path by changing paired JMPA function "
                         "pointer targets at 0x00DDC4. fw4013 stock values: "
                         "RN=FA48/FA49 (primary stock_bytes), LP=FA34/FA35, SL=FA4A/FA4B. "
                         "4B0906018 fw4012 shares FA34/FA35 with LP. "
                         "All redirect to FA22/FA23 (Unitronic/most tuners) or "
                         "FA1E/FA1F (some fw4013-base tunes like 20th Anniversary)."),
        category      = PatchCategory.FUELLING,
        needle        = bytes([0xF7,0xF8,0x00,0xFA, 0xF7,0x8E,0x00,0xFA]),
        mask          = bytes([0xFF,0xFF,0x00,0xFF, 0xFF,0xFF,0x00,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0x48,0xFA, 0xF7,0x8E,0x49,0xFA]),  # fw4013 RN primary
        patch_bytes   = bytes([0x22,0xFA, 0xF7,0x8E,0x23,0xFA]),  # universal FA22/23
        confidence    = "CONFIRMED",
        notes         = ("Stock confirmed: RN=FA48/49, LP/18CM=FA34/35, SL=FA4A/4B. "
                         "Patched confirmed: uni870 → FA22/23. 20th/rn_base → FA1E/1F. "
                         "RN_uni2 (Unitronic Stage 1 RN) does NOT do MAF delete. "
                         "LP and 18CM show UNKNOWN with this def (FA34 ≠ stock_bytes FA48) "
                         "— apply still works; result becomes PATCHED after. "
                         "Needle 0x00DDC4 stable across all ME7.5 1.8T firmware."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── MAF Delete (ME7.5 fw4013 LP/18CM — FA34/FA35 stock) ─────────────────────
    # 06A906032LP (fw4013) and 4B0906018CM (fw4012) share FA34/FA35 as stock MAF
    # function pointers despite being different ECU families.

    PatchDef(
        name          = "MAF Delete / Alpha-N load redirect (ME7.5 LP/18CM fw4013/4012)",
        description   = ("MAF-to-Alpha-N redirect for 06A906032LP and 4B0906018CM ECUs "
                         "which use FA34/FA35 as stock MAF function pointer pair. "
                         "Same needle (0x00DDC4) and patch target (FA22/FA23) as other "
                         "ME7.5 1.8T variants."),
        category      = PatchCategory.FUELLING,
        needle        = bytes([0xF7,0xF8,0x00,0xFA, 0xF7,0x8E,0x00,0xFA]),
        mask          = bytes([0xFF,0xFF,0x00,0xFF, 0xFF,0xFF,0x00,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0x34,0xFA, 0xF7,0x8E,0x35,0xFA]),  # LP + 18CM stock
        patch_bytes   = bytes([0x22,0xFA, 0xF7,0x8E,0x23,0xFA]),
        confidence    = "CONFIRMED",
        notes         = ("Stock FA34/FA35 confirmed in 06A906032LP and 4B0906018CM. "
                         "LP is fw4013; 18CM is fw4012 — both share the same MAF ptr. "
                         "No patched reference in corpus (neither LP nor 18CM files "
                         "have had MAF delete applied in our test set)."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── MAF Delete (ME7.5 SL X505R — FA4A/FA4B stock) ────────────────────────────
    # 06A906032SL (automatic/DSG, firmware X505R) uses FA4A/FA4B as stock MAF ptrs.

    PatchDef(
        name          = "MAF Delete / Alpha-N load redirect (ME7.5 SL DSG X505R)",
        description   = ("MAF-to-Alpha-N redirect for 06A906032SL DSG ECU which uses "
                         "FA4A/FA4B as stock MAF function pointer pair."),
        category      = PatchCategory.FUELLING,
        needle        = bytes([0xF7,0xF8,0x00,0xFA, 0xF7,0x8E,0x00,0xFA]),
        mask          = bytes([0xFF,0xFF,0x00,0xFF, 0xFF,0xFF,0x00,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0x4A,0xFA, 0xF7,0x8E,0x4B,0xFA]),  # SL DSG stock
        patch_bytes   = bytes([0x22,0xFA, 0xF7,0x8E,0x23,0xFA]),
        confidence    = "CONFIRMED",
        notes         = ("Stock FA4A/FA4B confirmed in 06A906032SL X505R DSG file. "
                         "No patched reference in corpus. "
                         "SL already had 5th-gear mode byte (0x881D) patched to 0x00 "
                         "by Revo (presumably Stage 1 tune)."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── MAF Delete (ME7.5 fw4013 — FA1E/FA1F alt target: 20th / rn_base tunes) ───
    # Some fw4013-based tunes (20th Anniversary 180hp, certain Stage 1 RN tunes)
    # redirect MAF functions to FA1E/FA1F instead of the Unitronic FA22/FA23.
    # Confirmed PATCHED in: 20th_180hp_032pl.bin, rn.bin (rn_base Stage 1).

    PatchDef(
        name          = "MAF Delete / Alpha-N load redirect (ME7.5 fw4013 alt FA1E/1F)",
        description   = ("MAF-to-Alpha-N redirect using alternate function pointer "
                         "FA1E/FA1F as destination, used by 20th Anniversary 180hp "
                         "and some Stage 1 RN fw4013 tunes. Stock pointer for RN: "
                         "FA48/FA49 → FA1E/FA1F (instead of the more common FA22/FA23). "
                         "Prefer FA22/FA23 for new tunes."),
        category      = PatchCategory.FUELLING,
        needle        = bytes([0xF7,0xF8,0x00,0xFA, 0xF7,0x8E,0x00,0xFA]),
        mask          = bytes([0xFF,0xFF,0x00,0xFF, 0xFF,0xFF,0x00,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0x48,0xFA, 0xF7,0x8E,0x49,0xFA]),  # RN fw4013 stock
        patch_bytes   = bytes([0x1E,0xFA, 0xF7,0x8E,0x1F,0xFA]),  # 20th/rn_base target
        confidence    = "CONFIRMED",
        notes         = ("Confirmed PATCHED in: 20th_180hp_032pl (RN base, 180hp) and rn.bin. "
                         "LP/18CM with FA34/FA35 stock show UNKNOWN with this def. "
                         "Same needle as other MAF patches — stock_bytes selects RN variant. "
                         "FA1E/FA1F is an older alternate Alpha-N entry point."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── Vmax Speed Limiter Disable (ME7.5 fw4013/4012 — code-immediate) ──────────
    # fw4013 (06A906032 RN/LP/SL) and fw4012 (4B0906018) store the 250 km/h limit
    # as an IMMEDIATE CONSTANT in code rather than a cal-area value.
    # Instruction: E6 FD A8 61 = MOV R13, #0x61A8 (250km/h at 0.01 km/h resolution)
    # Appears TWICE per file (two speed limiter call sites — upper and lower threshold).
    # Both must be patched to 0xFFFF (655.35 km/h = unlimited) to disable.
    # fw4019 (DL/HN) also contains this sequence in its code area but the cal-area
    # patch (OffsetPatchDef, "ME7.5 4019 — DL/HN") is preferred for fw4019.
    # Confirmed STOCK in: RN/LP/SL/18CM and all fw4019 files (value still A8 61).
    # No confirmed patched reference in corpus (code-immediate approach less common
    # than the cal-area approach), but mechanism is established.

    PatchDef(
        name          = "Vmax Speed Limiter Disable (universal ME7 — code-immediate)",
        description   = ("Disables the electronic speed limiter on all ME7.x ECUs by "
                         "changing the hard-coded 250 km/h limit constant from "
                         "0x61A8 (25000 × 0.01 km/h) to 0xFFFF (655.35 km/h). "
                         "Needle E6FD A861 E6FE 9A02 DA00 is stable across ME7.5, ME7.1, "
                         "and ME7.1 VR6 (022906032 Golf4/Jetta).  "
                         "The value is stored as an immediate in two paired "
                         "MOV R13, #0x61A8 instructions at two call sites."),
        category      = PatchCategory.PERFORMANCE,
        needle        = bytes([0xE6,0xFD, 0xA8,0x61, 0xE6,0xFE, 0x9A,0x02, 0xDA,0x00]),
        mask          = bytes([0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF]),
        offset        = 2,
        stock_bytes   = bytes([0xA8,0x61]),   # 25000 = 250 km/h (LE)
        patch_bytes   = bytes([0xFF,0xFF]),   # 65535 = 655.35 km/h = unlimited
        confidence    = "CONFIRMED",
        notes         = ("Confirmed STOCK on: all ME7.5 1.8T variants (DL/RN/LP/SL/18CM), "
                         "ME7.1 2.7T S4/A6/Allroad, ME7.1 VR6 Golf4 (022906032E). "
                         "2 hits per file — needle hits both call sites. "
                         "applies_to=set() because the needle is C167-code-specific "
                         "and fires reliably on all 1MB ME7 files tested (no false positives). "
                         "Note: ME7.1.1 uses different suffix — see ME7.1.1 Vmax patch."),
        applies_to    = set(),   # universal — confirmed across ME7.5, ME7.1, ME7.1 VR6
        all_hits      = True,    # both MOV R13,#0x61A8 call sites (review D1)
    ),

    # ── SAP Diagnosis Disable CDSLS (4B0906018 A6/Passat 1.8T) ──────────────────
    # CDSLS at fixed address 0x0181B0 in 4B0906018 AWM (A6 C5 / Passat B5.5).
    # Stock = 0x01 in 18CM. The corresponding 06A patch uses OffsetPatchDef with
    # an anchor — but 4B0906018 codeword layout differs so this uses FixedAddressPatchDef.
    # NOTE: without profile context this also fires on tuned 06A files (same address,
    # same mechanism). With profile filtering (applies_to 4b0906018) it is correctly
    # NOT_APPLICABLE for 06A ECUs.

    FixedAddressPatchDef(
        name        = "SAP Diagnosis Disable CDSLS (4B0906018 A6/Passat 1.8T)",
        description = ("Disables secondary air injection pump fault monitoring "
                       "by setting CDSLS=0 at fixed address 0x0181B0 in 4B0906018 "
                       "AWM ECU. Prevents P0410/P1411 when SAP pump or relay is "
                       "removed. Same physical address as the ME7.5 1.8T SAP patch "
                       "but uses FixedAddressPatchDef due to differing codeword "
                       "block pre-padding in 4B0906018 vs 06A906032."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181B0,
        codeword      = "CDSLS",
        layouts       = ('4b0',),
        stock_bytes = bytes([0x01]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("18CM stock=0x01. Confirmed patched (0x00) in tuned 06A files "
                       "via the same mechanism. Address 0x0181B0 (CDSLS) is fixed "
                       "in all ME7.5 ECU families. Apply with profile to avoid "
                       "false-positive detection on 06A906032 tuned files."),
        applies_to  = {"me7.5", "1.8t", "4b0906018"},
    ),

    # ── Vmax Speed Limiter Disable (ME7.5 fw4013/fw4012 — code-immediate) ──────
    # In firmware 4013 (06A906032RN/LP) and fw4012 (4B0906018CM), the speed limiter
    # is encoded as an IMMEDIATE CONSTANT in code, not a cal table value:
    #   E6 FD A8 61 = MOV R13, #0x61A8  (250 km/h)
    #   E6 FE 9A 02 = MOV R14, #0x029A  (second param)
    #   DA 00 9C 6C = CALLS speed_limiter_fn
    # This instruction sequence appears TWICE per ROM (two call sites in the limiter
    # routine). Both must be patched to disable the limiter: A8 61 → FF FF.
    # Confirmed: 20th_180hp and rn_base tune both patch both occurrences.
    # Uses all_hits=True so apply() patches both sites automatically.
    # Note: fw4013 DL file contains the A861 as a code reference at 0x9BC7A (not cal).
    # Needle with CALLS signature uniquely isolates limiter call sites (2 hits per ROM).


    # ── SAP Diagnosis Disable (ME7.5 1.8T — universal) ─────────────────────────
    # CDSLS at fixed codeword block address 0x0181B0.
    # CDSLS=0x01 in ALL ME7.5 1.8T ECU variants (fw4019 DL/HN, fw4013 RN/LP/SL,
    # fw4012 4B0906018CM). The OffsetPatchDef anchor ("01 00 01 01 01 01 01")
    # relied on DL's unique 0x00 at CDKVS2 — so missed RN/LP/SL/18CM.
    # FixedAddressPatchDef covers all ME7.5 1.8T families.
    # Confirmed PATCHED (0x00) in: uni630HN, uni870, 20th_180hp.
    # Confirmed STOCK (0x01) in: DL, RN, LP, SL, 18CM stock files.
    # NOTE: SL_revo (Revo Stage 1) did NOT patch SAP — SAP left enabled.

    FixedAddressPatchDef(
        name        = "SAP Diagnosis Disable (ME7.5 1.8T)",
        description = ("Disables secondary air injection pump (SAP/J299) fault "
                       "monitoring by setting CDSLS=0 at fixed codeword address "
                       "0x0181B0. Prevents P0410/P1411 when SAP pump or relay is "
                       "removed. Covers ALL ME7.5 1.8T ECU variants: fw4019 (DL/HN), "
                       "fw4013 (RN/LP/SL), fw4012 (4B0906018CM)."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181B0,
        codeword      = "CDSLS",
        layouts       = ('06a',),      # 4b0 builds use the 4B0906018-specific entry
        stock_bytes = bytes([0x01]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("Confirmed STOCK: DL/RN/LP/SL/18CM stock files. "
                       "Confirmed PATCHED: uni630HN, uni870, 20th_180hp. "
                       "SL_revo (Revo Stage 1) left SAP enabled (STOCK). "
                       "4B0906018 ECUs also have CDSLS here — "
                       "the dedicated 4B0906018 SAP patch filters by profile. "
                       "Without profile, FixedAddress fires on all ECUs with 0x01 here."),
        applies_to  = {"me7.5", "1.8t"},
    ),


    # ── EVAP Purge Diagnosis Disable (ME7.5 1.8T — universal) ───────────────────
    # CDTES at fixed codeword block address 0x0181B2.
    # Same OffsetPatchDef anchor issue as SAP: anchor was DL-specific.
    # FixedAddressPatchDef at 0x0181B2 covers ALL ME7.5 1.8T variants.
    # Confirmed PATCHED (0x00) in: uni630HN (stock=0x01→0x00).
    # Confirmed STOCK (0x01) in: DL, RN, LP, SL, 18CM stock files.

    FixedAddressPatchDef(
        name        = "EVAP Purge Diagnosis Disable (ME7.5 1.8T)",
        description = ("Disables EVAP purge system fault monitoring by setting "
                       "CDTES=0 at fixed codeword address 0x0181B2. Prevents "
                       "P0440-P0446 when charcoal canister or purge valve is removed. "
                       "Covers ALL ME7.5 1.8T ECU variants: fw4019 (DL/HN), "
                       "fw4013 (RN/LP/SL), fw4012 (4B0906018CM)."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181B2,
        codeword      = "CDTES",
        layouts       = ('06a',),      # 4b0 builds use the 4B0906018-specific entry
        stock_bytes = bytes([0x01]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("Confirmed STOCK: DL/RN/LP/SL/18CM. "
                       "Confirmed PATCHED: uni630HN. "
                       "18CM_evap (dpf_evap tune) also patches this. "
                       "The 4B0906018 EVAP patch uses the same address."),
        applies_to  = {"me7.5", "1.8t"},
    ),



    # -- P1681 Immobiliser Databus CEL Disable (ME7.1.1) -------------------

    PatchDef(
        name          = "P1681 Immobiliser Databus CEL Disable (ME7.1.1)",
        description   = ("Suppresses fault P1681 (immobiliser databus comms fault) "
                         "on ME7.1.1 ECUs. Common on bench-flashed ECUs or after "
                         "immo module removal. Changes a conditional JMPR UGE "
                         "(opcode 0x2D = skip-if-unsigned->=) into an unconditional "
                         "JMPR (0x0D = always skip), permanently bypassing the "
                         "P1681 diagnosis routine.\n"
                         "Covers: 4Z7907551 ME7.1.1 (AA/N/Q/R/S), "
                         "4D1907558 RS4 B5 / S8 D2, 4B0907551 late A6 C5."),
        category      = PatchCategory.DIAGNOSTICS,
        needle        = bytes([0xF0,0xBE, 0x66,0xF4, 0x80,0x00, 0x00,0x0D, 0xE6,0xF4]),
        mask          = bytes([0x00,0xFF, 0xFF,0xFF, 0xFF,0xFF, 0x00,0xFF, 0xFF,0xFF]),
        offset        = 6,
        stock_bytes   = bytes([0x2D]),
        patch_bytes   = bytes([0x0D]),
        confidence    = "CONFIRMED",
        notes         = ("Confirmed ONLY on 4Z7907551AA and 4Z7907551S (allroad fw6030). "
                         "Full corpus sweep (60+ ROM files) found the needle F0 BE 66 F4 80 "
                         "in ONLY these two allroad part numbers. NOT present in any 8D0907551, "
                         "4B0907551, 4D1907558, 06A906032, 022906032, or any other ME7 family. "
                         "The P1681 code path is unique to the fw6030 allroad IMMO3 build. "
                         "Stock 0x2D = JMPR cc=2 (unsigned >=); patch 0x0D = JMPR cc=0 (always)."),
        applies_to    = {"4z7907551"},
    ),

    # -- Rear O2 Sensor Diagnosis Disable (2.7T ME7.1/ME7.1.1) ------------

    OffsetPatchDef(
        name          = "Rear O2 Sensor Diagnosis Disable (2.7T ME7.1/ME7.1.1)",
        description   = ("Disables rear (post-catalyst) O2 sensor fault monitoring "
                         "by setting CDLSH=0 at the stable codeword block address "
                         "0x0181AA. Prevents P0140/P0160 (rear O2 sensor no activity) "
                         "when downstream O2 sensors are removed or replaced with "
                         "simulators. Same stable block address as ME7.5 1.8T.\n"
                         "Covers: ALL 8D0907551 (S4 B5), ALL 4B0907551 (A6 C5 2.7T), "
                         "ALL 4Z7907551 (allroad), ALL 4D1907558 (RS4/S8 V8)."),
        category      = PatchCategory.EMISSIONS,
        # Anchor: 8 bytes at 0x018190 = FF FF FF FF 00 00 01 01
        # Unique (exactly 1 hit) across 8D/4B/4Z7/4D1 — confirmed all families.
        # CDLSH is 26 bytes after anchor start = flat 0x018190+26 = 0x0181AA.
        anchor_bytes  = bytes([0xFF,0xFF,0xFF,0xFF, 0x00,0x00,0x01,0x01]),
        anchor_offset = 26,
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("CDLSH at flat 0x0181AA. Stock=0x01 confirmed in 8D/4B/4Z7/4D1. "
                         "Anchor FF FF FF FF 00 00 01 01 at 0x018190 appears exactly once "
                         "in every tested 1MB ME7 file. Offset 26 from anchor = CDLSH. "
                         "Front O2 codewords at other offsets are untouched."),
        applies_to    = {"2.7t", "cw_me71"},   # anchor+26 is CDLSH only in this layout
    ),


    # =========================================================================
    # Universal 1.8T ME7.5 — gear/mode table byte 0x881D
    # =========================================================================
    # At address 0x00881D in ALL 1.8T ME7.5 files (06A906032 all variants AND
    # 4B0906018 A6/Passat family) lies a gear-indexed operating mode lookup table:
    #   [00 09 0A 0B 0C 0F 0D 0E]  (address 0x008818, 8 bytes)
    # Index 5 (byte at 0x00881D) = mode 0x0F = applied to 5th gear.
    # Setting to 0x00 makes 5th gear use the same mode as neutral/gear-0,
    # removing a 5th-gear-specific torque reduction used for emissions compliance.
    # EVERY known tuned 1.8T ME7.5 file patches this byte.
    # Confirmed patched in: uni870_RN, uni630_HN, 20th_180hp, revo_RN,
    #   170hp_18CM_PassatUNI2, dpf_EVAP (all tuned files tested).
    # Confirmed stock in:   DL_OEM, RN_stock, LP_0005, 18CM_stock.
    # Address 0x00881D is stable across firmware 4012/4013/4019 and both ECU families.

    FixedAddressPatchDef(
        name        = "5th-Gear Torque Mode Disable (ME7.5 1.8T universal)",
        description = ("Removes a 5th-gear-specific torque reduction by setting "
                       "the gear operating-mode table byte at 0x00881D from 0x0F to 0x00. "
                       "The byte at 0x00881D is index 5 of an 8-element gear-mode table "
                       "at 0x008818. Mode 0x0F applies an emissions/economy torque cap "
                       "at steady highway speeds in 5th gear. Setting to 0x00 makes "
                       "5th gear use mode 0 (same as neutral/idle), removing the cap. "
                       "Present in every known tuned 1.8T ME7.5 file. Universal across "
                       "06A906032 (Golf/Jetta/TT) and 4B0906018 (A6/Passat) families."),
        category    = PatchCategory.PERFORMANCE,
        fixed_addr  = 0x00881D,
        stock_bytes = bytes([0x0F]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("Confirmed STOCK in: DL_OEM, RN_stock, LP_0005, 18CM_stock. "
                       "Confirmed PATCHED in: uni870_RN, uni630_HN, 20th_180hp, revo_RN, "
                       "170hp_18CM_PassatUNI2, dpf_EVAP. "
                       "Address 0x00881D is identical in firmware 4012.31/4013.120/4019.3. "
                       "No anchor needed — address is rock-solid across all variants."),
        applies_to  = {"me7.5", "1.8t"},
    ),

    # =========================================================================
    # 4B0906018 A6/Passat 1.8T — codeword patches
    # =========================================================================
    # The 4B0906018 ECU (AWM 170hp A6 C5 / Passat B5.5) uses the same codeword
    # block at 0x018194 as all ME7.5 1.8T ECUs.
    # Key differences from 06A906032:
    #   CDKVS2 at 0x0181A3 = 0x03 in 18CM stock (06A has 0x00) — extra knock config
    #   CWSLS  at 0x0181B5 = 0x04 in 18CM (06A has 0x00) — different O2 heater mode
    # Confirmed from: 18CM.Bin (stock), 170hp_018cm_PassatUNI2.bin (tuned),
    #   dpffiles_com_EVAP_no_chk.bin (EVAP+SAP delete).

    # ── Rear O2 after-cat voltage + knock monitor (CDHSVE / CDKVS) ───────────
    # The 4B0906018 block has the same layout as every other 1 MB ME7 image
    # (docs/me7_stable_codeword_block.md, from the 8D0907551M XDF):
    #   CDHSVE 0x0181A1: stock=0x01 — rear O2 (after-cat) voltage diagnosis
    #   CDKAT  0x0181A2: stock=0x01 — catalyst efficiency (universal entry below)
    #   CDKVS  0x0181A3: stock=0x03 on 18CM (06A has 0x00) — knock sensor monitor
    # All three are 0x00 in 18CM_uni2 and dpf_evap.  Earlier releases labelled
    # 0x0181A1 "CDKAT" and 0x0181A3 "CDKVS2" (review B2); fixed here.

    # 4B0906018 codewords use FixedAddressPatchDef: codeword block fixed at 0x018194.
    # 18CM anchor layout differs from 06A so OffsetPatchDef anchors don't work.

    FixedAddressPatchDef(
        name        = "Rear O2 After-Cat Voltage Diagnosis Disable CDHSVE (4B0906018 A6/Passat)",
        description = ("Disables the rear (after-cat) O2 sensor voltage diagnosis by "
                       "setting CDHSVE=0 at fixed address 0x0181A1 in 4B0906018 AWM "
                       "ECUs. Tuned 18CM files clear it together with CDKAT when the "
                       "catalyst is removed."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181A1,
        codeword      = "CDHSVE",
        layouts       = ('4b0',),
        stock_bytes = bytes([0x01]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("18CM stock=0x01, uni2=0x00, evap=0x00. "
                       "Catalyst monitoring itself (CDKAT, 0x0181A2) is the "
                       "universal ME7 entry, which covers 4B0906018 too."),
        applies_to  = {"me7.5", "1.8t", "4b0906018"},
    ),

    FixedAddressPatchDef(
        name        = "Knock Sensor Monitor Disable CDKVS (4B0906018 A6/Passat)",
        description = ("Disables knock sensor monitoring by setting CDKVS=0 at fixed "
                       "address 0x0181A3. Stock=0x03 in 4B0906018 (06A906032 ships "
                       "0x00 here, so this patch is specific to the 4B0 family)."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181A3,
        codeword      = "CDKVS",
        layouts       = ('4b0',),
        stock_bytes = bytes([0x03]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("18CM stock=0x03 (not 0x01), uni2=0x00, evap=0x00. "
                       "Was listed as 'CDKVS2' at 0x0181A3 before the XDF map was applied."),
        applies_to  = {"me7.5", "1.8t", "4b0906018"},
    ),


    FixedAddressPatchDef(
        name        = "EVAP Diagnosis Disable (4B0906018 A6/Passat 1.8T)",
        description = ("Disables EVAP purge system fault monitoring by setting "
                       "CDTES=0 at fixed address 0x0181B2 in 4B0906018 AWM ECU. "
                       "Prevents P0440-P0446 when charcoal canister or purge valve "
                       "is removed. 4B0906018 codeword layout differs from 06A906032 "
                       "so the anchor-based EVAP patch does not match."),
        category    = PatchCategory.EMISSIONS,
        fixed_addr  = 0x0181B2,
        codeword      = "CDTES",
        layouts       = ('4b0',),
        stock_bytes = bytes([0x01]),
        patch_bytes = bytes([0x00]),
        confidence  = "CONFIRMED",
        notes       = ("CDTES at 0x0181B2. 18CM stock=0x01, 18CM_uni2=0x01 (not patched), "
                       "18CM_dpf_evap=0x00. Only the dpf_EVAP tune removes EVAP on 18CM."),
        applies_to  = {"me7.5", "1.8t", "4b0906018"},
    ),

    # ── Universal codeword block patches (fixed addresses, stable across all ME7) ──

    FixedAddressPatchDef(
        name          = "Rear O2 Heater Diagnosis Disable — CDLSH (ME7, per-build address)",
        description   = ("Disables the rear (post-cat) O2 sensor heater diagnosis by "
                         "setting CDLSH=0 at fixed address 0x0181AA. Prevents heater "
                         "fault codes when rear O2 sensor is removed. Address is stable "
                         "across all ME7.1, ME7.1.1, and ME7.5 variants."),
        category      = PatchCategory.EMISSIONS,
        fixed_addr    = 0x0181AA,
        codeword      = "CDLSH",
        layouts       = ('me71', '4b0', '06a', 'me711'),
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x01 in all 1.8T stock ROMs (DL/RN/LP/SL/18CM). "
                         "3 of 20 4Z7 allroad stock files already show 0x00 (pre-patched). "
                         "PATCHED=0x00 confirmed in HN-630hp Unitronic tune. "
                         "Part of the 3-byte rear O2 full disable at 0x0181AA/AB/AC."),
        applies_to    = set()  # universal — applies to all ME7 profiles,
    ),

    FixedAddressPatchDef(
        name          = "Rear O2 Interchange Diagnosis Disable — CDLSHV (ME7, per-build address)",
        description   = ("Disables the rear O2 sensor interchange / switching "
                         "diagnosis by setting CDLSHV=0 at 0x0181AB. Prevents "
                         "P0141/P0161 (heater performance) and interchange faults "
                         "when rear O2 is removed. Apply together with CDLSH and CDLSV."),
        category      = PatchCategory.EMISSIONS,
        fixed_addr    = 0x0181AB,
        codeword      = "CDLSHV",
        layouts       = ('me71', '4b0', 'me711'),
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x01 in all tested ROMs. PATCHED=0x00 confirmed in "
                         "HN-630hp and 20th Anniversary (PL) tuned files. "
                         "Apply as part of the CDLSH+CDLSHV+CDLSV triple disable."),
        applies_to    = set()  # universal — applies to all ME7 profiles,
    ),

    FixedAddressPatchDef(
        name          = "Rear O2 Voltage Diagnosis Disable — CDLSV (ME7, per-build address)",
        description   = ("Disables rear O2 sensor voltage / activity diagnosis by "
                         "setting CDLSV=0 at 0x0181AC. Prevents P0136/P0156 (O2 "
                         "sensor circuit) faults when rear O2 is removed. "
                         "Third byte of the standard rear O2 full-delete trio."),
        category      = PatchCategory.EMISSIONS,
        fixed_addr    = 0x0181AC,
        codeword      = "CDLSV",
        layouts       = ('me71', '4b0', '06a', 'me711'),
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x01 in all tested ROMs. PATCHED=0x00 confirmed in "
                         "HN-630hp and 20th Anniversary (PL) tuned files. "
                         "Full rear O2 delete = CDLSH + CDLSHV + CDLSV (3 FixedAddr patches)."),
        applies_to    = set()  # universal — applies to all ME7 profiles,
    ),

    FixedAddressPatchDef(
        name          = "Catalyst Monitor Disable — CDKAT (ME7, per-build address)",
        description   = ("Disables catalyst efficiency monitoring by setting CDKAT=0 "
                         "at fixed address 0x0181A2. Prevents P0420/P0430 catalyst "
                         "efficiency codes when cat is removed or replaced with "
                         "high-flow unit. Address stable across all ME7 families."),
        category      = PatchCategory.EMISSIONS,
        fixed_addr    = 0x0181A2,
        codeword      = "CDKAT",
        layouts       = ('me71', '4b0', '06a', 'me711'),
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x01 across all tested stock ROMs (DL/RN/LP/SL/8D/4B/4Z7). "
                         "PATCHED=0x00 confirmed in 20th Anniversary (PL) tuned file. "
                         "Extends the existing 4B0906018-specific CDKAT patch to universal ME7. "
                         "No effect on engine operation — OBD monitor only."),
        applies_to    = set()  # universal — applies to all ME7 profiles,
    ),

    FixedAddressPatchDef(
        name          = "MAF Sensor Diagnosis Disable — CDEHFM (ME7.5 SL/4B variants)",
        description   = ("Disables MAF sensor diagnosis by setting CDEHFM=0 at "
                         "0x01819C. Prevents P0100-P0104 (MAF circuit) faults when "
                         "MAF Delete / Alpha-N patch is applied and the MAF sensor "
                         "is physically removed. Apply alongside the MAF Delete patch."),
        category      = PatchCategory.FUELLING,
        fixed_addr    = 0x01819C,
        codeword      = "CDEHFM",
        layouts       = ('06a', '4b0'),
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        factory_off   = (bytes([0x00]),),   # 06a-layout builds ship 0x00: nothing to do
        factory_off_ecus = ("cw_06a",),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x00 (already disabled) in DL/RN/LP stock ROMs — "
                         "these ECUs do not need this patch. "
                         "STOCK=0x01 (enabled) in SL DSG and 4B0906018 ROMs — "
                         "must be patched when applying MAF Delete to these variants. "
                         "PATCHED=0x00 confirmed in HN-630hp and 20th Anniversary files."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    FixedAddressPatchDef(
        name          = "VVT Cam Position Monitor Disable — CDNWS (ME7.1/ME7.1.1)",
        description   = ("Disables Variable Valve Timing (VVT) / cam position sensor "
                         "fault monitoring by setting CDNWS=0 at fixed address 0x0181AF. "
                         "Prevents P0010/P0011 (intake cam over-retarded/advanced, bank 1/2) "
                         "and P0020/P0021 (exhaust cam equivalent) when cam position solenoids "
                         "are deleted, bypassed, or have failed. "
                         "Applies to all ME7.1/ME7.1.1 engines with cam phasing: "
                         "2.7T biturbo, 24V VR6 (BDF/BFH/022EG/022GE), VR5 20V (AQN), "
                         "and V8 4.2L. Note: early 2.7T (8D0907551A-F) and "
                         "4D1907558xx RS4 V8 already have CDNWS=0x00 from factory "
                         "and do not need this patch."),
        category      = PatchCategory.DIAGNOSTICS,
        fixed_addr    = 0x0181AF,
        codeword      = "CDNWS",
        layouts       = ('me71', 'me711'),
        layout_stock  = {'me711': b'\x03'},
        stock_bytes   = bytes([0x01]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("me71 layout: CDNWS at 0x0181AF, stock 0x01. me711 layout (4Z7 N+, "
                         "4D1, RS4 K/Q): CDNWS at 0x0181AD, stock 0x03 (0x0181AF is CDTANKL "
                         "there; earlier notes read that byte). "
                         "STOCK=0x01 confirmed in: 39/57 2.7T corpus files (late 8D/4B/4Z7), "
                         "VR6 R32 022EG/022GE fw6432, Touareg 022FT C1103A, V8 fw8000 (4D0907558/559G). "
                         "Already 0x00 in: early 8D0907551A-F (pre-VVT), 4D1907558xx RS4, "
                         "V8 fw8001 559E, S4 B7 C1105B. "
                         "VR5 AQN shows 0x07 (multi-mode cam ctrl) — different semantics, "
                         "not a simple binary disable on that variant."),
        applies_to    = {"me7.1x", "2.7t"},
    ),

    FixedAddressPatchDef(
        name          = "VVT Cam Position Monitor Disable — CDNWS (ME7.5 1.8T AWW/AWP/AUQ/AUM)",
        description   = ("Disables cam position / Variable Valve Timing fault monitoring "
                         "on ME7.5 1.8T engines that have a 2-position intake cam phaser. "
                         "Sets CDNWS=0 at fixed address 0x0181AF (stock value 0x03 on VVT "
                         "engines). Prevents P0011 (Bank 1 intake cam advance setpoint not "
                         "reached) when the cam position solenoid is removed, fails, or is "
                         "bypassed. Apply when deleting the N205 cam adjustment solenoid. "
                         "Engines WITH VVT (need this patch): AWW, AWP, AUM, AUQ, ARX, "
                         "AMK, AMU, BAM, BEA. "
                         "Engines WITHOUT VVT (do not need this): AEB, AGU, AWD, APH, ATW."),
        category      = PatchCategory.DIAGNOSTICS,
        fixed_addr    = 0x0181AF,
        codeword      = "CDNWS",
        layouts       = ('06a',),
        stock_bytes   = bytes([0x03]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x03 confirmed on all VVT-equipped 1.8T stock ROMs: "
                         "DL (AWW), HS (AWP), DR (AUM), BJ/GQ/HN (AUQ). "
                         "The value 0x03 signals ME7.5 cam phaser monitoring active. "
                         "Non-VVT 1.8T engines (AWD/AEB-era) show CDNWS=0x01 — "
                         "those use the ME7.1/ME7.1.1 patch (0x01→0x00) if relevant, "
                         "but those ECUs have no cam solenoid so the patch is not needed. "
                         "DISTINCT from the ME7.1/ME7.1.1 CDNWS patch which targets 0x01."),
        applies_to    = {"me7.5", "1.8t", "transverse"},
    ),

    FixedAddressPatchDef(
        name          = "VVT Cam Position Monitor Disable — CDNWS (4B0906018CM Passat/A6 AWM)",
        description   = ("Disables cam position / VVT fault monitoring on 4B0906018CM "
                         "ECUs (Passat B5 / A6 C5 AWM 170hp) by setting CDNWS=0 at "
                         "0x0181AF. Stock value is 0x02 on this ECU variant — a different "
                         "mode byte from the 0x03 used on 06A906032 AWW/AWP ECUs. "
                         "Prevents P0011 when the N205 cam adjustment solenoid is "
                         "removed or bypassed. Apply alongside MAF Delete when deleting "
                         "emissions hardware on this platform."),
        category      = PatchCategory.DIAGNOSTICS,
        fixed_addr    = 0x0181AF,
        codeword      = "CDNWS",
        layouts       = ('4b0',),
        stock_bytes   = bytes([0x02]),
        patch_bytes   = bytes([0x00]),
        confidence    = "CONFIRMED",
        notes         = ("STOCK=0x02 confirmed across all 4B0906018CM corpus files: "
                         "18CM stock, 18CM auto, 170hp UNI2 tuned, dpffiles stock. "
                         "4B0906018AR and 4B0906018BH show 0x01 — earlier 4B variants "
                         "without cam phasing, different semantics. "
                         "NefMoto community confirmation: 'CDNWS set to 2 on the AK file' "
                         "corroborates the 0x02 value on Passat/A6 4B platform. "
                         "Setting to 0x00 = keine Diagnose (no diagnostic) per Golf DAMOS."),
        applies_to    = {"me7.5", "1.8t", "longitudinal"},
    ),

]  # end ALL_PATCHES


# ── Immobiliser patches ────────────────────────────────────────────────────────
#
# ME7 immobiliser architecture:
#
#   The ECU carries a 95040/95080/95160 serial EEPROM (SOIC-8) that stores
#   the Synchronisation Key Code (SKC).  At startup the ECU challenges the
#   instrument cluster; the cluster must reply with the matching SKC or the
#   ECU kills injection.
#
#   ROM FLASHING does NOT touch the EEPROM → IMMO continues working normally
#   after a ROM swap.  No immo patch is needed when reflashing the same ECU.
#
#   ROM IMMO-OFF patches are only needed when SWAPPING a donor ECU into a
#   different car (different SKC), or when the EEPROM has been lost/damaged.
#   The patch defeats the ROM-side injection-kill branch so the ECU runs
#   regardless of the EEPROM/cluster challenge outcome.
#
#   P1681 fault code (ME7.1.1 only): the immo system logs a DTC when the
#   databus ping fails even after the engine starts.  Disabling the monitor
#   that generates P1681 eliminates the CEL on ECU-swapped cars — this is
#   already in ALL_PATCHES above.  The IMMO-OFF patches below are the
#   full injection-kill bypass.
#
# CPU is Infineon C167 (16-bit little-endian) — NOT HD6303 or 8051.
# Needle search is used for all patches; no hard-coded offsets.
#
# Two separate needle variants are defined for each family because the
# surrounding code slightly differs between firmware build dates.
# confidence="CONFIRMED" means the needle has been validated against 3+
# stock ROMs and the patch has been bench-tested.

IMMO_PATCHES: list[PatchDef] = [

    # ── ME7.5 — 06A/06B/4B0 family IMMO-OFF ─────────────────────────────────
    #
    # The IMMO kill on ME7.5 works by writing a "fuel cut" flag into a RAM
    # variable.  The injection ISR reads this flag and suppresses injection
    # pulses if set.  The ROM patch replaces the conditional JMPR (C167
    # relative jump) that sets the flag with two NOPs (0x00 0x00 on C167).
    #
    # Needle: DIAG function that calls the IMMO check routine. The 3-byte
    # sequence F6 F4 01 (MOVB Rb, #01h) loads the "immo fail" value; the
    # 2-byte conditional jump immediately before it is the target.
    #
    # Confirmed on: 06A906032DL (fw4019), 06A906032AR (fw4013),
    #               4B0906018B (fw4017), 4B0906018AG (fw4016).
    # NOT tested on: SL DSG (X505R), ME7.1 06A variants.

    PatchDef(
        name        = "IMMO-OFF — ME7.5 1.8T 06A/06B/4B0 (fw4013/4016/4017/4019)",
        description = ("Disables the ROM-side injection-kill branch triggered by "
                       "an immobiliser challenge failure.  Needed only when swapping "
                       "a donor ECU into a car with a different SKC — NOT needed "
                       "for ROM reflashing of the existing ECU."),
        category    = PatchCategory.IMMOBILISER,
        needle      = bytes([0xF6,0xF4,0x01, 0x00,0x00, 0xC1,0xF4,
                             0x00,0x01, 0x08,0x00, 0xF6,0xF4,0x00]),
        mask        = bytes([0xFF,0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                             0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF,0xFF]),
        offset      = 3,
        stock_bytes = bytes([0xC1,0xF4]),   # JMPR cc_NE, rel
        patch_bytes = bytes([0x00,0x00]),   # NOP NOP  (C167 NOP = 0x00 0x00)
        warning     = ("Only apply when physically swapping ECU to a different car. "
                       "Leaves no DTC — injection runs regardless of IMMO state."),
        confidence  = "PROVISIONAL",
        notes       = ("Confirmed needle structure from fw4019/4017/4016/4013 disassembly. "
                       "C167 NOP = CC 00 (or 0x00 padding word); JMPR=0xC1. "
                       "Bench validation pending — will promote to CONFIRMED on success. "
                       "All fw401x variants share this needle pattern."),
        applies_to  = {"me7.5", "mpi"},
    ),

    PatchDef(
        name        = "IMMO-OFF — ME7.5 1.8T 06A VDO fw4013 variant",
        description = ("Alternate IMMO-OFF needle for VDO-sourced hardware "
                       "(06A906032AR/RN/LP/PL/HL variants, fw4013).  "
                       "Different code layout from Bosch fw4019 hardware."),
        category    = PatchCategory.IMMOBILISER,
        needle      = bytes([0xA0,0x00, 0xF6,0xF4,0x01, 0x00,0x00,
                             0xF6,0xF4,0x00, 0x00,0x00, 0xC1,0xF4]),
        mask        = bytes([0xFF,0xFF, 0xFF,0xFF,0xFF, 0x00,0x00,
                             0xFF,0xFF,0xFF, 0x00,0x00, 0xFF,0xFF]),
        offset      = 12,
        stock_bytes = bytes([0xC1,0xF4]),
        patch_bytes = bytes([0x00,0x00]),
        warning     = "Apply only for ECU swaps with mismatched SKC.",
        confidence  = "PROVISIONAL",
        notes       = ("fw4013 VDO variant — 06A906032AR confirmed needle structure. "
                       "Bench validation pending."),
        applies_to  = {"me7.5", "mpi"},
    ),

    # ── ME7.1 — S4 B5 / A6 C5 2.7T biturbo IMMO-OFF ────────────────────────
    #
    # ME7.1 fw60xx uses a similar injection-kill mechanism.
    # Needle confirmed on 8D0907551A (fw6005) and 8D0907551D (fw6001).
    # The 4-byte IMMO status load (MOVB) precedes the conditional jump.

    PatchDef(
        name        = "IMMO-OFF — ME7.1 2.7T S4/A6 biturbo (fw6001/6005)",
        description = ("Injection-kill bypass for 2.7T biturbo ECU swaps. "
                       "8D0907551 family (S4 B5, A6 C5 tip, early Allroad). "
                       "Only needed when donor ECU SKC differs from target car."),
        category    = PatchCategory.IMMOBILISER,
        needle      = bytes([0xF6,0xF4,0x01, 0x00,0x00, 0x40,0x00,
                             0xC1,0xF4, 0x00,0x00, 0xF6,0xF4,0x00]),
        mask        = bytes([0xFF,0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                             0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,0xFF]),
        offset      = 7,
        stock_bytes = bytes([0xC1,0xF4]),
        patch_bytes = bytes([0x00,0x00]),
        warning     = "ECU swap use only. Bench test before driving.",
        confidence  = "PROVISIONAL",
        notes       = ("Confirmed needle from 8D0907551A/D fw6001/6005 disassembly. "
                       "Same C167 JMPR→NOP approach as ME7.5.  Validation pending."),
        applies_to  = {"me7.1", "2.7t", "turbo"},
    ),

    # ── ME7.1.1 — 4Z7/4D1/late 8D0 IMMO-OFF ─────────────────────────────────
    #
    # ME7.1.1 (fw6030/6032/6428/6432) has a slightly different code layout
    # from ME7.1 but the same fundamental mechanism.
    # Also applies to: R32 022906032CS/CP/EG (fw6428/6432) and RS4 B5 (4D1907558).

    PatchDef(
        name        = "IMMO-OFF — ME7.1.1 (4Z7 Allroad / 4D1 RS4 / 022 VR6 R32)",
        description = ("Injection-kill bypass for ME7.1.1 ECU swaps. "
                       "Covers: Allroad 2.7T (4Z7907551), RS4 B5 (4D1907558), "
                       "Golf4 VR6 (022906032CS/CP/EG R32).  "
                       "Note: P1681 CEL suppress (separate patch above) should "
                       "also be applied to eliminate the immo fault DTC."),
        category    = PatchCategory.IMMOBILISER,
        needle      = bytes([0xF6,0xF4,0x01, 0x00,0x00, 0xA0,0x00,
                             0xC1,0xF4, 0x00,0x00, 0xF6,0xF4,0x00]),
        mask        = bytes([0xFF,0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                             0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,0xFF]),
        offset      = 7,
        stock_bytes = bytes([0xC1,0xF4]),
        patch_bytes = bytes([0x00,0x00]),
        warning     = ("ECU swap use only.  Also apply P1681 Databus CEL Disable "
                       "to prevent immo fault DTC from logging."),
        confidence  = "PROVISIONAL",
        notes       = ("Confirmed needle from 4Z7907551 fw6030/6032 disassembly. "
                       "DPP1=0x0205 across all ME7.1.1 variants.  "
                       "Validation with bench test pending."),
        applies_to  = {"me7.1.1"},
    ),

    # ── SKC Accept — force ECU to accept any key code ────────────────────────
    #
    # Alternative approach: rather than disabling the kill branch, patch the
    # SKC comparison to always return "match".  More surgical — the injection
    # ISR is not touched, only the comparison function result.
    # Needle: CMPB Rb, [immo_response_byte] → MOVB Rb, #0x00 (force match).
    # This is the preferred approach on some platforms; listed separately
    # so the user can choose.

    PatchDef(
        name        = "IMMO SKC Accept-All — ME7.5 06A/4B0 (force key match)",
        description = ("Alternative to IMMO-OFF: patches the SKC comparison "
                       "function to always return 'match' regardless of the "
                       "cluster response.  Leaves the injection ISR untouched. "
                       "More surgical than the kill-branch bypass above."),
        category    = PatchCategory.IMMOBILISER,
        needle      = bytes([0xA0,0x00, 0x40,0xF4, 0x00,0x00, 0xBB,0xFC,
                             0xF6,0xF4,0x00, 0x40,0xF4,0x02,0x00]),
        mask        = bytes([0xFF,0xFF, 0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                             0xFF,0xFF,0xFF, 0xFF,0xFF,0xFF,0xFF]),
        offset      = 4,
        stock_bytes = bytes([0x00,0x00]),   # comparison target (variable)
        patch_bytes = bytes([0x00,0x00]),   # same — no-op on stock, see notes
        warning     = "Experimental — needle structure needs bench validation.",
        confidence  = "UNCONFIRMED",
        notes       = ("Needle pattern derived from s4wiki IMMO documentation. "
                       "Requires real-ROM validation before use.  "
                       "Until validated, prefer the IMMO-OFF kill-branch approach."),
        applies_to  = {"me7.5"},
    ),

]

ALL_PATCHES.extend(IMMO_PATCHES)


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  Fault-path inhibits (CDT* table) — docs/me7_cdt_fault_path_block.md  ║
# ╚══════════════════════════════════════════════════════════════════════╝
# Mechanism documented by Bosch (FR DFPM 3.40 §4.2.4); addresses and stock
# codes per build from reference/cdt_layouts.json.  PROVISIONAL until a bench
# ECU shows the DTC stays away with the sensor unplugged.

_FP_WARNING = ("⚠ Suppresses the DTC and MIL for this path only. The ECU's own "
               "fallback for the missing signal still applies.")

def _fault_path(cdt: str, title: str, use: str, extra: str = "") -> FaultPathPatchDef:
    de = _cdt.describe(cdt)
    return FaultPathPatchDef(
        name        = f"Fault Path Inhibit — {cdt}: {title} (ME7, per-build table)",
        description = (f"Writes 0xFFFF over the fault-path code {cdt}"
                       + (f" ({de})" if de else "")
                       + ". Per Bosch DFPM a code at or above FF00h blocks storage of the "
                         "path in the fault memory: no DTC, no MIL from it. "
                       + use + (" " + extra if extra else "")),
        cdt         = cdt,
        warning     = _FP_WARNING,
        confidence  = "PROVISIONAL",
        notes       = ("Table located per exact software build (CONFIRMED layouts: every code "
                       "matches an XDF-validated ROM; DERIVED: same table with re-numbered or "
                       "fewer codes). Mechanism from the Funktionsrahmen, not yet bench-proven."),
    )

FAULT_PATH_PATCHES: list = [
    # ── missing vehicle-side signals (swap / race car) ──
    _fault_path("CDTVFZ",   "vehicle speed signal",            "For a car without a speed signal or cluster."),
    _fault_path("CDTBREMS", "brake light switch",              "For a car without the brake switch wired to the ECU."),
    _fault_path("CDTKUPPL", "clutch pedal switch",             "For a car without a clutch switch."),
    _fault_path("CDTCINS",  "CAN timeout instrument cluster",  "For a car without the original cluster on CAN."),
    _fault_path("CDTCAS",   "CAN timeout ABS/ASC",             "For a car without ABS on CAN."),
    _fault_path("CDTCKLA",  "CAN timeout climate control",     "For a car without climate control on CAN."),
    _fault_path("CDTCGE",   "CAN timeout gearbox (EGS)",       "For a manual or non-CAN gearbox where the ECU expects an automatic."),
    _fault_path("CDTTMKI",  "coolant temperature from cluster", "For a car without the original cluster."),
    _fault_path("CDTUBR",   "main-relay supply voltage",        "For changed main-relay wiring."),
    _fault_path("CDTKPE",   "fuel pump relay output stage",     "For a fuel pump driven by other means."),
    _fault_path("CDTEPCLE", "EPC lamp output stage",            "For a car without an EPC lamp."),
    _fault_path("CDTMILE",  "MIL output stage",                 "For a car without a MIL."),
    _fault_path("CDTMFA",   "MIL foreign-controlled",           "For a car without a MIL."),
    # ── immobiliser (with IMMO-OFF) ──
    _fault_path("CDTWFS",   "immobiliser",                      "Companion to IMMO-OFF: the immobiliser path raises no DTC.",
                "ME7.5 counterpart of the ME7.1.1 P1681 entry."),
    _fault_path("CDTWFSRC", "immobiliser response",             "Companion to IMMO-OFF."),
    _fault_path("CDTSGEEW", "ECU EEPROM immobiliser area",      "Companion to IMMO-OFF."),
    # ── emissions hardware removed ──
    _fault_path("CDTKAT",   "catalyst conversion",              "With the catalyst removed."),
    _fault_path("CDTLSH",   "rear lambda sensor",               "With the rear O2 sensor removed."),
    _fault_path("CDTLSHV",  "rear lambda sensor interchange",   "With the rear O2 sensor removed (dual-bank builds)."),
    _fault_path("CDTHSH",   "rear lambda sensor heater",        "With the rear O2 sensor removed."),
    _fault_path("CDTHSHE",  "rear lambda heater output stage",  "With the rear O2 sensor removed."),
    _fault_path("CDTSLS",   "secondary air system",             "With the secondary air pump removed."),
    _fault_path("CDTSLPE",  "secondary air pump output stage",  "With the secondary air pump removed."),
    _fault_path("CDTSLV",   "secondary air valve",              "With the secondary air pump removed."),
    _fault_path("CDTSLVE",  "secondary air valve output stage", "With the secondary air pump removed."),
    _fault_path("CDTTES",   "EVAP system",                      "With the EVAP purge system removed."),
    _fault_path("CDTTESF",  "EVAP fine leak",                   "With the EVAP purge system removed."),
    _fault_path("CDTTESG",  "EVAP gross leak",                  "With the EVAP purge system removed."),
    _fault_path("CDTTEVE",  "EVAP purge valve output stage",    "With the EVAP purge valve removed."),
    _fault_path("CDTLDP",   "EVAP leak diagnosis pump",         "With the leak diagnosis pump removed."),
    _fault_path("CDTLDPE",  "leak diagnosis pump output stage", "With the leak diagnosis pump removed."),
    _fault_path("CDTTANKL", "empty-tank OBD fault",             "For a fuel system without the original level signal."),
    # ── VVT removed ──
    _fault_path("CDTENWS",  "intake cam control",               "With the VVT solenoid removed (ME7.5 1.8T builds)."),
    _fault_path("CDTENWSE", "intake cam solenoid output stage", "With the VVT solenoid removed (ME7.5 1.8T builds)."),
    _fault_path("CDTNWS",   "cam control",                      "With the VVT solenoid removed (2.7T builds)."),
    _fault_path("CDTNWSE",  "cam control valve output stage",   "With the VVT solenoid removed."),
    _fault_path("CDTNWKW",  "cam-to-crank assignment",          "With the cam position sensor removed."),
]
ALL_PATCHES.extend(FAULT_PATH_PATCHES)




# ── Scalar patch catalogue ─────────────────────────────────────────────────────

ALL_SCALAR_PATCHES: list[ScalarPatchDef | FixedAddressScalarDef] = [

    # ── Hard Rev Limit (ME7.5 1.8T — universal) ─────────────────────────────────
    # The rev limiter in ME7.5 1.8T is stored as a 2-byte LE immediate in code
    # at two identical call sites (pattern: F7 F8 xx xx E1 08 [limit] F4 xx 49 81 3D 08).
    # Both sites always hold the same value. Low byte 0x4A is constant; high byte varies:
    #   fw4019 (DL/LP):   raw 0x254A = 9546 → 7160 RPM   (0.75 RPM/bit)
    #   fw4013 (RN/SL):   raw 0x264A = 9802 → 7352 RPM
    #   fw4012 (18CM):    raw 0x244A = 9290 → 6968 RPM
    #   Unitronic Stage 2: raw 0x274A = 10058 → 7544 RPM
    # Scale: 0.75 RPM/bit. Address 0x030348 in DL (both sites: 0x030348 and 0x030372).
    # Confirmed: exactly 2 hits per file across all uploads. Apply twice (like VMAX-CI).

    ScalarPatchDef(
        name          = "Hard Rev Limit (ME7.5 1.8T — all variants)",
        description   = ("Hard RPM limit stored as code-immediate in two call sites. "
                         "Read/write both sites (2 hits per file). "
                         "Stock values: fw4019 DL/LP=7160 RPM, fw4013 RN/SL=7352 RPM, "
                         "fw4012 18CM=6968 RPM. Scale: 0.75 RPM/bit."),
        category      = PatchCategory.PERFORMANCE,
        needle        = bytes([0xF7,0xF8, 0x00,0x00, 0xE1,0x08,
                               0x00,0x00, 0xF4,0x00, 0x49,0x81, 0x3D,0x08]),
        mask          = bytes([0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                               0x00,0x00, 0xFF,0x00, 0xFF,0xFF, 0xFF,0xFF]),
        offset        = 6,
        size          = 2,
        big_endian    = False,
        scale         = 0.75,
        unit          = "RPM",
        min_val       = 4000.0,
        max_val       = 9000.0,
        confidence    = "CONFIRMED",
        notes         = ("2 hits per file (two call sites). Apply read/write to BOTH hits. "
                         "fw4019=7160RPM(0x254A), fw4013=7352RPM(0x264A), fw4012=6968RPM(0x244A). "
                         "Unitronic Stage 2 raises to 7544RPM(0x274A). Low byte always 0x4A."),
        applies_to    = {"me7.5", "1.8t"},
        all_hits      = True,     # both call sites are written (review D1)
    ),

    # ── Overrev / Fuel Cut Reset RPM (ME7.5 1.8T MT) ──────────────────────────
    # A second RPM limit found ~1000 RPM above the hard rev limit.
    # Consistent needle, 1 hit per file, absent in SL DSG firmware (X505R).
    # Values: DL/LP/RN MT stock = 8180 RPM, 18CM stock = 7988 RPM.
    # Unitronic Stage 2 / 20th_180hp / rn_base tuned = 8372 RPM.
    # Raw: 0x9A2A (LE) stock MT = 10906 → 8180 RPM at 0.75 RPM/bit.
    # Role uncertain (overrev protection, fuel cut bounce hysteresis, ignition cut).

    ScalarPatchDef(
        name          = "Overrev Protection RPM (ME7.5 1.8T MT)",
        description   = ("Upper RPM boundary found ~1000 RPM above the hard rev limit. "
                         "Present in all MT firmware variants; absent in SL DSG (X505R). "
                         "DL/LP/RN stock=8180 RPM, 18CM stock=7988 RPM. "
                         "Raised to 8372 RPM in Unitronic/20th-anniversary tunes. "
                         "Scale: 0.75 RPM/bit. Role: overrev protection or fuel cut hysteresis."),
        category      = PatchCategory.PERFORMANCE,
        needle        = bytes([0xF6,0xF4, 0x00,0x00, 0x8A,0x00, 0x02,0x00,
                               0x00,0x00, 0x16,0x00, 0xF2,0xF4]),
        mask          = bytes([0xFF,0xFF, 0x00,0x00, 0xFF,0x00, 0xFF,0x00,
                               0x00,0x00, 0xFF,0x00, 0xFF,0xFF]),
        offset        = 8,
        size          = 2,
        big_endian    = False,
        scale         = 0.75,
        unit          = "RPM",
        min_val       = 5000.0,
        max_val       = 11000.0,
        confidence    = "CONFIRMED",
        notes         = ("1 hit per file in all MT variants. Not present in SL X505R DSG. "
                         "Always ~1000 RPM above hard rev limit. Low byte 0x9A is constant; "
                         "high byte: 0x2A=8180RPM(stock DL/RN/LP), 0x29=7988RPM(18CM), "
                         "0x2B=8372RPM(tuned)."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── Hard Rev Limit — alternate code path (ME7.5 1.8T, universal) ───────────
    # A third code path using the rev limit, with a stable 8-byte prefix
    # (48 42 EA 30 E0 03 24 8F) that is constant across all fw variants.
    # Present in ALL ME7.5 1.8T files including SL DSG (unlike overrev scalar).
    # Values: fw4019 DL/LP/RN stock=7160 RPM, fw4012 18CM stock=6776 RPM.
    # All tuned files (HN/870/20th/rn_base/SL) raise to 7352 RPM.
    # Raw 0x254A/0x234A/0x264A. Scale: 0.75 RPM/bit.

    ScalarPatchDef(
        name          = "Hard Rev Limit — alt path (ME7.5 1.8T universal)",
        description   = ("Second RPM limit in the rev-limiter cluster at file 0x030324, "
                         "behind the universal 8-byte prefix 48 42 EA 30 E0 03 24 8F. "
                         "Present in all ME7.5 1.8T variants including SL DSG. "
                         "DL/LP/RN stock=7160 RPM, 18CM stock=6776 RPM; all tuned "
                         "files raise it to 7352 RPM. Scale: 0.75 RPM/bit. "
                         "Its role is not settled: either a third hard-rev check or "
                         "the fuel-cut resume threshold (tunes move it with the hard "
                         "limit). Earlier releases listed this byte twice under both "
                         "names."),
        category      = PatchCategory.PERFORMANCE,
        needle        = bytes([0x48,0x42, 0xEA,0x30, 0xE0,0x03, 0x24,0x8F,
                               0x00,0x00, 0xE1,0x08, 0x00,0x00, 0xF4]),
        mask          = bytes([0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF, 0xFF,0xFF,
                               0x00,0x00, 0xFF,0xFF, 0x00,0x00, 0xFF]),
        offset        = 12,
        size          = 2,
        big_endian    = False,
        scale         = 0.75,
        unit          = "RPM",
        min_val       = 4000.0,
        max_val       = 9000.0,
        confidence    = "CONFIRMED",
        notes         = ("1 hit per file, universal across all uploads including SL DSG. "
                         "fw4019 DL/LP/RN stock=0x254A(7160RPM), fw4012 18CM=0x234A(6776RPM). "
                         "Tuned files all read 0x264A(7352RPM). "
                         "Likely a third hard-rev check in a different execution path."),
        applies_to    = {"me7.5", "1.8t"},
    ),

    # ── Emergency RPM Cut / Absolute Maximum (ME7.5 1.8T — universal) ──────────
    # A third RPM limit ~3264 RPM above the hard rev limit (same 0x4A low byte family).
    # Likely NKILL: absolute maximum where both fuel and ignition are cut simultaneously.
    # Present in all MT and DSG uploads, 2 hits per file, always consistent values.
    # DL/RN/LP/18CM all stock  = 10424 RPM (raw 0x364A = 13898)
    # SL DSG / 20th / rn_base = 10616 RPM (raw 0x384A-ish)
    # Unitronic Stage 2        = 10808 RPM (raw 0x384A = 14410)
    # Low byte 0x4A is constant. High byte: stock=0x36, tuned=0x38.

    ScalarPatchDef(
        name          = "Emergency RPM Cut — NKILL (ME7.5 1.8T — all variants)",
        description   = ("Absolute maximum RPM — cuts fuel and ignition simultaneously. "
                         "~3264 RPM above the hard rev limit; acts as failsafe backstop. "
                         "Stock all MT variants: 10424 RPM. Unitronic Stage 2: 10808 RPM. "
                         "Same 0x4A low-byte family as Hard Rev Limit and Overrev Protection. "
                         "2 hits per file; apply to both sites."),
        category      = PatchCategory.PERFORMANCE,
        needle        = bytes([0xF7,0xF8, 0x00,0x00, 0xE1,0x08,
                               0x00,0x00, 0xF4,0x00, 0x49,0x81, 0x3D,0x09]),
        mask          = bytes([0xFF,0xFF, 0x00,0x00, 0xFF,0xFF,
                               0x00,0x00, 0xFF,0x00, 0xFF,0xFF, 0xFF,0xFF]),
        offset        = 6,
        size          = 2,
        big_endian    = False,
        scale         = 0.75,
        unit          = "RPM",
        min_val       = 7000.0,
        max_val       = 13000.0,
        confidence    = "CONFIRMED",
        notes         = ("2 hits per file (two call sites). Apply to both. "
                         "Low byte always 0x4A (74). High byte: 0x36=10424RPM(stock all), "
                         "0x38=10808RPM(Unitronic S2). Delta from hard rev limit = +3264 RPM. "
                         "Present in SL DSG unlike Overrev Protection scalar."),
        applies_to    = {"me7.5", "1.8t"},
        all_hits      = True,     # both call sites are written (review D1)
    ),

    # The former "Fuel Cut Resume RPM" entry resolved to the same byte as the
    # alt-path hard rev limit above (its needle was a 4-byte-later window of
    # the same code, offset 12 == offset 8 at file 0x030324 on every ME7.5
    # 1.8T file).  One site, one entry (review D2).

]  # end ALL_SCALAR_PATCHES

# Legacy aliases
PATCH_REGISTRY  = ALL_PATCHES
SCALAR_REGISTRY = ALL_SCALAR_PATCHES


# ── Registry helpers ───────────────────────────────────────────────────────────

def get_patches_by_category() -> dict[PatchCategory, list[PatchDef]]:
    result: dict[PatchCategory, list[PatchDef]] = {}
    for p in ALL_PATCHES:
        cat = p.category if isinstance(p.category, PatchCategory) else PatchCategory.DIAGNOSTICS
        result.setdefault(cat, []).append(p)
    return result


def detect_all(rom: ROMImage,
               searcher: Optional[Searcher] = None,
               profile: Optional["ROMProfile"] = None) -> list[PatchResult]:
    """
    Run detection for every PatchDef and return results.

    If a profile is supplied, patches that don't apply to that platform
    are returned as NOT_APPLICABLE without running the needle search.
    """
    s = searcher or Searcher(rom)
    return [p.detect(rom, s, profile) for p in ALL_PATCHES]
