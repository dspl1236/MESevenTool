"""
Save and Flash plumbing: command building, pre-flight, and the GUI hand-over
to an external flasher (a fake one here; VAGFlasher's ME7 path is not
implemented yet).
"""
import os
import sys
import pytest
from meseventool.flasher import (FlashSettings, DEFAULT_COMMAND, build_command, ecu_token,
                                 preflight, executable)
from meseventool.rom import ROMImage
from tests.synthetic_rom import make_rom_with_checksum


class TestCommand:
    def test_default_template(self):
        argv = build_command(FlashSettings(), r"C:\roms\my tune.bin", "me7")
        assert argv == ["vagflasher", "flash", "--ecu", "me7", "--interface", "j2534", r"C:\roms\my tune.bin"]

    def test_host_dll_dry_run_appended(self):
        s = FlashSettings(interface="funkbridge", host="192.168.4.1", dll=r"C:\op20\op20pt32.dll", dry_run=True)
        argv = build_command(s, "x.bin", "me711")
        assert argv[:6] == ["vagflasher", "flash", "--ecu", "me711", "--interface", "funkbridge"]
        assert "--host" in argv and argv[argv.index("--host") + 1] == "192.168.4.1"
        assert "--dll" in argv and argv[argv.index("--dll") + 1] == r"C:\op20\op20pt32.dll"
        assert argv[-1] == "--dry-run"

    def test_template_with_quoted_program_and_placeholders(self):
        s = FlashSettings(command='"C:\\Program Files\\flasher\\flash.exe" --port COM3 {file} --ecu {ecu}',
                          host="ignored-when-template-has-no-host-but-appended", extra_args=["-v"])
        argv = build_command(s, "D:\\a b\\rom.bin", "me7")
        assert argv[0] == "C:\\Program Files\\flasher\\flash.exe"
        assert argv[1:5] == ["--port", "COM3", "D:\\a b\\rom.bin", "--ecu"]
        assert argv[5] == "me7" and "--host" in argv and argv[-1] == "-v"

    def test_ecu_token(self):
        assert ecu_token("ME7.5") == "me7" and ecu_token("ME7.1") == "me7"
        assert ecu_token("ME7.1.1") == "me711" and ecu_token("") == "me7"

    def test_settings_round_trip(self):
        s = FlashSettings(command="x {file}", interface="funkbridge", host="h", dll="d", dry_run=True, extra_args=["-v", "--x"])
        m = s.to_mapping()
        assert m["extra_args"] == "-v --x" and m["dry_run"] is True
        back = FlashSettings.from_mapping({k: str(v) for k, v in m.items()})   # QSettings returns strings
        assert back == s
        assert FlashSettings.from_mapping({}) == FlashSettings()
        assert FlashSettings.from_mapping({"command": ""}).command == DEFAULT_COMMAND


class TestPreflight:
    def test_blocks(self, tmp_path):
        rom = make_rom_with_checksum(0x100000)
        p = tmp_path / "r.bin"; rom.save(str(p))
        s = FlashSettings(command="definitely-not-a-program-xyz {file}")
        probs = preflight(s, rom, str(p), checksums_ok=False, dirty=True)
        assert any("Checksums" in x for x in probs)
        assert any("unsaved" in x for x in probs)
        assert any("not found" in x for x in probs)
        assert not any("full ME7" in x for x in probs)
        small = ROMImage(data=bytearray(0x80000))
        assert any("512 KB" in x for x in preflight(s, small, str(p), True, False))
        assert preflight(s, None, None, None, False) == ["No ROM loaded."]

    def test_clean(self, tmp_path):
        rom = make_rom_with_checksum(0x100000)
        p = tmp_path / "r.bin"; rom.save(str(p))
        s = FlashSettings(command=f'"{sys.executable}" -c pass {{file}}')
        assert preflight(s, rom, str(p), True, False) == []
        assert executable(build_command(s, str(p), "me7")) == sys.executable


# ── GUI hand-over ────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


FAKE = '''import sys, time
print("FAKE FLASHER argv:", sys.argv[1:])
sys.stdout.flush()
sys.exit(0 if "--fail" not in sys.argv else 3)
'''


