"""
meseventool/flasher.py
======================
Hand a saved ROM to an external flash tool ("Save and Flash").

MESevenTool does not talk to the ECU itself.  The flasher is a command line
built from a template, by default VAGFlasher (github.com/dspl1236/VAGFlasher):

    vagflasher flash --ecu {ecu} --interface {interface} {file}

Placeholders: ``{file}`` (the saved ROM), ``{ecu}`` (``me7`` or ``me711``
from the loaded ROM's identity), ``{interface}``, ``{host}``, ``{dll}``.
``--host`` / ``--dll`` are appended when set and not already in the
template; ``--dry-run`` is appended when the dry-run flag is on.

Pre-flight refuses to hand over a file whose checksums are not all valid,
a file that is not a full 1 MB ME7 image, or a command whose executable is
not on PATH.  Nothing here asks "flash anyway": the GUI's Save and Flash
button is the one place in the tool that writes to a car, and it only
accepts a file every layer of the tool agrees on.

Status (2026-11-30): VAGFlasher's ME7 platform (KWP2000 over a J2534 K-line
cable) is merged upstream; its security-access key schedule is PROVISIONAL
until a bench ECU has accepted it, so the first real run belongs on a bench
(identify, dry run, read back) and not on a car.  The command template is
editable so any other KWP2000 flasher can be used.
"""

from __future__ import annotations

import os
import shlex
import shutil
from dataclasses import dataclass, asdict, field
from typing import Dict, List, Optional, Sequence

from .rom import ROMImage

DEFAULT_COMMAND = "vagflasher flash --ecu {ecu} --interface {interface} {file}"
INTERFACES      = ("j2534", "funkbridge")
ME7_FLASH_SIZE  = 0x100000


@dataclass
class FlashSettings:
    command:   str  = DEFAULT_COMMAND
    interface: str  = "j2534"
    host:      str  = ""          # FunkBridge host
    dll:       str  = ""          # J2534 DLL path
    dry_run:   bool = False
    extra_args: List[str] = field(default_factory=list)

    def to_mapping(self) -> Dict[str, object]:
        d = asdict(self)
        d["extra_args"] = " ".join(self.extra_args)
        return d

    @classmethod
    def from_mapping(cls, m: Dict[str, object]) -> "FlashSettings":
        s = cls()
        s.command   = str(m.get("command") or DEFAULT_COMMAND)
        s.interface = str(m.get("interface") or "j2534")
        s.host      = str(m.get("host") or "")
        s.dll       = str(m.get("dll") or "")
        dr = m.get("dry_run", False)
        s.dry_run   = dr if isinstance(dr, bool) else str(dr).lower() in ("1", "true", "yes")
        extra = m.get("extra_args") or ""
        s.extra_args = _split(str(extra)) if isinstance(extra, str) else list(extra)
        return s


def ecu_token(ecu_hw: str) -> str:
    """VAGFlasher's platform name for an ME7 variant."""
    hw = (ecu_hw or "").upper().replace(" ", "")
    return "me711" if hw.startswith("ME7.1.1") else "me7"


def _split(template: str) -> List[str]:
    """Split a command line into tokens, keeping Windows paths intact."""
    toks = shlex.split(template, posix=False)
    out = []
    for t in toks:
        if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
            t = t[1:-1]
        out.append(t)
    return out


def build_command(settings: FlashSettings, rom_path: str, ecu: str) -> List[str]:
    """The argv the flasher is started with.  Values are substituted per
    token, so a path with spaces stays one argument."""
    values = {"file": rom_path, "ecu": ecu, "interface": settings.interface,
              "host": settings.host, "dll": settings.dll}
    argv: List[str] = []
    for tok in _split(settings.command):
        for k, v in values.items():
            tok = tok.replace("{" + k + "}", v)
        argv.append(tok)
    tmpl = settings.command
    if settings.host and "{host}" not in tmpl and "--host" not in tmpl:
        argv += ["--host", settings.host]
    if settings.dll and "{dll}" not in tmpl and "--dll" not in tmpl:
        argv += ["--dll", settings.dll]
    argv += list(settings.extra_args)
    if settings.dry_run and "--dry-run" not in argv:
        argv.append("--dry-run")
    return argv


def executable(argv: Sequence[str]) -> Optional[str]:
    """Resolved path of the command's program, or None when not found."""
    if not argv:
        return None
    exe = argv[0]
    if os.path.sep in exe or (os.altsep and os.altsep in exe):
        return exe if os.path.isfile(exe) else None
    return shutil.which(exe)


def preflight(settings: FlashSettings, rom: Optional[ROMImage], rom_path: Optional[str],
              checksums_ok: Optional[bool], dirty: bool) -> List[str]:
    """Reasons not to flash; empty when the hand-over may proceed."""
    problems = []
    if rom is None:
        return ["No ROM loaded."]
    if not rom_path or not os.path.isfile(rom_path):
        problems.append("The ROM has not been saved to a file.")
    if dirty:
        problems.append("The ROM has unsaved changes; the file on disk is not what is shown.")
    if rom.size != ME7_FLASH_SIZE:
        problems.append(f"Not a full ME7 flash image: {rom.size // 1024} KB file, "
                        f"{ME7_FLASH_SIZE // 1024} KB expected. Extracts cannot be flashed.")
    if checksums_ok is None:
        problems.append("Checksums could not be verified.")
    elif not checksums_ok:
        problems.append("Checksums are not all valid. Use Fix Checksums first.")
    argv = build_command(settings, rom_path or "", "me7")
    if executable(argv) is None:
        problems.append(f"Flasher not found: {argv[0]!r} is not on PATH "
                        "(install VAGFlasher or edit the command in Flasher Settings).")
    return problems
