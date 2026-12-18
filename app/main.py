"""
MESevenTool — Bosch ME7.x ROM Editor
app/main.py

Qt GUI with three panels:
  ROM Info    — ECU identification, checksum status, DPP values
  Patches     — Click-box toggleable patches (PatchDef + ScalarPatchDef)
  Maps        — Calibration map viewer/editor (KFZW, MLHFM, LDRXN, etc.)

Usage:
    python -m app.main
    python -m app.main path/to/rom.bin
"""

from __future__ import annotations

import sys
import os
from pathlib import Path

try:
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QPushButton, QFileDialog, QTabWidget, QScrollArea,
        QGroupBox, QCheckBox, QDoubleSpinBox, QFrame,
        QTableWidget, QTableWidgetItem, QHeaderView, QStatusBar,
        QTextEdit, QGridLayout, QMessageBox, QAction,
        QDialogButtonBox, QDialog, QPlainTextEdit, QLineEdit, QComboBox,
        QProgressBar,
    )
    from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QProcess, QSettings, QObject
    from PyQt5.QtGui import QColor
    _HAS_QT = True
except ImportError:
    _HAS_QT = False

from meseventool.rom import ROMImage
from meseventool.needle import Searcher
from meseventool.dpp import DPPExtractor, DPPValues
from meseventool.checksum import ChecksumManager
from meseventool.ecu_id import identify
from meseventool.patches import (
    ALL_PATCHES, ALL_SCALAR_PATCHES, detect_all,
    PatchDef, ScalarPatchDef, PatchState, PatchCategory,
)
from meseventool.profiles import detect_rom_profile
from meseventool.presets import ALL_PRESETS, PlanAction
from meseventool import flasher as _flasher
from meseventool.known_roms import lookup_rom, is_known_stock
from meseventool import __version__


# ── Colour palette ─────────────────────────────────────────────────────────────
C_BG      = "#0d0d0f"
C_BG2     = "#141417"
C_BG3     = "#1c1c20"
C_BORDER  = "#2a2a30"
C_FG      = "#e2e2e8"
C_DIM     = "#6b6b78"
C_AMBER   = "#ffaa00"
C_GREEN   = "#3ddc84"
C_RED     = "#ff5252"
C_BLUE    = "#4db8ff"
C_PURPLE  = "#aa66ff"

_BASE_STYLE = f"""
    QMainWindow, QDialog  {{ background:{C_BG}; color:{C_FG}; }}
    QWidget               {{ background:{C_BG}; color:{C_FG};
                             font-family: Consolas, 'Courier New', monospace;
                             font-size: 12px; }}
    QTabWidget::pane      {{ border:1px solid {C_BORDER}; background:{C_BG2}; }}
    QTabBar::tab          {{ background:{C_BG3}; color:{C_DIM};
                             padding:6px 14px; border:1px solid {C_BORDER};
                             border-bottom:none; }}
    QTabBar::tab:selected {{ background:{C_BG2}; color:{C_FG}; }}
    QGroupBox             {{ border:1px solid {C_BORDER}; border-radius:3px;
                             margin-top:8px; padding-top:8px;
                             color:{C_DIM}; font-size:10px;
                             letter-spacing:1px; text-transform:uppercase; }}
    QGroupBox::title      {{ subcontrol-origin:margin; left:8px; top:0; }}
    QPushButton           {{ background:{C_BG3}; color:{C_FG};
                             border:1px solid {C_BORDER}; border-radius:3px;
                             padding:5px 14px; }}
    QPushButton:hover     {{ border-color:{C_BLUE}; color:{C_BLUE}; }}
    QPushButton:disabled  {{ color:{C_DIM}; border-color:{C_BORDER}; }}
    QLabel                {{ color:{C_FG}; background:transparent; }}
    QCheckBox             {{ color:{C_FG}; spacing:6px; }}
    QCheckBox::indicator  {{ width:14px; height:14px; }}
    QCheckBox::indicator:unchecked {{ border:1px solid {C_BORDER};
                                      background:{C_BG3}; border-radius:2px; }}
    QCheckBox::indicator:checked   {{ background:{C_GREEN}; border:1px solid {C_GREEN};
                                      border-radius:2px; }}
    QScrollArea           {{ border:none; background:{C_BG}; }}
    QScrollBar:vertical   {{ background:{C_BG}; width:6px; }}
    QScrollBar::handle:vertical {{ background:{C_BORDER}; border-radius:3px; }}
    QTextEdit             {{ background:{C_BG2}; color:{C_FG};
                             border:1px solid {C_BORDER}; }}
    QTableWidget          {{ background:{C_BG2}; color:{C_FG};
                             gridline-color:{C_BORDER}; border:1px solid {C_BORDER};
                             selection-background-color:#1a1e2a; }}
    QHeaderView::section  {{ background:{C_BG3}; color:{C_DIM};
                             border:none; border-bottom:1px solid {C_BORDER};
                             padding:4px 8px; font-size:10px;
                             letter-spacing:1px; text-transform:uppercase; }}
    QStatusBar            {{ background:{C_BG3}; color:{C_DIM};
                             border-top:1px solid {C_BORDER};
                             font-size:10px; padding:2px 8px; }}
    QSpinBox, QDoubleSpinBox {{ background:{C_BG3}; color:{C_FG};
                                border:1px solid {C_BORDER}; padding:3px; }}
    QSplitter::handle     {{ background:{C_BORDER}; }}
"""


def btn_style(colour: str) -> str:
    return (f"QPushButton {{ background:{C_BG3}; color:{colour}; "
            f"border:1px solid {colour}44; border-radius:3px; padding:5px 14px; }}"
            f"QPushButton:hover {{ background:{colour}22; }}"
            f"QPushButton:disabled {{ color:{C_DIM}; border-color:{C_BORDER}; }}")


# ── ROM Info panel ─────────────────────────────────────────────────────────────

