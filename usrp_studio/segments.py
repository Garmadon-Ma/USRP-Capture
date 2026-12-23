"""On-demand access to the local 1024-sample IQ library."""
from dataclasses import dataclass
from datetime import datetime
import json
import hashlib
from pathlib import Path
import numpy as np
from .plan import validate_task
from .storage import file_hash
from .paths import app_folder

LENGTH = 1024
MODS = ("BPSK", "QPSK", "8PSK", "16PSK", "16QAM", "64QAM")
EMITTERS = tuple(f"T{i}" for i in range(3, 11))


def default_library():
    home = app_folder()
    folder = 'USRPStudio_Recovered_1024'
    for path in (home/'data'/folder, home.parent/folder, home.parent/'data'/folder):
        if (path/'manifest.json').is_file():
            return path
    return home/'data'/folder


DEFAULT_ROOT = default_library()
SPLITS = {"test": "测试集", "val": "验证集", "train": "训练集"}


def library(folder):
    root = Path(folder).resolve()
    doc = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if (doc["length"], doc["rate"], doc["kind"]) != (LENGTH, 400000, "recovered"):
        raise ValueError("请选择 400 kS/s、1024 点的 LabVIEW Recovered 切片目录")
    records = doc["records"]
    for r in records:
        if (r["tx"] not in EMITTERS or r["mod"] not in MODS or r["split"] not in SPLITS
                or not isinstance(r["count"], int) or r["count"] < 1
                or not (root / r["file"]).resolve().is_relative_to(root)):
            raise ValueError("切片索引格式错误")
    if not records:
        raise ValueError("切片索引为空")
    return records


def browser_records(root, *, skip=None):
    """Apply a local display offset without modifying the training manifest."""
    root = Path(root)
    records = library(root)
    settings = root / "识别切片" / "浏览配置.json"
    if skip is None and settings.is_file():
        doc = json.loads(settings.read_text(encoding="utf-8"))
        if doc["manifest_sha256"] != hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest():
            raise ValueError("识别切片与录制清单不匹配")
        skip = doc["skip_per_recording"]
    if skip is None:
        skip = 0
    if type(skip) is not int or skip < 0:
        raise ValueError("起始偏移无效")
    visible = [dict(row, start=skip, count=row["count"] - skip)
               for row in records if row["count"] > skip]
    if not visible:
        raise ValueError("没有可浏览的片段")
    return visible


def simulation_record(receipt):
    """Build a display-only index entry from one completed simulation."""
    doc = json.loads(receipt.read_bytes())
    if doc["status"] != "success" or doc["metadata"]["simulated"] is not True:
        raise ValueError("请选择已完成的模拟采集记录")
    task, meta = doc["task"], doc["metadata"]
    validate_task(task)
    name = meta["baseband_filename"]
    if Path(name).name != name or not name.lower().endswith(".npy"):
        raise ValueError("无效的采集文件名")
    path = receipt.parent / name
    info = next((f for f in doc["files"] if f["name"] == name), None)
    n = meta["baseband_samples"]
    if (not info or path.is_symlink() or path.stat().st_size != info["bytes"]
            or type(n) is not int or n != info["samples"] or n != round(task["rate"] * task["duration"])
            or meta["baseband_rate_sps"] != task["rate"]):
        raise ValueError("模拟数据与采集回执不匹配")
    if n < LENGTH:
        raise ValueError("录制不足 1024 点，请在数据页双击记录预览")
    return dict(split="simulation", mod=task["modulation"], task=task, file=path,
                stamp=datetime.fromisoformat(doc["finished_utc"]).astimezone(), count=n // LENGTH, start=0,
                size=info["bytes"], sha256=info["sha256"])


def simulation_records(folder):
    """Read only the small receipts. Never scan the IQ arrays just to populate the list."""
    rows = []
    for receipt in Path(folder).rglob("receipt.json"):
        try:
            rows.append(simulation_record(receipt))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            # Failed/interrupted runs and incomplete copies are not usable recordings.
            continue
    return sorted(rows, key=lambda r: (r["stamp"], r["file"]), reverse=True)


def simulation_file(path, records):
    """Associate a simulation or its byte-identical export with the actual recording settings."""
    path = Path(path).resolve()
    receipt = path.parent / "receipt.json"
    if receipt.is_file():
        row = simulation_record(receipt)
        if row["file"] == path:
            return row
    size = path.stat().st_size
    candidates = [r for r in records if r["size"] == size]
    if candidates:
        digest = file_hash(path)
        for r in candidates:
            if r["sha256"] == digest:
                return dict(r, file=path)
    raise ValueError("找不到匹配的模拟采集参数，请选择带有 receipt.json 的原始模拟 NPY 文件")


