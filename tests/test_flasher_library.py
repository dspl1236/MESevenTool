"""
Save and Flash through VAGFlasher in-process: back-end choice, KKL port,
KWPBridge contention, and the LibraryFlashDialog driven by a fake job object
that sends the same events VAGFlasher's ME7 platform does.
"""
import os
import time
from dataclasses import dataclass

import pytest

from meseventool import flasher
from meseventool.flasher import FlashSettings, build_command, preflight, uses_library
from tests.synthetic_rom import make_rom_with_checksum


# ── settings / back end ──────────────────────────────────────────────────────

class TestBackend:
    def test_auto_uses_library_only_with_default_command(self, monkeypatch):
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        assert uses_library(FlashSettings())
        assert not uses_library(FlashSettings(command="other {file}"))
        assert not uses_library(FlashSettings(backend="command"))
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: False)
        assert not uses_library(FlashSettings())
        assert uses_library(FlashSettings(backend="library"))       # then preflight says why not

    def test_round_trip_port_backend(self):
        s = FlashSettings(port="COM8", backend="library")
        back = FlashSettings.from_mapping({k: str(v) for k, v in s.to_mapping().items()})
        assert back.port == "COM8" and back.backend == "library"
        assert FlashSettings.from_mapping({"backend": "bogus"}).backend == "auto"
        assert FlashSettings().interface == "kkl" and FlashSettings().port == "auto"

    def test_kkl_port_appended_to_command(self):
        argv = build_command(FlashSettings(interface="kkl", port="COM8"), "x.bin", "me7")
        assert argv[-2:] == ["--port", "COM8"]
        assert "--port" not in build_command(FlashSettings(interface="kkl"), "x.bin", "me7")
        assert "--port" not in build_command(FlashSettings(interface="j2534", port="COM8"), "x.bin", "me7")
        argv = build_command(FlashSettings(command="f {file} --port {port}", port="COM3"), "x.bin", "me7")
        assert argv == ["f", "x.bin", "--port", "COM3"]


class TestPreflightLibrary:
    def _rom(self, tmp_path):
        rom = make_rom_with_checksum(0x100000)
        p = tmp_path / "r.bin"; rom.save(str(p))
        return rom, str(p)

    def test_clean_library(self, tmp_path, monkeypatch):
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        rom, p = self._rom(tmp_path)
        assert preflight(FlashSettings(), rom, p, True, False) == []      # no PATH check in-process

    def test_kwpbridge_blocks(self, tmp_path, monkeypatch):
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        rom, p = self._rom(tmp_path)
        probs = preflight(FlashSettings(), rom, p, True, False, kwpbridge_running=True)
        assert any("KWPBridge" in x for x in probs)

    def test_library_missing_or_wrong_interface(self, tmp_path, monkeypatch):
        rom, p = self._rom(tmp_path)
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: False)
        assert any("not installed" in x for x in preflight(FlashSettings(backend="library"), rom, p, True, False))
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        probs = preflight(FlashSettings(interface="funkbridge"), rom, p, True, False)
        assert any("funkbridge" in x for x in probs)


def test_library_jobs_connection():
    pytest.importorskip("vagflasher.gui.jobs")
    j = flasher.library_jobs(FlashSettings(interface="kkl", port="COM8"), "me711")
    assert j.conn.interface == "kkl" and j.conn.port == "COM8" and j.conn.variant == "me711"
    assert j.conn.dll is None


# ── dialog ───────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    pytest.importorskip("vagflasher.gui.jobs")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@dataclass
class _Block:
    address: int
    data: bytes


@dataclass
class _Plan:
    blocks: list


@dataclass
class _Result:
    sectors: int
    written: int
    matched: int