class ROMInfoWidget(QWidget):
    """Shows ECU ID strings, checksum status, DPP values, profile."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Banner
        banner_frame = QFrame()
        banner_frame.setStyleSheet(
            f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")
        b_lay = QHBoxLayout(banner_frame)
        b_lay.setContentsMargins(12, 8, 12, 8)
        self._lbl_pn = QLabel("No ROM loaded")
        self._lbl_pn.setStyleSheet(f"color:{C_BLUE}; font-size:14px; font-weight:bold;")
        b_lay.addWidget(self._lbl_pn)
        b_lay.addStretch()
        self._lbl_profile = QLabel("")
        self._lbl_profile.setStyleSheet(f"color:{C_DIM}; font-size:11px;")
        b_lay.addWidget(self._lbl_profile)
        root.addWidget(banner_frame)

        # Two-column grid: ECU fields + checksum status
        grid_w = QWidget()
        grid    = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        self._fields: dict[str, QLabel] = {}
        left_rows = [
            ("VAG PN",    "_f_pn"),
            ("Bosch HW",  "_f_bosch"),
            ("Engine",    "_f_engine"),
            ("ROM size",  "_f_size"),
            ("ECU HW",    "_f_hw"),
            ("Profile",   "_f_prof"),
        ]
        right_rows = [
            ("Main cksum",  "_f_cksum_main"),
            ("Multipoint",  "_f_cksum_multi"),
            ("Main CRC32",  "_f_cksum_crc"),
            ("CW layout",   "_f_cw_layout"),
            ("DPP0",        "_f_dpp0"),
            ("DPP1",        "_f_dpp1"),
            ("DPP2",        "_f_dpp2"),
            ("DPP3",        "_f_dpp3"),
        ]
        for row, (label, attr) in enumerate(left_rows):
            lbl = QLabel(f"{label}:")
            lbl.setStyleSheet(f"color:{C_DIM}; font-size:10px;")
            val = QLabel("—")
            val.setStyleSheet(f"color:{C_FG};")
            grid.addWidget(lbl, row, 0)
            grid.addWidget(val, row, 1)
            setattr(self, attr, val)

        for row, (label, attr) in enumerate(right_rows):
            lbl = QLabel(f"{label}:")
            lbl.setStyleSheet(f"color:{C_DIM}; font-size:10px;")
            val = QLabel("—")
            val.setStyleSheet(f"color:{C_FG};")
            grid.addWidget(lbl, row, 2, Qt.AlignRight)
            grid.addWidget(val, row, 3)
            setattr(self, attr, val)

        root.addWidget(grid_w)

        # EPK / EROTAN
        epk_box = QGroupBox("ECU Description (EROTAN / EPK)")
        epk_lay = QVBoxLayout(epk_box)
        self._txt_epk = QTextEdit()
        self._txt_epk.setReadOnly(True)
        self._txt_epk.setMaximumHeight(80)
        epk_lay.addWidget(self._txt_epk)
        root.addWidget(epk_box)

        # Validation status banner
        self._lbl_validation = QLabel()
        self._lbl_validation.setWordWrap(True)
        self._lbl_validation.setStyleSheet(
            f"color:{C_AMBER}; font-size:10px; padding:6px 8px; "
            f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")
        self._lbl_validation.setText(
            "⚠  No ROM loaded — map offsets are PROVISIONAL until validated against a real .bin.  "
            "Do not write to any ECU until needle hits have been confirmed.")
        root.addWidget(self._lbl_validation)

        root.addStretch()

    def update(self, rom: ROMImage, ident, dpp: DPPValues,
               cksum_result, profile):
        self._lbl_pn.setText(ident.display_name or "Unknown ECU")
        self._lbl_profile.setText(profile.name if profile else "")

        self._f_pn.setText(ident.vmecuhn or "—")
        self._f_bosch.setText(ident.ssecuhn or "—")
        self._f_engine.setText(ident.engine_code or "—")
        self._f_size.setText(f"{rom.size_kb} KB")
        self._f_hw.setText(profile.ecu_hw if profile else "—")
        self._f_prof.setText(profile.name if profile else "Unknown")

        # Checksum layers.  A layer whose needles are missing is "not
        # verified" (red) unless it is legitimately absent on this ROM.
        def show_layer(label: QLabel, layer, absent_ok: bool):
            if layer.found:
                ok = layer.all_ok
                label.setText("✓ OK" if ok else "✗ BAD")
                label.setStyleSheet(
                    f"color:{'#3ddc84' if ok else '#ff5252'}; font-weight:bold;")
            elif absent_ok and not getattr(layer, "note", ""):
                label.setText("not present")
                label.setStyleSheet(f"color:{C_DIM};")
            else:
                label.setText("✗ not verified")
                label.setStyleSheet("color:#ff5252;")

        show_layer(self._f_cksum_main,  cksum_result.main,  absent_ok=False)
        show_layer(self._f_cksum_multi, cksum_result.multi, absent_ok=True)
        show_layer(self._f_cksum_crc,   cksum_result.crc,   absent_ok=True)

        # Codeword block layout (per software build). Unknown means every
        # codeword patch is withheld for this ROM.
        layout = getattr(profile, "codeword_layout", None) if profile else None
        if layout:
            self._f_cw_layout.setText(layout)
            self._f_cw_layout.setStyleSheet(f"color:{C_FG};")
            self._f_cw_layout.setToolTip(
                "Emissions codeword block layout for this software build "
                "(see docs/me7_stable_codeword_block.md).")
        else:
            self._f_cw_layout.setText("unknown — codeword patches withheld")
            self._f_cw_layout.setStyleSheet(f"color:{C_AMBER};")
            self._f_cw_layout.setToolTip(
                "This software build's codeword layout has not been verified "
                "against a definition, so CD*/CW* patches are not offered.")

        # DPP
        for attr, val in [("_f_dpp0", dpp.dpp0), ("_f_dpp1", dpp.dpp1),
                           ("_f_dpp2", dpp.dpp2), ("_f_dpp3", dpp.dpp3)]:
            lbl = getattr(self, attr)
            lbl.setText(f"0x{val:04X}" if dpp.found else "—")

        # Description
        desc_parts = [s for s in [ident.erotan, ident.epk] if s]
        self._txt_epk.setPlainText("\n".join(desc_parts) if desc_parts else "(none)")

        # Known ROM stock check
        import zlib
        crc = zlib.crc32(rom.data) & 0xFFFFFFFF
        known = lookup_rom(crc)
        if known:
            self._lbl_profile.setText(
                f"{profile.name if profile else ''}  ·  "
                f"<span style='color:#3ddc84'>✓ KNOWN STOCK</span>  ·  "
                f"{known.label}"
            )
        elif profile:
            self._lbl_profile.setText(profile.name)

        # Validation status
        if profile:
            maps = profile.make_maps(xdf_pn=ident.vmecuhn or None, rom_size=rom.size)
            n_confirmed   = sum(1 for m in maps if m.confidence == "CONFIRMED")
            n_provisional = sum(1 for m in maps if m.confidence == "PROVISIONAL")
            n_unconfirmed = sum(1 for m in maps if m.confidence == "UNCONFIRMED")
            total = len(maps)
            if n_confirmed == total and total > 0:
                self._lbl_validation.setText(
                    f"✓  All {total} maps have CONFIRMED offsets for this part number.")
                self._lbl_validation.setStyleSheet(
                    f"color:#3ddc84; font-size:10px; padding:6px 8px; "
                    f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")
            elif total == 0 and rom.size != 0x100000:
                self._lbl_validation.setText(
                    f"⚠  No map definitions for this {rom.size_kb} KB build.  "
                    "The fallback map offsets are 1 MB layouts and a "
                    f"{rom.size_kb} KB file is a different firmware build, so they "
                    "are withheld rather than shown with wrong addresses.")
                self._lbl_validation.setStyleSheet(
                    f"color:{C_AMBER}; font-size:10px; padding:6px 8px; "
                    f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")
            elif n_confirmed > 0:
                self._lbl_validation.setText(
                    f"⚠  {n_confirmed}/{total} maps CONFIRMED · "
                    f"{n_provisional} PROVISIONAL · {n_unconfirmed} UNCONFIRMED  — "
                    "verify needle hits before writing.")
                self._lbl_validation.setStyleSheet(
                    f"color:{C_AMBER}; font-size:10px; padding:6px 8px; "
                    f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")
            else:
                self._lbl_validation.setText(
                    "⚠  Map offsets PROVISIONAL/UNCONFIRMED for this variant — "
                    "do not write to ECU until needle hits are confirmed against a real .bin.")
                self._lbl_validation.setStyleSheet(
                    f"color:{C_AMBER}; font-size:10px; padding:6px 8px; "
                    f"background:{C_BG2}; border:1px solid {C_BORDER}; border-radius:3px;")


# ── Patches panel ─────────────────────────────────────────────────────────────

class PatchesWidget(QWidget):
    """
    Click-box patch panel — one checkbox per PatchDef, grouped by category.
    Scalar patches show a numeric spinner instead.

    Signals are emitted on any change; the main window handles
    apply/revert and triggers checksum correction + save.
    """

    patch_toggled = pyqtSignal(object, bool)   # (PatchDef, apply=True/False)
    scalar_changed = pyqtSignal(object, float)  # (ScalarPatchDef, new_value)
    preset_requested = pyqtSignal(object)       # (Preset) — main window plans/applies

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rom: ROMImage | None = None
        self._searcher: Searcher | None = None
        self._profile = None
        self._checks: dict[str, QCheckBox] = {}
        self._spinners: dict[str, QDoubleSpinBox] = {}
        self._status_labels: dict[str, QLabel] = {}
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # Scrollable content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self._content_lay = QVBoxLayout(content)
        self._content_lay.setContentsMargins(16, 12, 16, 12)
        self._content_lay.setSpacing(10)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        # Placeholder — real content populated in load_rom()
        self._placeholder = QLabel(
            "Load a ROM to detect available patches.\n\n"
            "Patches are discovered by C167 machine-code needle search\n"
            "and work across all ME7.x variants without hardcoded offsets.")
        self._placeholder.setStyleSheet(
            f"color:{C_DIM}; font-size:12px; padding:40px;")
        self._placeholder.setAlignment(Qt.AlignCenter)
        self._content_lay.addWidget(self._placeholder)
        self._content_lay.addStretch()

    def load_rom(self, rom: ROMImage, searcher: Searcher, profile=None):
        self._rom      = rom
        self._searcher = searcher
        self._profile  = profile
        self._checks.clear()
        self._spinners.clear()
        self._status_labels.clear()

        # Clear existing widgets
        while self._content_lay.count():
            item = self._content_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Presets: one button per bundle; the main window shows the plan
        # before anything is written.
        if ALL_PRESETS and not (profile is not None and getattr(profile, "unknown", False)):
            pbox = QGroupBox("Presets")
            pbox_lay = QVBoxLayout(pbox)
            pbox_lay.setSpacing(4)
            for preset in ALL_PRESETS:
                row = QWidget()
                row_lay = QHBoxLayout(row)
                row_lay.setContentsMargins(4, 2, 4, 2)
                btn = QPushButton(preset.name)
                btn.setStyleSheet(btn_style(C_AMBER))
                btn.setToolTip(preset.description + "\n\n" +
                               "\n".join("• " + c for c in preset.caveats))
                btn.clicked.connect(lambda _, pr=preset: self.preset_requested.emit(pr))
                lbl = QLabel(preset.description)
                lbl.setWordWrap(True)
                lbl.setStyleSheet(f"color:{C_DIM}; font-size:10px;")
                row_lay.addWidget(btn)
                row_lay.addWidget(lbl, 1)
                pbox_lay.addWidget(row)
            self._content_lay.addWidget(pbox)

        # Run detection — pass profile for NOT_APPLICABLE filtering
        results = detect_all(rom, searcher, profile)
        result_map = {r.patch.name: r for r in results}

        # Group PatchDef by category — only include applicable+found patches
        categories: dict[str, list] = {}
        for patch in ALL_PATCHES:
            # Skip patches not applicable to this profile
            if self._profile and not self._profile.patch_applies(patch):
                continue
            result = result_map.get(patch.name)
            state = result.state if result else PatchState.MISSING
            # Skip patches whose needle wasn't found in this ROM
            if state in (PatchState.MISSING, PatchState.NOT_APPLICABLE):
                continue
            cat = patch.category.value if isinstance(patch.category, PatchCategory) else str(patch.category)
            categories.setdefault(cat, []).append(('toggle', patch, result))

        for scalar in ALL_SCALAR_PATCHES:
            if self._profile and not self._profile.patch_applies(scalar):
                continue
            current = scalar.read(rom, searcher, profile=self._profile)
            if current is None:
                continue  # needle not found — hide
            cat = scalar.category.value if isinstance(scalar.category, PatchCategory) else str(scalar.category)
            categories.setdefault(cat, []).append(('scalar', scalar, current))

        if not categories:
            no_patches = QLabel(
                "No applicable patches found for this ROM variant.\n\n"
                "This ECU's firmware may not have any supported patch sites,\n"
                "or the profile detection didn't match a known platform.")
            no_patches.setStyleSheet(f"color:{C_DIM}; font-size:12px; padding:40px;")
            no_patches.setAlignment(Qt.AlignCenter)
            self._content_lay.addWidget(no_patches)
            self._content_lay.addStretch()
            return

        for cat_name, items in sorted(categories.items()):
            box = QGroupBox(cat_name)
            box_lay = QVBoxLayout(box)
            box_lay.setSpacing(4)

            for entry in items:
                row = QWidget()
                row_lay = QHBoxLayout(row)
                row_lay.setContentsMargins(4, 2, 4, 2)
                row_lay.setSpacing(8)

                if entry[0] == 'toggle':
                    _, patch, result = entry
                    state = result.state

                    cb = QCheckBox(patch.name)
                    cb.setChecked(state == PatchState.PATCHED)
                    cb.setToolTip(
                        f"{patch.description}\n\n"
                        f"Confidence: {patch.confidence}\n"
                        f"Category: {cat_name}"
                        + (f"\n\n⚠ {patch.warning}" if patch.warning else ""))

                    state_lbl = QLabel(self._state_text(state))
                    state_lbl.setStyleSheet(f"color:{self._state_colour(state)}; font-size:10px;")
                    state_lbl.setFixedWidth(70)

                    conf_lbl = QLabel(patch.confidence)
                    conf_lbl.setStyleSheet(
                        f"color:{self._conf_colour(patch.confidence)}; font-size:9px;")
                    conf_lbl.setFixedWidth(90)

                    cb.toggled.connect(lambda checked, p=patch: self.patch_toggled.emit(p, checked))
                    self._checks[patch.name]        = cb
                    self._status_labels[patch.name] = state_lbl

                    row_lay.addWidget(cb, 1)
                    row_lay.addWidget(conf_lbl)
                    row_lay.addWidget(state_lbl)

                else:  # scalar
                    _, patch, current = entry
                    lbl = QLabel(f"{patch.name}:")
                    lbl.setFixedWidth(180)
                    lbl.setToolTip(
                        f"{patch.description}\n\n"
                        f"Range: {patch.min_val}–{patch.max_val} {patch.unit}\n"
                        f"Confidence: {patch.confidence}")

                    spin = QDoubleSpinBox()
                    spin.setRange(patch.min_val, patch.max_val)
                    spin.setSuffix(f"  {patch.unit}")
                    spin.setDecimals(0 if patch.scale >= 1.0 else 1)
                    spin.setSingleStep(max(1.0, patch.scale * 50))
                    spin.setValue(current)

                    apply_btn = QPushButton("Apply")
                    apply_btn.setFixedWidth(60)
                    apply_btn.setStyleSheet(btn_style(C_AMBER))
                    apply_btn.clicked.connect(
                        lambda _, p=patch, sp=spin: self.scalar_changed.emit(p, sp.value()))

                    self._spinners[patch.name] = spin

                    row_lay.addWidget(lbl)
                    row_lay.addWidget(spin, 1)
                    row_lay.addWidget(apply_btn)

                box_lay.addWidget(row)

            self._content_lay.addWidget(box)

        self._content_lay.addStretch()

    def refresh_states(self):
        """Re-run detection and update checkbox states and scalar spinners
        from the ROM without rebuilding the UI."""
        if not self._rom or not self._searcher:
            return
        results = detect_all(self._rom, self._searcher, self._profile)
        for r in results:
            cb  = self._checks.get(r.patch.name)
            lbl = self._status_labels.get(r.patch.name)
            if cb:
                cb.blockSignals(True)
                cb.setChecked(r.state == PatchState.PATCHED)
                cb.setEnabled(r.state != PatchState.MISSING)
                cb.blockSignals(False)
            if lbl:
                lbl.setText(self._state_text(r.state))
                lbl.setStyleSheet(f"color:{self._state_colour(r.state)}; font-size:10px;")
        # Scalars: show the value actually in the ROM (review E5)
        for scalar in ALL_SCALAR_PATCHES:
            spin = self._spinners.get(scalar.name)
            if spin is None:
                continue
            current = scalar.read(self._rom, self._searcher, profile=self._profile)
            spin.blockSignals(True)
            if current is None:
                spin.setEnabled(False)
            else:
                spin.setEnabled(True)
                spin.setValue(current)
            spin.blockSignals(False)

    @staticmethod
    def _state_text(state: PatchState) -> str:
        return {
            PatchState.STOCK:          "stock",
            PatchState.PATCHED:        "✓ patched",
            PatchState.UNKNOWN:        "modified",
            PatchState.MISSING:        "not found",
            PatchState.NOT_APPLICABLE: "N/A",
        }.get(state, "?")

    @staticmethod
    def _state_colour(state: PatchState) -> str:
        return {
            PatchState.STOCK:          C_DIM,
            PatchState.PATCHED:        C_GREEN,
            PatchState.UNKNOWN:        C_AMBER,
            PatchState.MISSING:        C_DIM,
            PatchState.NOT_APPLICABLE: C_DIM,
        }.get(state, C_DIM)

    @staticmethod
    def _conf_colour(conf: str) -> str:
        return {
            "CONFIRMED":    C_GREEN,
            "PROVISIONAL":  C_AMBER,
            "UNCONFIRMED":  C_RED,
        }.get(conf, C_DIM)


# ── Maps panel ────────────────────────────────────────────────────────────────

class MapsWidget(QWidget):
    """Calibration map viewer/editor with stock diff highlighting."""

    map_written = pyqtSignal(str)   # emits map name when cells written to ROM

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rom:        ROMImage | None = None
        self._maps:       list = []
        self._cur_idx:    int  = -1
        self._stock_data: dict = {}   # map_name → List[List[float]] from stock ROM
        self._diff_mode:  bool = False
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # ── Map selector bar ──────────────────────────────────────────────────
        bar = QWidget()
        bar.setStyleSheet(f"background:{C_BG2}; border-bottom:1px solid {C_BORDER};")
        bar.setFixedHeight(40)
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(12, 0, 12, 0)
        bar_lay.setSpacing(6)
        bar_lay.addWidget(QLabel("Map:"))
        self._btn_group_w   = QWidget()
        self._btn_group_lay = QHBoxLayout(self._btn_group_w)
        self._btn_group_lay.setContentsMargins(0, 0, 0, 0)
        self._btn_group_lay.setSpacing(4)
        bar_lay.addWidget(self._btn_group_w)
        bar_lay.addStretch()

        # Diff mode toggle
        self._btn_diff = QPushButton("Diff: OFF")
        self._btn_diff.setCheckable(True)
        self._btn_diff.setStyleSheet(btn_style(C_DIM))
        self._btn_diff.setToolTip(
            "Toggle stock diff highlighting.\n"
            "Cells changed from stock baseline are highlighted in magenta.\n"
            "Requires a stock baseline to be loaded (auto-loaded for known stock ROMs).")
        self._btn_diff.clicked.connect(self._on_diff_toggle)
        bar_lay.addWidget(self._btn_diff)

        # Load baseline button
        self._btn_baseline = QPushButton("Load Baseline…")
        self._btn_baseline.setStyleSheet(btn_style(C_PURPLE))
        self._btn_baseline.setToolTip(
            "Load a known stock ROM as the diff baseline.\n"
            "Cells in the current ROM that differ from the baseline\n"
            "will be highlighted when Diff mode is ON.")
        self._btn_baseline.clicked.connect(self._on_load_baseline)
        bar_lay.addWidget(self._btn_baseline)

        self._btn_write = QPushButton("Write to ROM")
        self._btn_write.setStyleSheet(btn_style(C_AMBER))
        self._btn_write.setEnabled(False)
        self._btn_write.setToolTip(
            "Encode edited cell values and write them into the ROM buffer.\n"
            "Fix Checksums and Save to make the change permanent.")
        self._btn_write.clicked.connect(self._on_write_map)
        bar_lay.addWidget(self._btn_write)
        root.addWidget(bar)

        # ── Table ─────────────────────────────────────────────────────────────
        self._table = QTableWidget(0, 0)
        self._table.setEditTriggers(QTableWidget.DoubleClicked |
                                    QTableWidget.SelectedClicked)
        self._table.setSelectionBehavior(QTableWidget.SelectItems)
        self._table.itemChanged.connect(self._on_cell_changed)
        root.addWidget(self._table, 1)

        # ── Info bar ──────────────────────────────────────────────────────────
        info_bar = QWidget()
        info_bar.setStyleSheet(
            f"background:{C_BG3}; border-top:1px solid {C_BORDER};")
        info_bar.setFixedHeight(28)
        ib_lay = QHBoxLayout(info_bar)
        ib_lay.setContentsMargins(12, 0, 12, 0)
        self._lbl_map_info = QLabel("Load a ROM to view calibration maps")
        self._lbl_map_info.setStyleSheet(f"color:{C_DIM}; font-size:10px;")
        ib_lay.addWidget(self._lbl_map_info)
        self._lbl_dirty = QLabel("")
        self._lbl_dirty.setStyleSheet(f"color:{C_AMBER}; font-size:10px;")
        ib_lay.addWidget(self._lbl_dirty)
        root.addWidget(info_bar)

        self._map_buttons: list[QPushButton] = []
        self._pending_edits: dict[tuple, float] = {}  # (row,col) → new value

    def set_stock_baseline(self, rom: ROMImage, maps: list):
        """Snapshot map data from a stock ROM as the diff baseline."""
        self._stock_data.clear()
        for m in maps:
            data = m.read(rom)
            self._current_data = data
            if data:
                self._stock_data[m.name] = data
        changed = len(self._stock_data)
        if changed:
            self._btn_diff.setStyleSheet(btn_style(C_PURPLE))
            self._btn_diff.setToolTip(
                f"Diff baseline set ({changed} maps).\n"
                "Magenta cells = changed from stock.")
        if self._cur_idx >= 0:
            self._show_map(self._cur_idx)

    def _on_diff_toggle(self, checked: bool):
        self._diff_mode = checked
        self._btn_diff.setText("Diff: ON" if checked else "Diff: OFF")
        self._btn_diff.setStyleSheet(
            btn_style(C_PURPLE) if checked else btn_style(C_DIM))
        if self._cur_idx >= 0:
            self._show_map(self._cur_idx)

    def _on_load_baseline(self):
        if not _HAS_QT:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Stock Baseline ROM", "",
            "ROM files (*.bin *.ori *.org *.orig *.BIN *.ORI)")
        if not path:
            return
        try:
            baseline_rom = ROMImage.load(path)
            from meseventool.profiles import detect_profile
            from meseventool.ecu_id import identify
            from meseventool.dpp import extract_dpp
            ecu  = identify(baseline_rom)
            dpp  = extract_dpp(baseline_rom)
            prof = detect_profile(ecu, dpp)
            maps = prof.make_maps(ecu.vmecuhn or None, rom_size=baseline_rom.size)
            self.set_stock_baseline(baseline_rom, maps)
            # Auto-enable diff mode
            self._diff_mode = True
            self._btn_diff.setChecked(True)
            self._btn_diff.setText("Diff: ON")
            self._btn_diff.setStyleSheet(btn_style(C_PURPLE))
        except Exception as exc:
            QMessageBox.warning(self, "Baseline Error",
                                f"Could not load baseline:\n{exc}")

    def load_rom(self, rom: ROMImage, searcher: Searcher, maps: list):
        self._rom      = rom
        self._maps     = maps
        self._cur_idx  = -1
        self._pending_edits.clear()

        while self._btn_group_lay.count():
            item = self._btn_group_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._map_buttons.clear()

        for i, m in enumerate(maps):
            btn = QPushButton(m.name)
            btn.setCheckable(True)
            btn.setStyleSheet(btn_style(C_BLUE))
            btn.setToolTip(f"{m.description}\n\nConfidence: {m.confidence}")
            btn.clicked.connect(lambda _, idx=i: self._show_map(idx))
            self._map_buttons.append(btn)
            self._btn_group_lay.addWidget(btn)

        if maps:
            self._show_map(0)

    def _show_map(self, idx: int):
        if not self._maps or idx >= len(self._maps):
            return

        self._cur_idx = idx
        self._pending_edits.clear()
        self._lbl_dirty.setText("")
        self._btn_write.setEnabled(False)

        for i, btn in enumerate(self._map_buttons):
            btn.setChecked(i == idx)

        m   = self._maps[idx]
        rom = self._rom

        if m.data_addr == 0:
            self._table.blockSignals(True)
            self._table.setRowCount(1)
            self._table.setColumnCount(1)
            item = QTableWidgetItem(
                f"Address not yet located for {m.name}\n\n"
                "Drop a real ROM — needle search will resolve the offset.")
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self._table.setItem(0, 0, item)
            self._table.blockSignals(False)
            self._lbl_map_info.setText(
                f"{m.name}  ·  {m.description}  ·  addr: pending ROM")
            return

        data = m.read(rom)
        if not data:
            self._table.blockSignals(True)
            self._table.setRowCount(1)
            self._table.setColumnCount(1)
            self._table.setItem(0, 0, QTableWidgetItem("No data"))
            self._table.blockSignals(False)
            return

        rows = len(data)
        cols = len(data[0]) if data else 0

        # Compute range for heatmap normalisation
        flat = [v for row in data for v in row]
        lo, hi = min(flat), max(flat)
        span = max(hi - lo, 1e-6)

        # Stock baseline for diff highlighting
        stock = self._stock_data.get(m.name) if self._diff_mode else None
        diff_count = 0

        self._table.blockSignals(True)
        self._table.setRowCount(rows)
        self._table.setColumnCount(cols)

        # ── Axis labels as headers ─────────────────────────────────────────────
        if m.x_values and len(m.x_values) == cols:
            x_ax = m.x_axis
            self._table.setHorizontalHeaderLabels(
                [f"{v:{x_ax.fmt.replace('{:.', '').replace('}','')}}" 
                 if hasattr(x_ax, 'fmt') else f"{v:.1f}"
                 for v in m.x_values])
        else:
            self._table.setHorizontalHeaderLabels([str(c) for c in range(cols)])

        if m.y_values and len(m.y_values) == rows:
            y_ax = m.y_axis
            self._table.setVerticalHeaderLabels(
                [f"{v:{y_ax.fmt.replace('{:.', '').replace('}','')}}"
                 if hasattr(y_ax, 'fmt') else f"{v:.1f}"
                 for v in m.y_values])
        else:
            self._table.setVerticalHeaderLabels([str(r) for r in range(rows)])

        self._table.horizontalHeader().setStyleSheet(
            f"QHeaderView::section {{ background:{C_BG3}; color:{C_DIM}; "
            f"font-size:9px; padding:2px; border:1px solid {C_BORDER}; }}")
        self._table.verticalHeader().setStyleSheet(
            f"QHeaderView::section {{ background:{C_BG3}; color:{C_DIM}; "
            f"font-size:9px; padding:2px; border:1px solid {C_BORDER}; }}")
        self._table.verticalHeader().setFixedWidth(48)

        for r, row in enumerate(data):
            for c, val in enumerate(row):
                item = QTableWidgetItem(m.format_value(val))
                item.setTextAlignment(Qt.AlignCenter)
                t = (val - lo) / span   # 0→1
                if t < 0.5:
                    bg = QColor(
                        int(20 + 10 * t),
                        int(40 + 160 * (t * 2)),
                        int(80 - 60 * (t * 2)),
                    )
                else:
                    bg = QColor(
                        int(20 + 200 * ((t - 0.5) * 2)),
                        int(200 - 160 * ((t - 0.5) * 2)),
                        20,
                    )

                # Diff overlay — magenta border/tint for cells changed from stock
                if stock and r < len(stock) and c < len(stock[r]):
                    stock_val = stock[r][c]
                    if abs(val - stock_val) > 1e-4:
                        diff_count += 1
                        # Blend towards magenta: darken bg and add pink cast
                        bg = QColor(
                            min(255, bg.red()   + 80),
                            max(0,   bg.green() - 40),
                            min(255, bg.blue()  + 80),
                        )
                        delta = val - stock_val
                        item.setToolTip(
                            f"Stock: {m.format_value(stock_val)}  "
                            f"Current: {m.format_value(val)}  "
                            f"Δ {delta:+.{m.display_decimals}f}")

                item.setBackground(bg)
                lum = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
                item.setForeground(QColor("#e8eaf0" if lum < 100 else "#0d0d0f"))
                self._table.setItem(r, c, item)

        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.blockSignals(False)

        conf_colour = {"CONFIRMED": C_GREEN, "PROVISIONAL": C_AMBER}.get(
            m.confidence, C_RED)
        diff_txt = ""
        if stock is not None:
            diff_txt = (f"  ·  <span style='color:{C_PURPLE}'>"
                        f"Δ {diff_count} cell(s) from stock</span>")
        elif self._diff_mode and m.name not in self._stock_data:
            diff_txt = f"  ·  <span style='color:{C_DIM}'>no baseline for {m.name}</span>"

        self._lbl_map_info.setText(
            f"{m.name}  ·  {rows}×{cols}  ·  "
            f"range: {m.format_value(lo)} – {m.format_value(hi)}  ·  "
            f"addr: <span style='color:{C_BLUE}'>0x{m.data_addr:06X}</span>  ·  "
            f"<span style='color:{conf_colour}'>{m.confidence}</span>"
            f"{diff_txt}")

    def _on_cell_changed(self, item: QTableWidgetItem):
        """Track edited cells — don't write until user clicks Write to ROM."""
        try:
            val = float(item.text())
        except ValueError:
            return
        r, c = item.row(), item.column()
        m = self._maps[self._cur_idx] if 0 <= self._cur_idx < len(self._maps) else None
        current = getattr(self, "_current_data", None)
        if (m is not None and current and r < len(current) and c < len(current[r])
                and m.same_raw(val, current[r][c])):
            # Same raw count as what the ROM holds (e.g. the displayed text
            # re-committed): not an edit, and never a ±count drift (review E8).
            self._pending_edits.pop((r, c), None)
            self._table.blockSignals(True)
            item.setText(m.format_value(current[r][c]))
            item.setForeground(QColor(C_FG))
            self._table.blockSignals(False)
            self._lbl_dirty.setText(f"  {len(self._pending_edits)} cell(s) edited"
                                    if self._pending_edits else "")
            self._btn_write.setEnabled(bool(self._pending_edits))
            return
        self._pending_edits[(r, c)] = val
        item.setForeground(QColor(C_AMBER))
        self._lbl_dirty.setText(f"  {len(self._pending_edits)} cell(s) edited")
        self._btn_write.setEnabled(True)

    def _on_write_map(self):
        """Encode all pending edits and write them into the ROM buffer."""
        if not self._rom or self._cur_idx < 0 or not self._pending_edits:
            return

        m = self._maps[self._cur_idx]
        if m.data_addr == 0:
            return

        # Re-read current map data, apply pending edits, write back
        data = m.read(self._rom)
        if not data:
            return

        for (r, c), val in self._pending_edits.items():
            if r < len(data) and c < len(data[r]):
                data[r][c] = val

        m.write(self._rom, data)

        # Clear pending state, recolour cells to default
        self._pending_edits.clear()
        self._lbl_dirty.setText("")
        self._btn_write.setEnabled(False)

        self._table.blockSignals(True)
        for r in range(self._table.rowCount()):
            for c in range(self._table.columnCount()):
                item = self._table.item(r, c)
                if item:
                    item.setForeground(QColor(C_FG))
        self._table.blockSignals(False)

        self.map_written.emit(m.name)