class TestSaveAndFlash:
    def _window(self, appmain, monkeypatch, settings):
        monkeypatch.setattr(appmain.QMessageBox, "warning", staticmethod(lambda *a, **k: appmain.QMessageBox.No))
        monkeypatch.setattr(appmain.QMessageBox, "information", staticmethod(lambda *a, **k: None))
        monkeypatch.setattr(appmain.QMessageBox, "critical", staticmethod(lambda *a, **k: None))
        w = appmain.MESevenWindow()
        monkeypatch.setattr(w, "_flash_settings", lambda: settings)
        return w

    def test_hand_over_runs_the_command(self, qapp, monkeypatch, tmp_path):
        import app.main as appmain
        script = tmp_path / "fake_flasher.py"; script.write_text(FAKE)
        rom_path = tmp_path / "tune.bin"; make_rom_with_checksum(0x100000).save(str(rom_path))
        settings = FlashSettings(command=f'"{sys.executable}" "{script}" flash --ecu {{ecu}} --interface {{interface}} {{file}}',
                                 interface="j2534", dry_run=True)
        w = self._window(appmain, monkeypatch, settings)
        try:
            w._load_rom(str(rom_path))
            seen = {}
            def fake_exec(dlg):
                dlg.start()
                assert dlg._proc.waitForFinished(20000)
                seen["log"] = dlg.log_text(); seen["code"] = dlg.exit_code; seen["argv"] = dlg.argv
                return 0
            monkeypatch.setattr(appmain.FlashDialog, "exec_", fake_exec)
            w._on_save_and_flash()
            assert "FAKE FLASHER argv" in seen["log"], seen
            assert seen["code"] == 0
            assert str(rom_path) in seen["log"] and "'--dry-run'" in seen["log"]
            assert seen["argv"][-1] == "--dry-run" and "me7" in seen["argv"]
            assert "exit code 0" in seen["log"].lower() or "finished" in seen["log"].lower()
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()

    def test_failure_is_reported(self, qapp, monkeypatch, tmp_path):
        import app.main as appmain
        script = tmp_path / "fake_flasher.py"; script.write_text(FAKE)
        rom_path = tmp_path / "tune.bin"; make_rom_with_checksum(0x100000).save(str(rom_path))
        settings = FlashSettings(command=f'"{sys.executable}" "{script}" {{file}} --fail')
        w = self._window(appmain, monkeypatch, settings)
        try:
            w._load_rom(str(rom_path))
            seen = {}
            def fake_exec(dlg):
                dlg.start(); dlg._proc.waitForFinished(20000)
                seen["code"] = dlg.exit_code; seen["log"] = dlg.log_text(); return 0
            monkeypatch.setattr(appmain.FlashDialog, "exec_", fake_exec)
            w._on_save_and_flash()
            assert seen["code"] == 3 and "3" in seen["log"]
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()

    def test_bad_checksums_refused(self, qapp, monkeypatch, tmp_path):
        import app.main as appmain
        rom = make_rom_with_checksum(0x100000)
        rom.data[0x20000] ^= 0xFF                       # break the main checksum
        rom_path = tmp_path / "bad.bin"; rom.save(str(rom_path))
        settings = FlashSettings(command=f'"{sys.executable}" -c pass {{file}}')
        w = self._window(appmain, monkeypatch, settings)
        warned = []
        monkeypatch.setattr(appmain.QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2]) or appmain.QMessageBox.No))
        opened = []
        monkeypatch.setattr(appmain.FlashDialog, "exec_", lambda self: opened.append(1) or 0)
        try:
            w._load_rom(str(rom_path))
            w._on_save_and_flash()
            assert not opened and warned and "Checksums" in warned[-1]
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()

    def test_unsaved_changes_saved_first(self, qapp, monkeypatch, tmp_path):
        import app.main as appmain
        script = tmp_path / "fake_flasher.py"; script.write_text(FAKE)
        rom_path = tmp_path / "tune.bin"; make_rom_with_checksum(0x100000).save(str(rom_path))
        settings = FlashSettings(command=f'"{sys.executable}" "{script}" {{file}}')
        w = self._window(appmain, monkeypatch, settings)
        try:
            w._load_rom(str(rom_path))
            w._rom.write(0x30000, b"\x12")             # an edit, then a checksum fix
            w._dirty = True
            w._on_fix_checksums()
            before = rom_path.read_bytes()
            seen = {}
            def fake_exec(dlg):
                dlg.start(); dlg._proc.waitForFinished(20000); seen["code"] = dlg.exit_code; return 0
            monkeypatch.setattr(appmain.FlashDialog, "exec_", fake_exec)
            w._on_save_and_flash()
            assert seen.get("code") == 0
            assert not w._dirty and rom_path.read_bytes() != before          # saved before the hand-over
            assert rom_path.read_bytes()[0x30000] == 0x12
        finally:
            w._dirty = False; w.close(); w.deleteLater(); qapp.processEvents()