class FakeJobs:
    """Sends VAGFlasher's ProgressEvents for a three-sector flash."""

    def __init__(self, fail_after_commit=False, wait_for_cancel=False, hold_after_commit=False):
        self.fail_after_commit = fail_after_commit
        self.wait_for_cancel = wait_for_cancel
        self.hold_after_commit = hold_after_commit
        self.release = False
        self.flashed = False

    def prepare_flash(self, ctx, path, mode):
        assert mode == "check" and os.path.isfile(path)
        ctx.log("checksum gate: OK")
        return _Plan([_Block(0x800000 + i * 0x10000, b"\xFF" * 0x10000) for i in range(3)])

    def identify(self, ctx):
        from vagflasher.gui.jobs import IdentifyResult
        from vagflasher.platforms.me7 import ECUIdentity
        return IdentifyResult(ECUIdentity(part_number="06A906032DL"), ["Preconditions : 0x00"],
                              ["a hint"], "ECU 0x01")

    def flash(self, ctx, plan):
        from vagflasher.platforms.me7 import ME7Cancelled, ME7FlashError, ProgressEvent
        ctx.event(ProgressEvent("sector", index=1, count=3, state="matched"))
        if self.wait_for_cancel:
            for _ in range(200):
                if ctx.cancel_requested():
                    raise ME7Cancelled("Cancelled before any erase; the ECU is unchanged.")
                time.sleep(0.01)
        ctx.event(ProgressEvent("committed"))
        if self.hold_after_commit:
            for _ in range(500):
                if self.release:
                    break
                time.sleep(0.01)
        ctx.event(ProgressEvent("sector", index=2, count=3, state="erasing"))
        if self.fail_after_commit:
            raise ME7FlashError("TransferData refused (7F 36 22)")
        ctx.event(ProgressEvent("write", done=0x10000, total=0x10000))
        ctx.event(ProgressEvent("sector", index=2, count=3, state="verified"))
        ctx.event(ProgressEvent("sector", index=3, count=3, state="matched"))
        self.flashed = True
        return _Result(3, ctx.count("verified", "written"), ctx.count("matched"))


def _finish(qapp, dlg):
    assert dlg.wait(10)
    for _ in range(20):
        qapp.processEvents()
    assert not dlg.busy


@pytest.fixture
def rom_file(tmp_path):
    p = tmp_path / "tune.bin"; make_rom_with_checksum(0x100000).save(str(p))
    return str(p)


class TestLibraryDialog:
    def _dlg(self, jobs, rom_file, dry=False):
        import app.main as appmain
        return appmain.LibraryFlashDialog(None, jobs, rom_file, dry, "KKL COM8, me7")

    def test_flash_ok(self, qapp, rom_file):
        jobs = FakeJobs(); d = self._dlg(jobs, rom_file)
        d.start(); _finish(qapp, d)
        assert jobs.flashed and d.exit_code == 0 and d.outcome == "ok"
        states = [d._sectors.item(r, 3).text() for r in range(3)]
        assert states == ["matched", "verified", "matched"]
        assert "1 sector(s) written, 2 unchanged" in d.log_text()
        assert d._sectors.item(0, 1).text() == "0x800000"

    def test_dry_run_does_not_flash(self, qapp, rom_file):
        jobs = FakeJobs(); d = self._dlg(jobs, rom_file, dry=True)
        d.start(); _finish(qapp, d)
        assert not jobs.flashed and d.exit_code == 0
        assert d._sectors.rowCount() == 3 and "nothing sent to the ECU" in d.log_text()

    def test_identify_is_not_a_flash_result(self, qapp, rom_file):
        d = self._dlg(FakeJobs(), rom_file)
        d.identify(); _finish(qapp, d)
        assert d.exit_code is None
        t = d.log_text()
        assert "06A906032DL" in t and "HINT: a hint" in t and "Preconditions" in t

    def test_failure_after_erase_says_so(self, qapp, rom_file):
        d = self._dlg(FakeJobs(fail_after_commit=True), rom_file)
        d.start(); _finish(qapp, d)
        assert d.exit_code == 1
        t = d.log_text()
        assert "7F 36 22" in t and "sectors were erased" in t and "FLASH NOT CONFIRMED" in t

    def test_cancel_before_erase(self, qapp, rom_file):
        d = self._dlg(FakeJobs(wait_for_cancel=True), rom_file)
        d.start()
        time.sleep(0.05)
        d._cancel(); _finish(qapp, d)
        assert d.exit_code == 2 and "ECU is unchanged" in d.log_text()

    def test_cancel_refused_after_erase(self, qapp, rom_file):
        jobs = FakeJobs(hold_after_commit=True); d = self._dlg(jobs, rom_file)
        d.start()
        for _ in range(100):
            if d._ctx is not None and not d._ctx.cancellable:
                break
            time.sleep(0.01)
        d._cancel()
        jobs.release = True
        _finish(qapp, d)
        assert "cancel refused" in d.log_text() and d.exit_code == 0 and jobs.flashed

    def test_close_blocked_while_running(self, qapp, rom_file):
        jobs = FakeJobs(hold_after_commit=True); d = self._dlg(jobs, rom_file)
        d.start()
        d.reject()
        assert d.busy and "a job is running" in d.log_text()
        jobs.release = True
        _finish(qapp, d)