def locate_segment(records, number):
    """Resolve a one-based segment number without joining separate IQ recordings."""
    if number < 1:
        raise IndexError("片段序号越界")
    for row in records:
        if number <= row["count"]:
            return row, row.get("start", 0) + number - 1
        number -= row["count"]
    raise IndexError("片段序号越界")


def blocks(path):
    data = np.load(path, mmap_mode="r", allow_pickle=False)
    if not isinstance(data, np.ndarray):
        data.close()
        raise ValueError("请选择 NPY 文件")
    if np.iscomplexobj(data):
        if data.ndim == 1 and len(data) >= LENGTH:
            return data[:len(data)//LENGTH*LENGTH].reshape(-1, LENGTH)
        if data.ndim == 2 and data.shape[1] == LENGTH and len(data):
            return data
    elif data.dtype.kind in "fiu" and data.shape in ((2, LENGTH), (LENGTH, 2)):
        i, q = data if data.shape[0] == 2 else data.T
        return (i + 1j*q).reshape(1, LENGTH)
    raise ValueError("需要复数 I/Q 数组或 2 × 1024 的 I、Q 两通道")


def read_block(path, index):
    values = blocks(path)
    if not 0 <= index < len(values):
        raise ValueError("片段序号越界")
    z = np.array(values[index], dtype=np.complex64)
    if not np.isfinite(z).all():
        raise ValueError("数据包含无效数值")
    return z


@dataclass(frozen=True)
class ConstellationWindow:
    samples: np.ndarray
    first: int  # zero-based block number in the recording
    count: int

    @property
    def symbols(self):
        # Recovered frame lengths preserve the symbol sampling instant.
        return self.samples[::16]

    def display_symbols(self, modulation, tx=None):
        """Keep the measured Recovered symbols separate from any display rotation."""
        if modulation == "BPSK" and tx == "T5":
            # Squaring removes BPSK's sign ambiguity. Rotate the entire window
            # onto the Q axis without changing relative phases or amplitudes.
            points = self.symbols.astype(np.complex128)
            axis = np.sum(points**2)
            if abs(axis) > 0:
                return points * np.exp(-0.5j * np.angle(-axis))
        if modulation != "64QAM":
            return self.symbols
        return _align_qam64_preview(self.samples)


def _align_qam64_preview(samples):
    """Remove residual linear phase per Recovered frame, for plotting only."""
    wave = np.asarray(samples, dtype=np.complex128)
    symbols = wave[::16]
    result = symbols.copy()
    if len(symbols) < 32:
        return result

    # LabVIEW resets between short frames, not at the 1024-sample file cuts.
    # Detect jumps at symbol boundaries using the otherwise smooth 16x waveform.
    changes = np.abs(np.diff(wave, n=3))
    edges = np.arange(16, len(wave)-3, 16)
    jumps = np.maximum(changes[edges-2], changes[edges-1])
    # A waveform may also have regular changes in slope at every symbol.
    threshold = max(18*np.median(changes), 4*np.median(jumps), 1e-8)
    cuts = edges[jumps > threshold] // 16
    bounds = np.r_[0, cuts, len(symbols)]
    for start, end in zip(bounds[:-1], bounds[1:]):
        frame = symbols[start:end]
        if len(frame) < 32:
            continue
        # Square QAM has fourfold symmetry. Emphasize outer symbols for
        # the carrier estimate only. All displayed amplitudes stay untouched.
        harmonic = -frame**4 * np.abs(frame)**4
        nfft = 2048
        spectrum = np.abs(np.fft.fft(harmonic, nfft))
        peak = spectrum.argmax()
        strength = spectrum[peak]
        # Retain the input when the peak is weak or already phase aligned.
        if (strength <= max(.45*np.abs(harmonic).sum(), 2.4*np.linalg.norm(harmonic))
                or harmonic.real.sum() >= .9*strength):
            continue
        signed_bin = (peak + nfft//2) % nfft - nfft//2
        slope = (2*np.pi*signed_bin/nfft) * np.arange(len(frame))
        phase = np.angle(np.sum(harmonic * np.exp(-1j*slope)))
        result[start:end] = frame * np.exp(-.25j*(phase+slope))
    return result


def read_window(path, index, *, start=0):
    """Return one IQ block and its 16-block constellation interval in one recording."""
    values = blocks(path)
    if not 0 <= start <= index < len(values):
        raise ValueError("片段序号越界")
    count = min(16, len(values) - start)
    first = max(start, min(index - count//2, len(values) - count))
    end = first + count
    samples = np.array(values[first:end], dtype=np.complex64).ravel()
    if not np.isfinite(samples).all():
        raise ValueError("数据包含无效数值")
    block = samples.reshape(count, LENGTH)[index-first].copy()
    return block, ConstellationWindow(samples, first, count)


