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

Two back ends:

- **VAGFlasher library** (``backend`` "auto" when the ``vagflasher`` package
  is importable and the command is the default one, or "library"): the
  flash runs in-process through VAGFlasher's Qt-free job layer
  (``vagflasher.gui.jobs``), so the dialog gets per-sector progress, the
  library's own hints (login stub, immobilizer precondition, seed lockout),
  a KKL cable with a COM port, and a cancel that is refused from the first
  erase on.  MESevenTool carries no protocol code of its own.
- **Command line** (``backend`` "command", or "auto" without the package or
  with a custom command): the template above, run as an external process.

Bench status (2026-12-07): VAGFlasher's ME7 K-line path has read, written
and restored 06A906032DL/RN on a KKL cable.  The first run on a new ECU still
belongs on a bench (identify, dry run, read back), not on a car.

KWPBridge and the flasher cannot share a K-line cable: pre-flight refuses
while KWPBridge is running.
"""

from __future__ import annotations

import os
import shlex
import shutil
from dataclasses import dataclass, asdict, field
from typing import Dict, List, Optional, Sequence

from .rom import ROMImage

DEFAULT_COMMAND = "vagflasher flash --ecu {ecu} --interface {interface} {file}"
INTERFACES      = ("kkl", "j2534", "funkbridge")
BACKENDS        = ("auto", "library", "command")
LIBRARY_INTERFACES = ("kkl", "j2534")       # what vagflasher.gui.jobs connects through
ME7_FLASH_SIZE  = 0x100000


@dataclass
class FlashSettings:
    command:   str  = DEFAULT_COMMAND
    interface: str  = "kkl"
    host:      str  = ""          # FunkBridge host
    dll:       str  = ""          # J2534 DLL path
    port:      str  = "auto"      # KKL serial port (auto: first KKL-looking USB serial)
    backend:   str  = "auto"      # auto | library | command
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
        s.interface = str(m.get("interface") or "kkl")
        s.host      = str(m.get("host") or "")
        s.dll       = str(m.get("dll") or "")
        s.port      = str(m.get("port") or "auto")
        b = str(m.get("backend") or "auto")
        s.backend   = b if b in BACKENDS else "auto"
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
              "host": settings.host, "dll": settings.dll, "port": settings.port}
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
    if (settings.interface == "kkl" and settings.port and settings.port != "auto"
            and "{port}" not in tmpl and "--port" not in tmpl):
        argv += ["--port", settings.port]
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


def vagflasher_available() -> bool:
    """True when VAGFlasher's job layer can be imported (``pip install vagflasher``)."""
    try:
        from vagflasher.gui import jobs
        return jobs.ME7Jobs is not None
    except Exception:
        return False


def uses_library(settings: FlashSettings) -> bool:
    """Whether Save and Flash runs VAGFlasher in-process for these settings."""
    if settings.backend == "library":
        return True
    if settings.backend == "command":
        return False
    return settings.command.strip() == DEFAULT_COMMAND and vagflasher_available()


def library_jobs(settings: FlashSettings, ecu: str):
    """VAGFlasher's ME7 job object for these settings (``vagflasher.gui.jobs.ME7Jobs``)."""
    from vagflasher.gui import jobs
    conn = jobs.Connection(interface=settings.interface, port=settings.port or "auto",
                           dll=settings.dll or None, variant=ecu)
    return jobs.ME7Jobs(conn)


def kkl_ports() -> List[tuple]:
    """(device, label) of the serial ports VAGFlasher sees; empty without it."""
    try:
        from vagflasher.gui import jobs
        return [(p.device, p.label) for p in jobs.list_kkl_ports()]
    except Exception:
        return []


def preflight(settings: FlashSettings, rom: Optional[ROMImage], rom_path: Optional[str],
              checksums_ok: Optional[bool], dirty: bool,
              kwpbridge_running: bool = False) -> List[str]:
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
    if kwpbridge_running:
        problems.append("KWPBridge is running and may hold the K-line cable. "
                        "Stop KWPBridge before flashing.")
    if uses_library(settings):
        if not vagflasher_available():
            problems.append("VAGFlasher is not installed in this Python (pip install vagflasher).")
        if settings.interface not in LIBRARY_INTERFACES:
            problems.append(f"Interface {settings.interface!r} is not available in-process; "
                            f"use {' or '.join(LIBRARY_INTERFACES)}, or the command-line back end.")
        return problems
    argv = build_command(settings, rom_path or "", "me7")
    if executable(argv) is None:
        problems.append(f"Flasher not found: {argv[0]!r} is not on PATH "
                        "(install VAGFlasher or edit the command in Flasher Settings).")
    return problems
