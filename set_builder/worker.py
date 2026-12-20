"""Background build and post-build verification QThread worker."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import time
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

from korg_pa.bank_names import read_favorite_bank_names, write_favorite_bank_names
from korg_pa.editor import (
    ImportPadsOp,
    ImportPerformancesOp,
    ImportStylesOp,
    RenamePadOp,
    RenamePerfOp,
    RenameStyleOp,
    commit_edit_session,
)
from korg_pa.merger import apply_style_sts_overrides
from korg_pa.validator import verify_built_set

from .i18n import tr
from .models import DEFAULT_SETS_ROOT, load_set_items
import re as _re

_PROGRESS_STATIC_MAP = {
    "קורא RAM.KMP...": "progress.read_kmp",
    "קורא פאדים ו-SongBook...": "progress.read_pads",
    "הושלם פענוח המבנה": "progress.parse_done",
    "טוען גרף תלויות של סט המקור...": "progress.merge_load_donor",
    "מכין בסיס עבודה...": "progress.merge_prepare_base",
    "מעבד מקצבים, Performances ופאדים...": "progress.merge_process_items",
    "כותב בנקים (Style / Perf / Pad / Sound) ו-RAM.KMP...": "progress.merge_write_banks",
    "אורז וכותב דגימות PCM...": "progress.merge_write_pcm",
    "כתיבת ה-PCM הושלמה.": "progress.merge_pcm_done",
}

_PROGRESS_RATIO_PATTERNS = (
    (_re.compile(r"^קורא PCM \((\d+)/(\d+)\)\.\.\.$"), "progress.read_pcm"),
    (_re.compile(r"^קורא סאונדים \((\d+)/(\d+)\)\.\.\.$"), "progress.read_sounds"),
    (_re.compile(r"^קורא Performances \((\d+)/(\d+)\)\.\.\.$"), "progress.read_perfs"),
    (_re.compile(r"^קורא מקצבים \((\d+)/(\d+)\)\.\.\.$"), "progress.read_styles"),
)


def translate_progress_message(msg: str) -> str:
    """Translate core `korg_pa` progress messages without modifying the core engine."""
    key = _PROGRESS_STATIC_MAP.get(msg)
    if key is not None:
        return tr(key)
    for pat, pkey in _PROGRESS_RATIO_PATTERNS:
        m = pat.match(msg)
        if m:
            return tr(pkey, idx=m.group(1), total=m.group(2))
    return msg


class LoadSetWorker(QThread):
    """Background worker that parses a .SET folder and reports throttled progress."""

    progress = pyqtSignal(int, int, str)
    finished_set = pyqtSignal(str, object, object, object, object, object)
    failed = pyqtSignal(str)

    def __init__(self, set_dir: Path, set_name: str) -> None:
        super().__init__()
        self._set_dir = set_dir
        self._set_name = set_name

    def run(self) -> None:
        last_emit_ts = 0.0
        last_pct = -1

        def _on_progress(cur: int, total: int, msg: str) -> None:
            nonlocal last_emit_ts, last_pct
            now = time.monotonic()
            if cur >= total or cur != last_pct and (now - last_emit_ts >= 0.03 or cur == 0):
                last_emit_ts = now
                last_pct = cur
                self.progress.emit(cur, total, translate_progress_message(msg))

        try:
            styles, perfs, pads = load_set_items(
                self._set_dir, set_name=self._set_name, progress_cb=_on_progress
            )
            bank_names = read_favorite_bank_names(self._set_dir)
            self.finished_set.emit(self._set_name, self._set_dir.resolve(), styles, perfs, pads, bank_names)
        except Exception as exc:
            self.failed.emit(tr("dialog.load_set.worker_error", sn=self._set_name, exc=exc))


class BuildWorker(QThread):
    progress_changed = pyqtSignal(int, int, str)
    finished_report = pyqtSignal(bool, str)

    def __init__(
        self,
        out_dir: Path,
        source_map: Dict[str, Path],
        style_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]],
        style_sts_masks: Dict[str, List[Optional[Tuple[str, ...]]]],
        perf_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]],
        pad_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]], List[Optional[int]]]],
        style_renames: Optional[List[Tuple[str, int, str]]] = None,
        perf_renames: Optional[List[Tuple[str, int, str]]] = None,
        pad_renames: Optional[List[Tuple[str, int, str]]] = None,
        target_bank_names: Optional[Dict[str, str]] = None,
        sts_overrides_by_perf_set: Optional[Dict[str, List[Tuple[str, int, str, str, int]]]] = None,
        style_tempos: Optional[Dict[str, List[Optional[int]]]] = None,
        pad_volume_scales: Optional[Dict[str, List[Optional[int]]]] = None,
    ) -> None:
        super().__init__()
        self._out_dir = out_dir
        self._source_map = source_map
        self._style_ops = style_ops
        self._style_sts_masks = style_sts_masks
        self._perf_ops = perf_ops
        self._pad_ops = pad_ops
        self._style_renames = style_renames or []
        self._perf_renames = perf_renames or []
        self._pad_renames = pad_renames or []
        self._target_bank_names = target_bank_names or {}
        self._sts_overrides_by_perf_set = sts_overrides_by_perf_set or {}
        self._style_tempos = style_tempos or {}
        self._pad_volume_scales = pad_volume_scales or {}

    def run(self) -> None:
        buf = io.StringIO()
        try:
            pending_ops = []
            for sn, (src_refs, dst_refs) in self._style_ops.items():
                if src_refs:
                    masks = self._style_sts_masks.get(sn)
                    tempos = self._style_tempos.get(sn)
                    pending_ops.append(
                        ImportStylesOp(
                            donor_dir=self._source_map[sn],
                            style_refs=tuple(src_refs),
                            target_slots=tuple(dst_refs),
                            style_sts_masks=tuple(masks) if masks else None,
                            style_tempos=tuple(tempos) if tempos else None,
                        )
                    )
            for sn, (src_refs, dst_refs) in self._perf_ops.items():
                if src_refs:
                    pending_ops.append(
                        ImportPerformancesOp(
                            donor_dir=self._source_map[sn],
                            perf_refs=tuple(src_refs),
                            target_slots=tuple(dst_refs),
                        )
                    )
            for sn, (src_refs, dst_refs, vols) in self._pad_ops.items():
                if src_refs:
                    scales = self._pad_volume_scales.get(sn)
                    pending_ops.append(
                        ImportPadsOp(
                            donor_dir=self._source_map[sn],
                            pad_refs=tuple(src_refs),
                            target_slots=tuple(dst_refs),
                            pad_volumes=tuple(vols),
                            pad_volume_scales=tuple(scales) if scales else (),
                        )
                    )

            for bf, sl, nm in self._style_renames:
                pending_ops.append(RenameStyleOp(bf, sl, nm))
            for bf, sl, nm in self._perf_renames:
                pending_ops.append(RenamePerfOp(bf, sl, nm))
            for bf, sl, nm in self._pad_renames:
                pending_ops.append(RenamePadOp(bf, sl, nm))

            def _on_progress(cur: int, total: int, msg: str) -> None:
                scaled = int(75 * cur / max(1, total))
                self.progress_changed.emit(scaled, 100, translate_progress_message(msg))

            report = commit_edit_session(
                base_dir=None,
                pending_ops=pending_ops,
                out_dir=self._out_dir,
                progress_cb=_on_progress,
            )
            self.progress_changed.emit(77, 100, tr("worker.build_updating_sts"))
            for perf_sn, ov_list in self._sts_overrides_by_perf_set.items():
                if ov_list:
                    apply_style_sts_overrides(report.output_dir, self._source_map[perf_sn], ov_list)
            if self._target_bank_names:
                write_favorite_bank_names(report.output_dir, self._target_bank_names)

            self.progress_changed.emit(82, 100, tr("worker.build_verifying"))
            expected_style_names = {(bf.upper(), sl): nm for bf, sl, nm in self._style_renames}
            expected_perf_names = {(bf.upper(), sl): nm for bf, sl, nm in self._perf_renames}
            sts_override_sections: Dict[Tuple[str, int], Set[str]] = {}
            for ov_list in self._sts_overrides_by_perf_set.values():
                for tgt_bank, tgt_slot, sts_sec, _p_bf, _p_sl in ov_list:
                    sts_override_sections.setdefault((tgt_bank.upper(), tgt_slot), set()).add(sts_sec)
            with contextlib.redirect_stdout(buf):
                ok = verify_built_set(
                    report.output_dir,
                    self._source_map,
                    DEFAULT_SETS_ROOT,
                    self._style_ops,
                    self._pad_ops,
                    style_sts_masks=self._style_sts_masks,
                    perf_ops=self._perf_ops,
                    expected_style_names=expected_style_names or None,
                    expected_perf_names=expected_perf_names or None,
                    sts_override_sections=sts_override_sections or None,
                )
            n_styles = sum(len(v[0]) for v in self._style_ops.values())
            n_perfs = sum(len(v[0]) for v in self._perf_ops.values())
            n_pads = sum(len(v[0]) for v in self._pad_ops.values())
            if ok:
                summary = tr(
                    "worker.build_success_report",
                    out_dir=report.output_dir,
                    styles=n_styles,
                    perfs=n_perfs,
                    pads=n_pads,
                )
            else:
                summary = tr("worker.build_verify_failed", details=buf.getvalue().strip())
            self.progress_changed.emit(
                100, 100, tr("worker.build_done_ok") if ok else tr("worker.build_done_fail")
            )
            self.finished_report.emit(ok, summary)
        except Exception as exc:
            self.finished_report.emit(False, tr("worker.build_error", exc=exc))