# ── Main window ───────────────────────────────────────────────────────────────

class FlashDialog(QDialog):
    """Runs the external flasher and shows its output.  Nothing starts until
    the Start button is pressed: pressing it is the confirmation that the
    file goes to the car."""

    def __init__(self, parent, argv, rom_path: str, dry_run: bool):
        super().__init__(parent)
        self.argv = list(argv)
        self.exit_code = None
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_output)
        self._proc.finished.connect(self._on_finished)
        self._proc.errorOccurred.connect(self._on_error)

        self.setWindowTitle("Save and Flash" + ("  (dry run)" if dry_run else ""))
        self.setMinimumSize(720, 460)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>File:</b> {rom_path}<br>"
                      f"<b>Command:</b> <code>{' '.join(self.argv)}</code><br>"
                      + ("Dry run: the flasher validates the file and does not connect to the ECU."
                         if dry_run else
                         f"<span style='color:{C_RED}'>Start writes this file to the ECU. "
                         "Ignition on, battery charger connected, do not interrupt.</span>"))
        head.setWordWrap(True)
        head.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(head)
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setStyleSheet(f"background:{C_BG2}; color:{C_FG}; font-family:Consolas,monospace;")
        lay.addWidget(self._log, 1)
        row = QHBoxLayout()
        self._btn_start = QPushButton("Start flash" if not dry_run else "Start dry run")
        self._btn_start.setStyleSheet(btn_style(C_RED if not dry_run else C_AMBER))
        self._btn_start.clicked.connect(self.start)
        self._btn_stop = QPushButton("Stop")
        self._btn_stop.setEnabled(False)
        self._btn_stop.clicked.connect(self._stop)
        self._btn_close = QPushButton("Close")
        self._btn_close.clicked.connect(self.accept)
        row.addWidget(self._btn_start); row.addWidget(self._btn_stop); row.addStretch(); row.addWidget(self._btn_close)
        lay.addLayout(row)

    def log_text(self) -> str:
        return self._log.toPlainText()

    def _append(self, text: str):
        self._log.appendPlainText(text.rstrip("\n"))

    def start(self):
        if self._proc.state() != QProcess.NotRunning:
            return
        self.exit_code = None
        self._btn_start.setEnabled(False); self._btn_stop.setEnabled(True); self._btn_close.setEnabled(False)
        self._append("$ " + " ".join(self.argv))
        self._proc.start(self.argv[0], self.argv[1:])

    def _stop(self):
        if self._proc.state() != QProcess.NotRunning:
            self._append("[stop requested — killing the flasher; the ECU may be left mid-write]")
            self._proc.kill()

    def _on_output(self):
        data = bytes(self._proc.readAllStandardOutput())
        if data:
            self._append(data.decode("utf-8", "replace"))

    def _on_error(self, err):
        self._append(f"[process error: {err} — {self._proc.errorString()}]")
        self._btn_start.setEnabled(True); self._btn_stop.setEnabled(False); self._btn_close.setEnabled(True)
        if self.exit_code is None:
            self.exit_code = -1

    def _on_finished(self, code, status):
        self.exit_code = code if status == QProcess.NormalExit else -1
        self._append(f"[finished — exit code {self.exit_code}]"
                     + ("" if self.exit_code == 0 else "   FLASH NOT CONFIRMED"))
        self._btn_start.setEnabled(True); self._btn_stop.setEnabled(False); self._btn_close.setEnabled(True)


