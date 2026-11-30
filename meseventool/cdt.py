"""
meseventool/cdt.py
==================
The ME7 fault-path code table ("Codewort Tester", ``CDT*``).

Every diagnostic fault path *xyz* in ME7 has a 16-bit calibration constant
``CDTxyz``: the fault number the ECU reports for that path to the dealer
tester (Bosch DFPM 3.40, Funktionsrahmen §4.2.4, "Fehlernummer für Ausgabe an
Kundendiensttester nach RB-Standard").  The constants sit in one table,
sorted by name, with a dummy ``CDTAAA = 0`` first and ``CDTZZZ = 0`` last.

Two documented special values (same FR paragraph):

* ``0000``  is forbidden — it marks an empty fault-memory slot.
* ``>= FF00h`` is the *Sperrbedingung für Fehlerabspeicherung*: a path with
  such a code is never written to the fault memory, so it raises no DTC and
  cannot light the MIL.  That is the switch this module exposes.

Which paths a build has, and where its table starts, differ per software
build, so the table is resolved per exact version string from
``reference/cdt_layouts.json`` (XDF-validated name lists plus the stock codes
read from the ROM corpus; see ``docs/me7_cdt_fault_path_block.md``).  A build
that is not in the file gets no addresses.
"""

from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Sequence

from .rom import ROMImage

_JSON_PATH = os.path.join(os.path.dirname(__file__), "..", "reference", "cdt_layouts.json")

#: codes at or above this value block fault-memory storage (FR DFPM §4.2.4)
INHIBIT_MIN   = 0xFF00
#: the value written to inhibit a path
INHIBIT_VALUE = 0xFFFF

# The table is preceded by a run of 0x03xx words and eight zero bytes; with
# CDTAAA's own two zero bytes that is ten zeros.  One hit in a ROM locates
# CDTAAA.  This is only a cross-check: addresses come from the layout file.
_LOCATOR = re.compile(rb'(?:[\x00-\xff]\x03){8}\x00{10}', re.S)


@dataclass(frozen=True)
class CDTLayout:
    version_string: str
    start:          int             # file offset of CDTAAA
    list_id:        str             # which name list ("hs", "cb", "g", "f", "r", "m")
    names:          Sequence[str]   # CDTAAA … CDTZZZ
    codes:          Sequence[int]   # stock code per name on this build
    confidence:     str             # CONFIRMED (every code equals an XDF-validated ROM) / DERIVED
    part_numbers:   Sequence[str]

    def index(self, name: str) -> Optional[int]:
        try:
            return self.names.index(name)
        except ValueError:
            return None

    def address(self, name: str) -> Optional[int]:
        i = self.index(name)
        return None if i is None else self.start + 2 * i

    def stock_code(self, name: str) -> Optional[int]:
        i = self.index(name)
        return None if i is None else self.codes[i]

    @property
    def end(self) -> int:
        """File offset of CDTZZZ."""
        return self.start + 2 * (len(self.names) - 1)

    def verify(self, rom: ROMImage) -> bool:
        """The table's delimiters are where this layout says: CDTAAA and
        CDTZZZ read 0 and the eight bytes before CDTAAA are 0."""
        if rom.size < self.end + 2 or self.start < 8:
            return False
        d = rom.data
        return (struct.unpack_from("<H", d, self.start)[0] == 0
                and struct.unpack_from("<H", d, self.end)[0] == 0
                and bytes(d[self.start - 8:self.start]) == b"\x00" * 8)


@lru_cache(maxsize=1)
def _data() -> dict:
    with open(_JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


def layout_for(version_string: str) -> Optional[CDTLayout]:
    """The fault-path table layout for an exact version string, or None."""
    if not version_string:
        return None
    b = _data()["builds"].get(version_string)
    if b is None:
        return None
    return CDTLayout(version_string, b["start"], b["list"],
                     tuple(_data()["lists"][b["list"]]), tuple(b["codes"]),
                     b["confidence"], tuple(b["part_numbers"]))


def known_builds() -> Dict[str, dict]:
    return dict(_data()["builds"])


def all_names() -> List[str]:
    """Every named CDT constant across the lists.  Placeholder slots
    (``<name>+?``: an entry Bosch added whose name is in no XDF we have)
    are left out; they exist only to keep the other offsets right."""
    names = set()
    for lst in _data()["lists"].values():
        names.update(n for n in lst if "?" not in n)
    return sorted(names)


def describe(name: str) -> str:
    """The XDF description (German, Bosch wording) of a CDT constant."""
    return _data()["descriptions"].get(name, "")


def locate_block(rom: ROMImage) -> Optional[int]:
    """Offset of CDTAAA found by pattern, when the pattern occurs exactly
    once in the image; None otherwise.  Independent of the layout file."""
    hits = [m.end() - 2 for m in _LOCATOR.finditer(bytes(rom.data))]
    return hits[0] if len(hits) == 1 else None


def read_code(rom: ROMImage, layout: CDTLayout, name: str) -> Optional[int]:
    addr = layout.address(name)
    if addr is None or addr + 2 > rom.size:
        return None
    return struct.unpack_from("<H", rom.data, addr)[0]
