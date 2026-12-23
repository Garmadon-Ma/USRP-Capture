from pathlib import Path

from PySide6 import QtCore, QtWidgets as W
import numpy as np

from .editors import CenteredCombo
from .icons import IconButton
from .segments import (DEFAULT_ROOT, SPLITS, EMITTERS, MODS, browser_records, read_window,
                       locate_segment, simulation_records, simulation_file)


def combo(title):
    widget = CenteredCombo()
    widget.setAccessibleName(title)
    widget.setToolTip(title)
    widget.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToContents)
    return widget


def number_box():
    widget = W.QSpinBox()
    widget.setRange(1, 1)
    widget.setKeyboardTracking(False)
    widget.setPrefix("第 ")
    widget.setSuffix(" 段")
    widget.setMinimumWidth(122)
    widget.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    return widget


def caption(text, style="Muted"):
    widget = W.QLabel(text)
    widget.setObjectName(style)
    widget.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    return widget


class SegmentBar(W.QWidget):
    selected = QtCore.Signal(object, object)
    error = QtCore.Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Row")
        self.root = DEFAULT_ROOT
        self.rows = []
        self.capture_root = None
        self.data = self.path = self.constellation_window = None
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.split = combo("数据集")
        self.mod = combo("调制方式")
        self.tx = combo("辐射源")
        self.matches = []
        self.current_row = None
        self.file_index = 0
        self.index = number_box()
        self.index.setEnabled(False)
        self.prev = IconButton("prev", "上一段", self.index.stepDown)
        self.next = IconButton("next", "下一段", self.index.stepUp)
        self.total = caption("")
        self.export = IconButton("export", "导出当前 1024 点", self.save)
        self.browse = IconButton("folder", "打开 NPY 或切片库", self.choose)
        for control in (self.prev, self.next, self.export):
            control.setEnabled(False)
        for widget in (self.browse, self.split, self.mod, self.tx, self.prev,
                       self.index, self.next, self.total, self.export):
            layout.addWidget(widget)
        self.split.currentIndexChanged.connect(self.change_source)
        self.mod.currentIndexChanged.connect(self.change_modulation)
        self.tx.currentIndexChanged.connect(self.filter)
        self.index.valueChanged.connect(self.refresh)

    def choose(self):
        name, _ = W.QFileDialog.getOpenFileName(
            self, "打开本地切片", str(self.capture_root or self.root),
            "NumPy (*.npy);;切片库 (manifest.json)")
        if not name:
            return
        path = Path(name)
        if path.name.lower() == "manifest.json":
            self.load(path.parent)
            return
        try:
            if path.suffix.lower() != ".npy":
                raise ValueError("请选择 NPY 文件或切片库的 manifest.json")
            # An original recording has a receipt. Only exported copies need a lookup.
            records = []
            if self.capture_root and not (path.parent / "receipt.json").is_file():
                records = simulation_records(self.capture_root / "SIMULATION")
            row = simulation_file(path, records)
            data, context = read_window(row["file"], 0)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            W.QMessageBox.warning(self, "无法打开本地切片", str(exc))
            return
        self._show_library(False)
        self.browse.setToolTip(str(row["file"]))
        self._set_range([row], 1)
        self._show_block(row, 0, data, context)

    def _show_library(self, visible):
        for box in (self.split, self.mod, self.tx):
            box.setVisible(visible)

    def open_sources(self, output):
        self.capture_root = Path(output).resolve() if output else None
        self._show_library(True)
        self.browse.setToolTip("打开 NPY 或切片库")
        if not self.rows and (self.root / "manifest.json").is_file():
            self.load(self.root, inline_error=True)
        elif self.rows:
            if self.matches and self.matches[0]["split"] == "simulation":
                self.filter()
            else:
                self.refresh()
        else:
            self._show_library(False)
            self._set_range([], 1)
            self.current_row = self.data = self.path = self.constellation_window = None
            self.total.clear()

    def load(self, root, *, inline_error=False):
        try:
            rows = browser_records(root)
        except Exception as e:
            if inline_error:
                self.error.emit(str(e))
            else:
                W.QMessageBox.warning(self, "切片目录不可用", str(e))
            return
        self.root, self.rows = Path(root), rows
        self._show_library(True)
        self.browse.setToolTip("打开 NPY 或切片库")
        items = [(label, key) for key, label in SPLITS.items() if any(r["split"] == key for r in rows)]
        self._fill(self.split, items)
        self.change_source()

    @staticmethod
    def _fill(box, items, selected=None):
        with QtCore.QSignalBlocker(box):
            box.clear()
            for label, key in items:
                box.addItem(label, key)
            if selected is not None and box.findData(selected) >= 0:
                box.setCurrentIndex(box.findData(selected))

    def change_source(self):
        split = self.split.currentData()
        keys = [m for m in MODS if any(r["mod"] == m and r["split"] == split for r in self.rows)]
        self._fill(self.mod, [(m,m) for m in keys], self.mod.currentData())
        self.change_modulation()

    def change_modulation(self):
        split, mod = self.split.currentData(), self.mod.currentData()
        keys = [tx for tx in EMITTERS if any(r["mod"] == mod and r["tx"] == tx and r["split"] == split
                                              for r in self.rows)]
        self._fill(self.tx, [(tx,tx) for tx in keys], self.tx.currentData())
        self.filter()

    def filter(self):
        rows = [r for r in self.rows if r["split"] == self.split.currentData()
                and r["mod"] == self.mod.currentData() and r["tx"] == self.tx.currentData()]
        rows.sort(key=lambda r: (r["repeat"], r["stamp"], r["file"]))
        number = 1 if not rows or rows[0]["start"] else (rows[0]["count"]+1)//2
        self._set_range(rows, number)
        self.refresh()

    def _set_range(self, rows, number):
        self.matches = rows
        n = sum(r["count"] for r in rows)
        self.index.setEnabled(n > 0)
        with QtCore.QSignalBlocker(self.index):
            self.index.setRange(1, max(1, n))
            self.index.setValue(number)
        self.total.setText(f"/ {n:,}")
        self.export.setEnabled(False)
        self.prev.setEnabled(number > 1)
        self.next.setEnabled(number < n)

    def refresh(self):
        self.export.setEnabled(False)
        self.current_row = None
        self.path = self.data = self.constellation_window = None
        if not self.matches:
            self.error.emit("没有匹配的采集记录")
            return
        try:
            row, index = locate_segment(self.matches, self.index.value())
            data, context = read_window(self.root / row["file"], index, start=row["start"])
        except Exception as e:
            self.error.emit(str(e))
            return
        self._show_block(row, index, data, context)

    def _show_block(self, row, index, data, context):
        self.path = self.root / row["file"]
        self.data, self.constellation_window = data, context
        self.current_row = row
        self.file_index = index
        self.prev.setEnabled(self.index.value() > 1)
        self.next.setEnabled(self.index.value() < self.index.maximum())
        self.export.setEnabled(True)
        self.selected.emit(self.data, row)

    def save(self):
        row = self.current_row
        if row is None:
            return
        source = row.get("tx", "IQ")
        name = f'{row["split"]}_{row["mod"]}_{source}_{self.path.stem}_{self.index.value():05d}.npy'
        target = W.QFileDialog.getSaveFileName(self, "导出单段", name, "NumPy (*.npy)")[0]
        if target:
            try:
                path = Path(target if target.endswith(".npy") else target + ".npy").resolve()
                if path == self.path.resolve() or path in {(self.root / r["file"]).resolve() for r in self.rows}:
                    raise ValueError("不能覆盖切片库中的采集记录")
                np.save(path, self.data, allow_pickle=False)
            except Exception as e:
                W.QMessageBox.warning(self, "导出失败", str(e))


def segment_task(modulation, tx=None):
    return dict(modulation=modulation, tx=tx, rate=400000, local_segment=True,
                sps=16, alpha=.5, filter_span=4)


