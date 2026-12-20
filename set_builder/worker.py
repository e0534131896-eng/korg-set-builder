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

from .models import DEFAULT_SETS_ROOT, load_set_items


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
                self.progress.emit(cur, total, msg)

        try:
            styles, perfs, pads = load_set_items(
                self._set_dir, set_name=self._set_name, progress_cb=_on_progress
            )
            bank_names = read_favorite_bank_names(self._set_dir)
            self.finished_set.emit(self._set_name, self._set_dir.resolve(), styles, perfs, pads, bank_names)
        except Exception as exc:
            self.failed.emit(f"שגיאה בטעינת {self._set_name}: {exc}")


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
                self.progress_changed.emit(scaled, 100, msg)

            report = commit_edit_session(
                base_dir=None,
                pending_ops=pending_ops,
                out_dir=self._out_dir,
                progress_cb=_on_progress,
            )
            self.progress_changed.emit(77, 100, "מעדכן הגדרות STS ושמות בנקים...")
            for perf_sn, ov_list in self._sts_overrides_by_perf_set.items():
                if ov_list:
                    apply_style_sts_overrides(report.output_dir, self._source_map[perf_sn], ov_list)
            if self._target_bank_names:
                write_favorite_bank_names(report.output_dir, self._target_bank_names)

            self.progress_changed.emit(82, 100, "מאמת את תקינות הסט שנבנה...")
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
                summary = (
                    f"הסט נבנה ואומת בהצלחה!\n\n"
                    f"נתיב היעד: {report.output_dir}\n"
                    f"מקצבים: {n_styles} | צלילים (Perf): {n_perfs} | פאדים: {n_pads}"
                )
            else:
                summary = (
                    f"הבנייה הסתיימה אך אימות הסט נכשל:\n\n{buf.getvalue().strip()}"
                )
            self.progress_changed.emit(100, 100, "הבנייה והאימות הושלמו!" if ok else "אימות הסט נכשל")
            self.finished_report.emit(ok, summary)
        except Exception as exc:
            self.finished_report.emit(False, f"שגיאה בבניית הסט: {exc}")