def _quiet(appmain, monkeypatch, warned=None):
    """No modal message boxes in the offscreen tests (they would block)."""
    monkeypatch.setattr(appmain.QMessageBox, "warning", staticmethod(
        lambda *a, **k: (warned.append(a[2]) if warned is not None else None) or appmain.QMessageBox.No))
    monkeypatch.setattr(appmain.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(appmain.QMessageBox, "critical", staticmethod(lambda *a, **k: None))


class TestWindowPicksLibrary:
    def test_save_and_flash_uses_library_dialog(self, qapp, monkeypatch, rom_file):
        import app.main as appmain
        _quiet(appmain, monkeypatch)
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        jobs = FakeJobs()
        monkeypatch.setattr(flasher, "library_jobs", lambda settings, ecu: jobs)
        seen = {}

        def fake_exec(dlg):
            seen["type"] = type(dlg).__name__
            dlg.start(); _finish(qapp, dlg)
            seen["code"] = dlg.exit_code
            return 0
        monkeypatch.setattr(appmain.LibraryFlashDialog, "exec_", fake_exec)
        monkeypatch.setattr(appmain.FlashDialog, "exec_", lambda self: seen.setdefault("type", "FlashDialog") and 0)
        w = appmain.MESevenWindow()
        monkeypatch.setattr(w, "_flash_settings", lambda: FlashSettings(port="COM8"))
        monkeypatch.setattr(w, "_kwpbridge_running", lambda: False)
        try:
            w._load_rom(rom_file)
            w._on_save_and_flash()
            assert seen == {"type": "LibraryFlashDialog", "code": 0} and jobs.flashed
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()

    def test_kwpbridge_running_refuses(self, qapp, monkeypatch, rom_file):
        import app.main as appmain
        warned = []
        _quiet(appmain, monkeypatch, warned)
        monkeypatch.setattr(flasher, "vagflasher_available", lambda: True)
        opened = []
        monkeypatch.setattr(appmain.LibraryFlashDialog, "exec_", lambda self: opened.append(1) or 0)
        w = appmain.MESevenWindow()
        monkeypatch.setattr(w, "_flash_settings", lambda: FlashSettings())
        monkeypatch.setattr(w, "_kwpbridge_running", lambda: True)
        try:
            w._load_rom(rom_file)
            w._on_save_and_flash()
            assert not opened and warned and "KWPBridge" in warned[-1]
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()


def test_real_vagflasher_dry_run(qapp, tmp_path):
    """VAGFlasher's real job object on a dry run: file checks and sector plan, no ECU."""
    import app.main as appmain
    pytest.importorskip("vagflasher.gui.jobs")
    p = tmp_path / "tune.bin"; make_rom_with_checksum(0x100000).save(str(p))
    jobs = flasher.library_jobs(FlashSettings(), "me7")
    d = appmain.LibraryFlashDialog(None, jobs, str(p), True, "dry run")
    d.start(); _finish(qapp, d)
    assert d.exit_code == 0, d.log_text()
    assert d._sectors.rowCount() > 0 and "nothing sent to the ECU" in d.log_text()
