"""tools/ghidra_import.py: C167 address -> file offset at the ME7 flash base."""
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "ghidra_import", Path(__file__).resolve().parents[1] / "tools" / "ghidra_import.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


def test_flash_base_is_0x800000():
    # boot-mode read of a 4B0906018CM: flash at segments 0x80-0x8F
    assert gi.C167_BASE == 0x800000
    assert gi.c167_to_file(0x800000) == 0
    assert gi.c167_to_file(0x8120DD) == 0x0120DD
    assert gi.c167_to_file(0x8FFFFF) == 0x0FFFFF


@pytest.mark.parametrize("addr", [0x0120DD, 0x80000, 0x900000])
def test_outside_flash_refused(addr):
    with pytest.raises(ValueError):
        gi.c167_to_file(addr)


def test_json_export(tmp_path):
    p = tmp_path / "sym.json"
    p.write_text(json.dumps([{"name": "KFZW", "address": "0x8120DD"},
                             {"name": "OLD", "address": "0x920DD"}]))
    assert gi.parse_ghidra_json(str(p)) == {"KFZW": 0x0120DD}