class _JobSignals(QObject if _HAS_QT else object):
    """Thread-to-GUI bridge for a VAGFlasher job: emitted from the worker
    thread, queued by Qt to slots in the GUI thread."""
    if _HAS_QT:
        log = pyqtSignal(str)
        event = pyqtSignal(object)          # vagflasher ProgressEvent
        plan = pyqtSignal(object)           # vagflasher FlashPlan
        cancellable = pyqtSignal(bool)
        done = pyqtSignal(str, str)         # outcome ("ok" | "failed" | "cancelled"), message


class LibraryFlashDialog(QDialog):
    """Save and Flash through VAGFlasher's job layer, in-process.

    Start runs the file checks (VAGFlasher's checksum gate on top of
    MESevenTool's), then the flash, with per-sector progress.  Identify
    connects and reads the ECU's ident and hints without writing.  Cancel is
    honoured until the first erase; from then on the library refuses it and
    the write runs to the end.  Nothing starts until a button is pressed."""

    SECTOR_COLS = ("#", "Address", "Size", "State")

    def __init__(self, parent, jobs, rom_path: str, dry_run: bool, where: str):
        super().__init__(parent)
        self.jobs = jobs
        self.rom_path = rom_path
        self.dry_run = dry_run
        self.exit_code = None               # 0 ok, 1 failed, 2 cancelled; None: not started
        self.outcome = ""
        self._busy = False
        self._kind = ""                     # identify | flash | dry run
        self._ctx = None
        self._thread = None
        self._sig = _JobSignals(self)
        self._sig.log.connect(self._append)
        self._sig.event.connect(self._on_event)
        self._sig.plan.connect(self._on_plan)
        self._sig.cancellable.connect(self._on_cancellable)
        self._sig.done.connect(self._on_done)

        self.setWindowTitle("Save and Flash (VAGFlasher)" + ("  (dry run)" if dry_run else ""))
        self.setMinimumSize(780, 560)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>File:</b> {rom_path}<br><b>ECU link:</b> {where}<br>"
                      + ("Dry run: VAGFlasher checks the file and plans the sectors; "
                         "it does not connect to the ECU."
                         if dry_run else
                         f"<span style='color:{C_RED}'>Start flash writes this file to the ECU. "
                         "Ignition on, battery charger connected, do not interrupt.</span>"))
        head.setWordWrap(True)
        head.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(head)
        self._bar = QProgressBar(); self._bar.setRange(0, 1); self._bar.setValue(0)
        self._bar.setFormat("idle")
        lay.addWidget(self._bar)
        self._sectors = QTableWidget(0, len(self.SECTOR_COLS))
        self._sectors.setHorizontalHeaderLabels(self.SECTOR_COLS)
        self._sectors.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._sectors.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self._sectors, 1)
        self._log = QPlainTextEdit(); self._log.setReadOnly(True)
        self._log.setStyleSheet(f"background:{C_BG2}; color:{C_FG}; font-family:Consolas,monospace;")
        lay.addWidget(self._log, 1)
        row = QHBoxLayout()
        self._btn_ident = QPushButton("Identify ECU")
        self._btn_ident.clicked.connect(self.identify)
        self._btn_start = QPushButton("Start dry run" if dry_run else "Start flash")
        self._btn_start.setStyleSheet(btn_style(C_AMBER if dry_run else C_RED))
        self._btn_start.clicked.connect(self.start)
        self._btn_cancel = QPushButton("Cancel"); self._btn_cancel.setEnabled(False)
        self._btn_cancel.clicked.connect(self._cancel)
        self._btn_close = QPushButton("Close"); self._btn_close.clicked.connect(self.accept)
        for b in (self._btn_ident, self._btn_start, self._btn_cancel):
            row.addWidget(b)
        row.addStretch(); row.addWidget(self._btn_close)
        lay.addLayout(row)

    # ── helpers ──
    def log_text(self) -> str:
        return self._log.toPlainText()

    @property
    def busy(self) -> bool:
        return self._busy

    def _append(self, text: str):
        self._log.appendPlainText(str(text).rstrip("\n"))

    def _set_busy(self, busy: bool):
        self._busy = busy
        for b in (self._btn_ident, self._btn_start, self._btn_close):
            b.setEnabled(not busy)
        self._btn_cancel.setEnabled(busy)

    def _run(self, fn):
        """Run ``fn(ctx)`` on a worker thread."""
        import threading
        from vagflasher.gui.jobs import JobContext
        from vagflasher.platforms.me7 import ME7Cancelled
        if self._busy:
            return False
        sig = self._sig
        ctx = JobContext(log=sig.log.emit, on_event=sig.event.emit,
                         on_cancellable=sig.cancellable.emit)
        self._ctx = ctx

        def work():
            try:
                fn(ctx)
                sig.done.emit("ok", "")
            except ME7Cancelled as e:
                sig.done.emit("cancelled", str(e))
            except Exception as e:       # library errors carry the hints; show them, never crash
                sig.done.emit("failed", str(e) or type(e).__name__)

        self._set_busy(True)
        self._thread = threading.Thread(target=work, name="meseventool-flash", daemon=True)
        self._thread.start()
        return True

    def wait(self, timeout: float = 60.0) -> bool:
        """Join the worker (tests); queued signals still need processEvents()."""
        if self._thread is not None:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True

    # ── actions ──
    def identify(self):
        def job(ctx):
            r = self.jobs.identify(ctx)
            ident = r.identity
            for label, k in (("Part number", "part_number"), ("Software", "software_number"),
                             ("SW version", "software_version"), ("Program ID", "program_id"),
                             ("VIN", "vin")):
                v = getattr(ident, k, "")
                if v:
                    ctx.log(f"{label:<12}: {v}")
            for line in r.status_lines:
                ctx.log(line)
            for h in r.hints:
                ctx.log("HINT: " + h)
        self._kind = "identify"
        self._append("── Identify ──")
        self._run(job)

    def start(self):
        dry = self.dry_run

        def job(ctx):
            plan = self.jobs.prepare_flash(ctx, Path(self.rom_path), "check")
            self._sig.plan.emit(plan)
            if dry:
                ctx.log(f"Dry run: {len(plan.blocks)} sectors planned; nothing sent to the ECU.")
                return
            r = self.jobs.flash(ctx, plan)
            ctx.log(f"Flash complete: {r.written} sector(s) written, {r.matched} unchanged, "
                    f"of {r.sectors}. Power-cycle the ECU (ignition off for 10 s).")
        self._kind = "dry run" if dry else "flash"
        self.exit_code = None
        self._append("── Dry run ──" if dry else "── Flash ──")
        self._run(job)

    def _cancel(self):
        if self._ctx is None:
            return
        if self._ctx.request_cancel():
            self._append("[cancel requested: stopping at the next safe point]")
        else:
            self._append("[cancel refused: the ECU is being erased/written; "
                         "stopping now would leave it unbootable. The write runs to the end.]")

    # ── slots ──
    def _on_plan(self, plan):
        self._sectors.setRowCount(len(plan.blocks))
        for i, b in enumerate(plan.blocks):
            addr = getattr(b, "address", 0); data = getattr(b, "data", b"")
            for c, txt in enumerate((str(i + 1), f"0x{addr:06X}", f"{len(data) // 1024} KB", "planned")):
                self._sectors.setItem(i, c, QTableWidgetItem(txt))

    def _on_event(self, ev):
        if ev.op in ("read", "write") and ev.total:
            self._bar.setRange(0, ev.total); self._bar.setValue(ev.done)
            self._bar.setFormat(f"{ev.op} %p%")
        elif ev.op == "sector" and ev.index:
            row = ev.index - 1
            if row >= self._sectors.rowCount():
                self._sectors.setRowCount(row + 1)
            self._sectors.setItem(row, 3, QTableWidgetItem(ev.state))
            if ev.count:
                self._bar.setRange(0, ev.count); self._bar.setValue(ev.index)
                self._bar.setFormat(f"sector {ev.index}/{ev.count}: {ev.state}")
        elif ev.op == "committed":
            self._append("[first erase: from here the write cannot be cancelled]")

    def _on_cancellable(self, ok: bool):
        self._btn_cancel.setText("Cancel" if ok else "Cancel (refused while writing)")

    def _on_done(self, outcome: str, msg: str):
        self._set_busy(False)
        self._btn_cancel.setText("Cancel")
        if self._kind == "identify":           # never counts as a flash result
            self._append("[identify finished]" if outcome == "ok" else f"[identify {outcome}] {msg}")
            return
        self.outcome = outcome
        if outcome == "ok":
            self.exit_code = 0
            self._append(f"[finished: {self._kind} OK]")
        elif outcome == "cancelled":
            self.exit_code = 2
            self._append(f"[cancelled] {msg}")
        else:
            committed = self._ctx is not None and not self._ctx.cancellable
            self.exit_code = 1
            self._append(f"[FAILED] {msg}")
            self._append("   FLASH NOT CONFIRMED" + (
                ": sectors were erased; flash again before power-cycling, or recover in boot mode."
                if committed else ": nothing was erased."))

    def reject(self):
        if self._busy:                        # Esc / window close while a job runs
            self._append("[a job is running; wait for it to finish]")
            return
        super().reject()

    def accept(self):
        if self._busy:
            return
        super().accept()


class MESevenWindow(QMainWindow):
    """Main application window."""

    def __init__(self, rom_path: str = ""):
        super().__init__()
        self._rom:     ROMImage | None = None
        self._searcher: Searcher | None = None
        self._dpp:     DPPValues = DPPValues()
        self._profile  = None
        self._dirty:   bool = False

        self.setWindowTitle(f"MESevenTool  v{__version__}")
        self.resize(1100, 760)
        self.setStyleSheet(_BASE_STYLE)

        # ── KWPBridge live overlay (optional) ─────────────────────────────────
        from meseventool.kwp import (KWPMonitor,
                                     kwpbridge_available,
                                     status_label as kwp_status_label,
                                     live_summary as kwp_live_summary)
        self._KWPMonitor        = KWPMonitor
        self._kwpbridge_avail   = kwpbridge_available
        # cached by the monitor's background probe — never a socket on the UI thread
        self._kwpbridge_running = lambda: self._kwp_monitor.bridge_running
        self._kwp_status_label  = kwp_status_label
        self._kwp_live_summary  = kwp_live_summary
        self._kwp_monitor       = KWPMonitor(self)
        self._kwp_matched       = False
        self._kwp_monitor.connected.connect(self._on_kwp_connected)
        self._kwp_monitor.disconnected.connect(self._on_kwp_disconnected)
        self._kwp_monitor.live_data.connect(self._on_kwp_live_data)
        self._kwp_monitor.mismatch.connect(self._on_kwp_mismatch)

        self._setup_ui()
        self._build_menu()
        self._connect_signals()

        if rom_path and os.path.exists(rom_path):
            self._load_rom(rom_path)

    def _build_menu(self):
        mb = self.menuBar()
        mb.setStyleSheet(
            f"QMenuBar {{ background:{C_BG2}; color:{C_FG}; }}"
            f"QMenuBar::item:selected {{ background:{C_BG3}; }}"
            f"QMenu {{ background:{C_BG2}; color:{C_FG}; border:1px solid {C_BORDER}; }}"
            f"QMenu::item:selected {{ background:{C_BG3}; }}")

        # ── File ─────────────────────────────────────────────────────────────
        fm = mb.addMenu("File")
        for label, shortcut, slot in [
            ("Open ROM…",   "Ctrl+O",       self._on_open),
            ("Save ROM",    "Ctrl+S",       self._on_save),
            ("Save As…",    "Ctrl+Shift+S", self._on_save_as),
        ]:
            a = QAction(label, self)
            a.setShortcut(shortcut)
            a.triggered.connect(slot)
            fm.addAction(a)
        fm.addSeparator()
        a = QAction("Fix Checksums", self)
        a.setShortcut("Ctrl+F")
        a.triggered.connect(self._on_fix_checksums)
        fm.addAction(a)
        a = QAction("Save and Flash…", self)
        a.setShortcut("Ctrl+Shift+F")
        a.triggered.connect(self._on_save_and_flash)
        fm.addAction(a)
        fm.addSeparator()
        fm.addAction("Quit", self.close)

        # ── Tools ─────────────────────────────────────────────────────────────
        tm = mb.addMenu("Tools")

        self._act_kwp_status = QAction("KWPBridge: not running", self)
        self._act_kwp_status.setEnabled(False)
        tm.addAction(self._act_kwp_status)

        tm.addSeparator()

        a = QAction("Live Data Connection…", self)
        a.setShortcut("Ctrl+K")
        a.triggered.connect(self._show_kwp_dialog)
        tm.addAction(a)
        a = QAction("Flasher Settings…", self)
        a.triggered.connect(self._show_flash_settings_dialog)
        tm.addAction(a)

        self._kwp_menu_timer = QTimer(self)
        self._kwp_menu_timer.timeout.connect(self._refresh_kwp_menu_label)
        self._kwp_menu_timer.start(2000)

        # ── Help ─────────────────────────────────────────────────────────────
        hm = mb.addMenu("Help")
        hm.addAction("About MESevenTool", self._on_about)

    def _on_about(self):
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.about(self, "MESevenTool",
                          f"<b>MESevenTool</b>  v{__version__}<br><br>"
                          "Bosch ME7.x ROM editor for VAG 1.8T / 2.0T engines.<br>"
                          "06A-906-032 (AWP/AUM/AUQ/BAM) and related families.<br><br>"
                          "Needle-based map discovery — works across all ME7.x variants.")

    def _refresh_kwp_menu_label(self):
        if not hasattr(self, '_act_kwp_status'):
            return
        if not self._kwpbridge_avail():
            self._act_kwp_status.setText("KWPBridge: not installed")
        elif self._kwpbridge_running():
            pn = self._kwp_monitor.current_pn()
            if pn:
                self._act_kwp_status.setText(f"KWPBridge: connected  ·  {pn}")
            else:
                self._act_kwp_status.setText("KWPBridge: running — no ECU")
        else:
            self._act_kwp_status.setText("KWPBridge: not running")

    def _show_kwp_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Live Data — KWPBridge Connection")
        dlg.setMinimumWidth(440)
        dlg.setStyleSheet(f"background:{C_BG2}; color:{C_FG};")
        lay = QVBoxLayout(dlg)
        lay.setSpacing(12)

        if not self._kwpbridge_avail():
            dot, body = "⚫", (
                "<b>KWPBridge is not installed.</b><br><br>"
                "MESevenTool works fully standalone without it.<br><br>"
                "KWPBridge adds optional live ECU data overlay:<br>"
                "• Real-time RPM, load, coolant on map tabs<br>"
                "• Lambda and ignition timing overlaid on cells<br>"
                "• Part-number safety gate before writes<br><br>"
                "Run KWPBridge alongside MESevenTool and connect<br>"
                "a KL-line interface.")
        elif self._kwpbridge_running():
            pn = self._kwp_monitor.current_pn()
            rom_pn = ""
            if self._rom:
                from meseventool.ecu_id import identify
                ident = identify(self._rom)
                rom_pn = ident.vmecuhn or ""
            if pn:
                dot  = "🟢" if self._kwp_matched else "🟡"
                if self._kwp_matched:
                    body = (f"<b>KWPBridge connected.</b><br><br>"
                            f"ECU: <b>{pn}</b><br>"
                            "ECU matches loaded ROM — live overlay active.")
                else:
                    body = (f"<b>KWPBridge connected.</b><br><br>"
                            f"ECU: <b>{pn}</b><br>"
                            f"ROM: <b>{rom_pn or '(none loaded)'}</b><br>"
                            "Load the matching ROM to enable overlay.")
            else:
                dot  = "🟡"
                body = ("<b>KWPBridge running — no ECU detected.</b><br><br>"
                        "Connect KL-line interface and turn ignition on.")
        else:
            dot  = "🔴"
            body = ("<b>KWPBridge is installed but not running.</b><br><br>"
                    "MESevenTool is fully operational without it.<br><br>"
                    "Start KWPBridge to enable live data overlay.<br>"
                    "Auto-detected within 2 seconds of starting.")

        icon = QLabel(dot)
        icon.setStyleSheet("font-size: 28px;")
        msg = QLabel(body)
        msg.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(icon)
        row.addWidget(msg, 1)
        w = QWidget()
        w.setLayout(row)
        lay.addWidget(w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.accepted.connect(dlg.accept)
        lay.addWidget(bb)
        dlg.exec_()

    # ── KWPBridge live data handlers ──────────────────────────────────────────

    def _on_kwp_connected(self, ecu_pn: str):
        self._kwp_matched = self._kwp_monitor.is_matched()
        self._refresh_kwp_menu_label()
        if self._kwp_matched:
            self._set_status(
                f"KWPBridge connected  ·  {ecu_pn}  ·  ECU matches ROM  ·  live overlay active")
        else:
            self._set_status(
                f"KWPBridge connected  ·  {ecu_pn}  ·  load matching ROM to enable overlay")

    def _on_kwp_disconnected(self):
        self._kwp_matched = False
        self._refresh_kwp_menu_label()
        self._set_status("KWPBridge disconnected")

    def _on_kwp_mismatch(self, ecu_pn: str, rom_pn: str):
        self._kwp_matched = False
        self._refresh_kwp_menu_label()

    def _on_kwp_live_data(self, lv):
        summary = self._kwp_live_summary(lv)
        if summary and self._kwp_matched:
            self._set_status(f"🟢  {self._kwp_monitor.current_pn()}  ·  {summary}")
        self._refresh_kwp_menu_label()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Toolbar ─────────────────────────────────────────────────────────
        toolbar = QWidget()
        toolbar.setStyleSheet(
            f"background:{C_BG2}; border-bottom:1px solid {C_BORDER};")
        toolbar.setFixedHeight(46)
        tb_lay = QHBoxLayout(toolbar)
        tb_lay.setContentsMargins(12, 0, 12, 0)
        tb_lay.setSpacing(8)

        self.btn_open = QPushButton("Open ROM…")
        self.btn_open.setStyleSheet(btn_style(C_BLUE))
        tb_lay.addWidget(self.btn_open)

        self.btn_save = QPushButton("Save ROM")
        self.btn_save.setStyleSheet(btn_style(C_GREEN))
        self.btn_save.setEnabled(False)
        tb_lay.addWidget(self.btn_save)

        self.btn_save_as = QPushButton("Save As…")
        self.btn_save_as.setStyleSheet(btn_style(C_GREEN))
        self.btn_save_as.setEnabled(False)
        tb_lay.addWidget(self.btn_save_as)

        sep = QFrame(); sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet(f"color:{C_BORDER};")
        tb_lay.addWidget(sep)

        self.btn_fix_checksums = QPushButton("Fix Checksums")
        self.btn_fix_checksums.setStyleSheet(btn_style(C_AMBER))
        self.btn_fix_checksums.setEnabled(False)
        self.btn_fix_checksums.setToolTip(
            "Recompute and write all ME7 checksums (main sum, multipoint sums, main CRC32).\n"
            "Must be done after any ROM modification before flashing.")
        tb_lay.addWidget(self.btn_fix_checksums)

        self.btn_flash = QPushButton("Save and Flash…")
        self.btn_flash.setStyleSheet(btn_style(C_RED))
        self.btn_flash.setEnabled(False)
        self.btn_flash.setToolTip(
            "Save the ROM (checksums must be valid) and flash it: in-process through VAGFlasher\n"
            "when installed, otherwise the command under Tools → Flasher Settings.")
        self.btn_flash.clicked.connect(self._on_save_and_flash)
        tb_lay.addWidget(self.btn_flash)

        tb_lay.addStretch()

        self._lbl_rom_path = QLabel("No ROM loaded")
        self._lbl_rom_path.setStyleSheet(f"color:{C_DIM}; font-size:10px;")
        tb_lay.addWidget(self._lbl_rom_path)

        root.addWidget(toolbar)

        # ── Tab panel ────────────────────────────────────────────────────────
        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)

        self._w_info    = ROMInfoWidget()
        self._w_patches = PatchesWidget()
        self._w_maps    = MapsWidget()

        self._tabs.addTab(self._w_info,    "ROM Info")
        self._tabs.addTab(self._w_patches, "Patches")
        self._tabs.addTab(self._w_maps,    "Maps")

        root.addWidget(self._tabs, 1)

        # ── Status bar ───────────────────────────────────────────────────────
        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._set_status("Ready — open a ROM to begin")

    def _connect_signals(self):
        self.btn_open.clicked.connect(self._on_open)
        self.btn_save.clicked.connect(self._on_save)
        self.btn_save_as.clicked.connect(self._on_save_as)
        self.btn_fix_checksums.clicked.connect(self._on_fix_checksums)
        self._w_patches.patch_toggled.connect(self._on_patch_toggled)
        self._w_patches.scalar_changed.connect(self._on_scalar_changed)
        self._w_patches.preset_requested.connect(self._on_preset_requested)
        self._w_maps.map_written.connect(self._on_map_written)

    def _on_map_written(self, map_name: str):
        self._dirty = True
        self._set_status(
            f"Map '{map_name}' written to buffer  —  "
            "Fix Checksums then Save before flashing")

    # ── File I/O ──────────────────────────────────────────────────────────────

    def _on_open(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open ME7 ROM", "", "ROM files (*.bin *.rom);;All (*)")
        if path:
            self._load_rom(path)

    def _confirm_discard(self, what: str) -> bool:
        """
        If the ROM has unsaved edits, ask before `what` (e.g. "opening another
        ROM").  Returns True when it is safe to proceed: nothing to lose, the
        user chose Discard, or chose Save and the save succeeded.
        """
        if not self._dirty:
            return True
        reply = QMessageBox.question(
            self, "Unsaved Changes",
            f"ROM has unsaved modifications. Save before {what}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save)
        if reply == QMessageBox.Discard:
            return True
        if reply == QMessageBox.Save:
            self._on_save()
            return not self._dirty      # a failed or cancelled save keeps the edits
        return False

    def _load_rom(self, path: str):
        if not self._confirm_discard("opening another ROM"):
            return
        try:
            rom = ROMImage.load(path)
        except Exception as e:
            QMessageBox.critical(self, "Load Error", str(e))
            return

        # Analyse into locals first.  The window switches to the new ROM only
        # once everything succeeded, so a failure leaves the previous ROM,
        # its widgets and its Save target all consistent (review E3).
        searcher = Searcher(rom)
        try:
            # DPP extraction
            ex = DPPExtractor(searcher)
            dpp = ex.extract()

            # ECU identification
            ident = identify(rom)

            # Checksum verification
            cs_mgr  = ChecksumManager(rom)
            cs_result = cs_mgr.verify()

            # Profile detection — tagged with this ROM's part number so
            # part-number-gated patches are offered
            profile = detect_rom_profile(ident, dpp)
            if profile.unknown:
                # Not identified: no patches (profile.unknown makes every
                # patch NOT_APPLICABLE) and no maps (the fallback map set
                # would be the wrong family's offsets). ID/DPP/checksum info
                # is still shown.
                QMessageBox.warning(self, "Unknown ECU",
                    f"Could not detect an ME7 profile for this ROM.\n"
                    f"ECU ID: {ident.display_name if ident else 'unknown'}\n\n"
                    "The ROM loaded but patches and maps will not be available.")
                maps = []
            else:
                # Maps — use confirmed XDF offsets if we know the exact part number
                xdf_pn = ident.vmecuhn or None
                maps = profile.make_maps(xdf_pn=xdf_pn, rom_size=rom.size)
        except Exception as e:
            QMessageBox.critical(self, "ROM Analysis Error",
                f"Failed to analyse ROM:\n{e}\n\n"
                "The file loaded but could not be identified. "
                "It may be corrupt, truncated, or not an ME7 ROM.\n\n"
                + ("The previously loaded ROM is still open."
                   if self._rom else ""))
            return

        # Analysis succeeded: switch the window to the new ROM
        self._rom      = rom
        self._searcher = searcher
        self._dpp      = dpp
        self._profile  = profile
        self._dirty    = False

        self._w_info.update(rom, ident, dpp, cs_result, profile)
        self._w_patches.load_rom(rom, searcher, profile)
        self._w_maps.load_rom(rom, searcher, maps)

        # Auto-set stock baseline when loading a confirmed stock ROM
        import zlib as _zlib
        _crc = _zlib.crc32(rom.data) & 0xFFFFFFFF
        if is_known_stock(_crc):
            self._w_maps.set_stock_baseline(rom, maps)

        # Tell KWP monitor which part numbers are valid for this ROM
        pns = [ident.vmecuhn] if ident.vmecuhn else []
        if ident.ssecuhn and ident.ssecuhn not in pns:
            pns.append(ident.ssecuhn)
        self._kwp_monitor.set_rom_part_numbers(pns)
        self._refresh_kwp_menu_label()

        # Toolbar state
        self.btn_save.setEnabled(True)
        self.btn_save_as.setEnabled(True)
        self.btn_fix_checksums.setEnabled(True)
        self.btn_flash.setEnabled(True)

        name = Path(path).name
        self._lbl_rom_path.setText(name)
        self.setWindowTitle(f"MESevenTool  v{__version__}  —  {name}")

        cs_txt = "✓ checksums OK" if cs_result.all_ok else "⚠ checksum FAIL"
        self._set_status(
            f"Loaded {name}  ·  {rom.size_kb} KB  ·  "
            f"{ident.display_name}  ·  {cs_txt}")

    def _confirm_checksums_before_save(self) -> bool:
        """
        Verify every checksum layer and, if any is bad or unverified, ask
        before writing a file that an ECU would reject (or worse).
        """
        result = ChecksumManager(self._rom).verify()
        if result.all_ok:
            return True
        reply = QMessageBox.warning(
            self, "Checksums not OK",
            "This ROM's checksums are not all valid:\n\n"
            f"{result.summary()}\n\n"
            "An ECU will not run a file with bad checksums. "
            "Use 'Fix Checksums' first.\n\nSave anyway?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return reply == QMessageBox.Yes

    def _on_save(self):
        if not self._rom or not self._rom.path:
            self._on_save_as()
            return
        if not self._confirm_checksums_before_save():
            return
        try:
            self._rom.save()
            self._dirty = False
            self._set_status(f"Saved  {self._rom.path}")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", str(e))

    def _on_save_as(self):
        if not self._rom:
            return
        if not self._confirm_checksums_before_save():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save ROM As",
            self._rom.path or "", "ROM files (*.bin);;All (*)")
        if path:
            try:
                self._rom.save_as(path)      # retargets rom.path (review E7)
                self._dirty = False
                name = Path(path).name
                self._lbl_rom_path.setText(name)
                self.setWindowTitle(f"MESevenTool  v{__version__}  —  {name}")
                self._set_status(f"Saved  {path}")
            except Exception as e:
                QMessageBox.critical(self, "Save Error", str(e))

    # ── Save and Flash ───────────────────────────────────────────────────────

    def _flash_settings(self) -> "_flasher.FlashSettings":
        qs = QSettings("MESevenTool", "MESevenTool")
        qs.beginGroup("flasher")
        m = {k: qs.value(k) for k in qs.childKeys()}
        qs.endGroup()
        return _flasher.FlashSettings.from_mapping(m)

    def _save_flash_settings(self, settings: "_flasher.FlashSettings"):
        qs = QSettings("MESevenTool", "MESevenTool")
        qs.beginGroup("flasher")
        for k, v in settings.to_mapping().items():
            qs.setValue(k, v)
        qs.endGroup()
        qs.sync()

    def _show_flash_settings_dialog(self):
        st = self._flash_settings()
        lib = _flasher.vagflasher_available()
        dlg = QDialog(self)
        dlg.setWindowTitle("Flasher Settings")
        dlg.setMinimumWidth(640)
        lay = QGridLayout(dlg)
        intro = QLabel("Save and Flash runs VAGFlasher in-process when it is installed "
                       "(back end 'auto' or 'library'): live sector progress, KKL cable support, "
                       "and VAGFlasher's own hints. The command line is the fallback, or any other "
                       "flasher: placeholders {file} {ecu} {interface} {host} {dll} {port}.")
        intro.setWordWrap(True)
        lay.addWidget(intro, 0, 0, 1, 2)
        backend = QComboBox(); backend.addItems(list(_flasher.BACKENDS))
        backend.setCurrentText(st.backend if st.backend in _flasher.BACKENDS else "auto")
        lay.addWidget(QLabel("Back end"), 1, 0); lay.addWidget(backend, 1, 1)
        iface = QComboBox(); iface.addItems(list(_flasher.INTERFACES))
        if st.interface in _flasher.INTERFACES:
            iface.setCurrentText(st.interface)
        lay.addWidget(QLabel("Interface"), 2, 0); lay.addWidget(iface, 2, 1)
        port = QComboBox(); port.setEditable(True)
        port.addItem("auto", "auto")
        for dev, label in _flasher.kkl_ports():
            port.addItem(label, dev)
        i = port.findData(st.port)
        if i >= 0:
            port.setCurrentIndex(i)
        else:
            port.setEditText(st.port)
        lay.addWidget(QLabel("KKL port"), 3, 0); lay.addWidget(port, 3, 1)
        host = QLineEdit(st.host); host.setPlaceholderText("FunkBridge host, e.g. funkbridge.local")
        lay.addWidget(QLabel("Host"), 4, 0); lay.addWidget(host, 4, 1)
        dll = QLineEdit(st.dll); dll.setPlaceholderText("J2534 DLL path (blank = auto-detect)")
        lay.addWidget(QLabel("J2534 DLL"), 5, 0); lay.addWidget(dll, 5, 1)
        cmd = QLineEdit(st.command); lay.addWidget(QLabel("Command"), 6, 0); lay.addWidget(cmd, 6, 1)
        extra = QLineEdit(" ".join(st.extra_args)); extra.setPlaceholderText("extra arguments (command line only)")
        lay.addWidget(QLabel("Extra args"), 7, 0); lay.addWidget(extra, 7, 1)
        dry = QCheckBox("Dry run (check the file and plan the sectors; never connect to the ECU)")
        dry.setChecked(st.dry_run); lay.addWidget(dry, 8, 0, 1, 2)
        found = _flasher.executable(_flasher.build_command(st, "x.bin", "me7"))
        status = QLabel(f"VAGFlasher library: {'installed' if lib else 'not installed'}   ·   "
                        f"command executable: {found or 'not found on PATH'}")
        status.setStyleSheet(f"color:{C_GREEN if (lib or found) else C_RED};")
        lay.addWidget(status, 9, 0, 1, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept); buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons, 10, 0, 1, 2)
        if dlg.exec_() == QDialog.Accepted:
            p = port.currentData() if port.currentText() == port.itemText(port.currentIndex()) else None
            new = _flasher.FlashSettings(command=cmd.text().strip() or _flasher.DEFAULT_COMMAND,
                                         interface=iface.currentText(), host=host.text().strip(),
                                         dll=dll.text().strip(), dry_run=dry.isChecked(),
                                         port=(p or port.currentText().strip() or "auto"),
                                         backend=backend.currentText(),
                                         extra_args=_flasher._split(extra.text()) if extra.text().strip() else [])
            self._save_flash_settings(new)
            self._set_status("Flasher settings saved")

    def _on_save_and_flash(self):
        """Save (checksums must be valid, no 'anyway'), then hand the file to
        the external flasher.  The dialog's Start button is the confirmation."""
        if not self._rom:
            return
        cs = ChecksumManager(self._rom).verify()
        if not cs.all_ok:
            QMessageBox.warning(self, "Checksums not OK",
                                "Checksums are not all valid:\n\n" + cs.summary() +
                                "\n\nSave and Flash refuses a file an ECU would reject. "
                                "Use Fix Checksums first.")
            return
        if self._dirty or not self._rom.path:
            if not self._rom.path:
                self._on_save_as()
            else:
                self._on_save()
            if self._dirty or not self._rom.path:
                return                                   # save cancelled or failed
        settings = self._flash_settings()
        problems = _flasher.preflight(settings, self._rom, self._rom.path, cs.all_ok, self._dirty,
                                      kwpbridge_running=bool(self._kwpbridge_running()))
        if problems:
            QMessageBox.warning(self, "Cannot flash", "\n".join("• " + p for p in problems))
            return
        ecu = _flasher.ecu_token(self._profile.ecu_hw if self._profile else "")
        if _flasher.uses_library(settings):
            where = (f"KKL {settings.port}" if settings.interface == "kkl"
                     else f"J2534 {settings.dll or '(auto-detect)'}") + f", {ecu}"
            dlg = LibraryFlashDialog(self, _flasher.library_jobs(settings, ecu), self._rom.path,
                                     settings.dry_run, where)
        else:
            argv = _flasher.build_command(settings, self._rom.path, ecu)
            dlg = FlashDialog(self, argv, self._rom.path, settings.dry_run)
        dlg.exec_()
        if dlg.exit_code is None:
            self._set_status("Flash not started")
        elif dlg.exit_code == 0:
            self._set_status(f"Flash finished OK  ·  {Path(self._rom.path).name}"
                             + ("  (dry run)" if settings.dry_run else ""))
        else:
            self._set_status(f"Flasher exited with code {dlg.exit_code}  ·  flash NOT confirmed")

    # ── Checksum fix ─────────────────────────────────────────────────────────

    def _on_fix_checksums(self):
        if not self._rom:
            return
        cs = ChecksumManager(self._rom)
        result = cs.fix()
        self._dirty = True
        ok_txt = "✓ all checksums corrected" if result.all_ok else "⚠ partial"
        self._set_status(f"Fix checksums: {ok_txt}")
        QMessageBox.information(self, "Checksums Fixed",
                                result.summary())
        # Refresh info panel
        ident   = identify(self._rom)
        profile = detect_rom_profile(ident, self._dpp)
        self._w_info.update(self._rom, ident, self._dpp, result, profile)

    # ── Patch handlers ────────────────────────────────────────────────────────

    def _on_patch_toggled(self, patch: PatchDef, apply: bool):
        if not self._rom or not self._searcher:
            return
        result = patch.detect(self._rom, self._searcher, self._profile)
        try:
            ok = patch.apply(self._rom, result) if apply else patch.revert(self._rom, result)
        except Exception as e:                      # e.g. a write outside the image
            ok = False
            QMessageBox.critical(self, "Patch Error", f"{patch.name}:\n{e}")
        if ok:
            self._dirty = True
            action = "applied" if apply else "reverted"
            self._set_status(f"Patch '{patch.name}' {action}  —  fix checksums before saving")
        else:
            why = result.detail or "needle not found in this variant"
            self._set_status(f"Patch '{patch.name}' failed — {why}")
        # Always re-sync the panel so a failed apply does not leave the
        # checkbox ticked (review E4).
        self._w_patches.refresh_states()

    def _on_preset_requested(self, preset):
        """Plan the preset, show it, apply on confirmation, re-sync the panel."""
        if not self._rom or not self._searcher:
            return
        plan = preset.plan(self._rom, self._searcher, self._profile)
        if not self._confirm_preset(preset, plan):
            return
        report = preset.apply(self._rom, self._searcher, self._profile)
        if report.applied:
            self._dirty = True
        self._w_patches.refresh_states()
        after = report.plan_after
        status = (f"Preset '{preset.name}': {len(report.applied)} applied"
                  + (f", {len(report.failed)} failed" if report.failed else "")
                  + ("" if after is None or after.complete else "  —  INCOMPLETE on this build")
                  + "  —  fix checksums before saving")
        self._set_status(status)
        if report.failed:
            QMessageBox.warning(self, "Preset partly applied",
                                "These entries failed to write:\n  " + "\n  ".join(report.failed))

    def _confirm_preset(self, preset, plan) -> bool:
        """Show the dry run (member, chosen entry, confidence, action) and the
        preset's caveats; return True when the user chooses Apply."""
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Apply preset — {preset.name}")
        dlg.setMinimumWidth(720)
        lay = QVBoxLayout(dlg)
        intro = QLabel(preset.description)
        intro.setWordWrap(True)
        lay.addWidget(intro)

        table = QTableWidget(len(plan.members), 4)
        table.setHorizontalHeaderLabels(["Job", "Catalogue entry", "Confidence", "Action"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        colour = {PlanAction.APPLY: C_GREEN, PlanAction.ALREADY: C_DIM,
                  PlanAction.NOT_APPLICABLE: C_DIM, PlanAction.MISSING: C_AMBER,
                  PlanAction.SKIP_MODIFIED: C_RED, PlanAction.REVERT: C_AMBER}
        for r, mp in enumerate(plan.members):
            cells = [mp.member.job,
                     mp.patch.name if mp.patch else "—",
                     mp.confidence or "—",
                     mp.action.value + (f"  ({mp.detail})" if mp.detail and mp.action not in
                                        (PlanAction.APPLY, PlanAction.ALREADY) else "")]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 2 and mp.confidence and mp.confidence != "CONFIRMED":
                    item.setForeground(QColor(C_AMBER))
                if c == 3:
                    item.setForeground(QColor(colour.get(mp.action, C_FG)))
                item.setToolTip(mp.member.note or "")
                table.setItem(r, c, item)
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(table)

        notes = []
        if plan.unproven:
            notes.append("⚠  Unproven entries will be written: " +
                         ", ".join(m.patch.name for m in plan.unproven))
        if not plan.complete:
            notes.append("⚠  Required members cannot be applied on this build; "
                         "the preset will be INCOMPLETE.")
        notes += ["• " + c for c in preset.caveats]
        warn = QLabel("\n".join(notes))
        warn.setWordWrap(True)
        warn.setStyleSheet(f"color:{C_AMBER}; font-size:10px;")
        lay.addWidget(warn)

        n_apply = len(plan.by_action(PlanAction.APPLY))
        buttons = QDialogButtonBox()
        apply_btn = buttons.addButton(f"Apply {n_apply} entr{'y' if n_apply == 1 else 'ies'}",
                                      QDialogButtonBox.AcceptRole)
        apply_btn.setEnabled(n_apply > 0)
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        return dlg.exec_() == QDialog.Accepted

    def _on_scalar_changed(self, patch: ScalarPatchDef, value: float):
        if not self._rom or not self._searcher:
            return
        try:
            ok = patch.write(self._rom, value, self._searcher, profile=self._profile)
        except Exception as e:
            ok = False
            QMessageBox.critical(self, "Scalar Error", f"{patch.name}:\n{e}")
        if ok:
            self._dirty = True
            self._set_status(
                f"Scalar '{patch.name}' → {value:.1f} {patch.unit}  "
                "—  fix checksums before saving")
        else:
            self._set_status(f"Scalar '{patch.name}' write failed — out of range or needle missing")
        # Re-read every spinner from the ROM so the panel shows what was
        # actually written, and linked values that moved with it (review E5).
        self._w_patches.refresh_states()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_status(self, msg: str):
        self._status.showMessage(msg)

    def closeEvent(self, event):
        # Close only when nothing is lost: no edits, Discard, or a save that
        # actually succeeded.  A failed or cancelled save keeps the window
        # open (review E6).
        if not self._confirm_discard("closing"):
            event.ignore()
            return
        try:
            self._kwp_monitor.stop()
        except Exception:
            pass
        event.accept()


# ── Entry point ────────────────────────────────────────────────────────────────

def selftest() -> int:
    """
    Exit code for ``MESevenTool.exe --selftest``: 0 when the bundled data
    files load and the confirmed XDF tables resolve, 1 otherwise.  CI runs
    this against the built EXE so a build that silently lacks
    reference/xdf_tables.json (review F1) fails instead of shipping with
    every ROM on the PROVISIONAL fallback maps.
    """
    try:
        from meseventool.xdf import XDFLoader
        loader = XDFLoader()
        kfzw = loader.get("06A906032DL", "KFZW")
        if kfzw is None or kfzw.z.addr != 0x0120DD:
            print("selftest: XDF loaded but 06A906032DL KFZW not at 0x0120DD")
            return 1
        if not loader.part_numbers():
            print("selftest: XDF has no part numbers")
            return 1
        from meseventool import cdt
        dl = cdt.layout_for("40/1/ME7.5/3/4019.20//24b/Dst03o/280800")
        if dl is None or dl.address("CDTVFZ") != 0x013D34:
            print("selftest: reference/cdt_layouts.json missing or DL CDTVFZ not at 0x013D34")
            return 1
    except Exception as e:                   # noqa: BLE001 - report anything
        print(f"selftest: XDF data not available: {e}")
        return 1
    print(f"selftest: ok (MESevenTool {__version__}, "
          f"{len(loader.part_numbers())} XDF part numbers)")
    return 0


def main():
    if "--selftest" in sys.argv[1:]:
        sys.exit(selftest())

    if not _HAS_QT:
        print("PyQt5 not installed. Run: pip install PyQt5")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("MESevenTool")
    app.setApplicationVersion(__version__)

    rom_path = sys.argv[1] if len(sys.argv) > 1 else ""
    win = MESevenWindow(rom_path)
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
