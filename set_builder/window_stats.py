"""RAM calculation, slot resolution, Perf lookup, and preview refresh helpers for SetBuilderMvpWindow."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu

from korg_pa.merger import PAD_BANK_IDS, PERF_BANK_IDS
from korg_pa.pcm import PA600_MAX_PCM_BYTES

from .clipboard_ops import SelectionKey
from .i18n import tr
from .models import STS_SECTIONS, BuilderItem, SelectedEntry
from .organ_preview import KindSlotsMap, PreviewSlotInfo
from .perf_picker_dialog import PerfChoice


class WindowStatsMixin:
    """Slot resolution, RAM budget calculation, Perf choice sync, and LCD preview refresh."""

    def _perf_lookup(self) -> Dict[Tuple[str, str, int], BuilderItem]:
        out: Dict[Tuple[str, str, int], BuilderItem] = {}
        for sn, kinds in self._source_items.items():
            for it in kinds.get("perf", ()):
                out[(sn, it.bank_file.upper(), it.slot_index)] = it
        return out

    def _sync_perf_choices(self, resolved_dsts: Optional[Dict[Tuple[str, str, int], Tuple[str, int]]] = None) -> None:
        tabs_data: List[Tuple[str, List[PerfChoice]]] = []
        final_perfs: List[PerfChoice] = []
        if resolved_dsts is None:
            resolved_dsts, _ = self._resolve_final_slots()
        for key, entry in self._selections.items():
            if key[1] == "perf" and entry.item.format_name == "PerfV1.0":
                dst_b, dst_sl = resolved_dsts.get(key, (entry.dst_bank, entry.dst_slot))
                final_perfs.append(
                    (
                        key[0],
                        entry.item.bank_file.upper(),
                        entry.item.slot_index,
                        entry.effective_name(),
                        dst_b.upper(),
                        dst_sl,
                    )
                )
        tabs_data.append((tr("common.final_set"), final_perfs))
        for sn, kinds in self._source_items.items():
            sn_perfs = [
                (sn, it.bank_file.upper(), it.slot_index, it.name)
                for it in kinds.get("perf", ())
                if it.format_name == "PerfV1.0"
            ]
            tabs_data.append((sn, sn_perfs))
        self._organ_preview.set_perf_choices(tabs_data)
        for pw in self._source_previews.values():
            pw.set_perf_choices(tabs_data)

    @staticmethod
    def _format_sounds_summary(item: BuilderItem, enabled_sts: Optional[Tuple[str, ...]] = None) -> str:
        if item.section_deps:
            parts: List[str] = []
            allowed = {"Accompany", *(enabled_sts or STS_SECTIONS)}
            for sec in ("Accompany", *STS_SECTIONS):
                if sec not in allowed:
                    continue
                sd = item.section_deps.get(sec)
                if sd and sd.sound_names:
                    parts.append(f"<b>{sec}:</b> {', '.join(sd.sound_names[:4])}")
            return "<br>".join(parts) if parts else tr("common.factory_rom_only")
        n_snd, n_dk = len(item.sound_keys), len(item.dk_keys)
        if n_snd or n_dk:
            return f"User Sounds: {n_snd} | DrumKits: {n_dk}"
        return tr("common.factory_rom_only")

    def _resolve_final_slots(
        self,
    ) -> Tuple[
        Dict[Tuple[str, str, int], Tuple[str, int]],
        Set[Tuple[str, str, int]],
    ]:
        """Return resolved (dst_bank, dst_slot) for every selected entry + set of conflicting keys."""
        resolved: Dict[Tuple[str, str, int], Tuple[str, int]] = {}
        conflicts: Set[Tuple[str, str, int]] = set()

        for kind, bank_ids, slots_per_bank, auto_reloc in (
            ("style", (), 40, False),
            ("perf", list(PERF_BANK_IDS), 40, self._auto_relocate_perfs),
            ("pad", list(PAD_BANK_IDS), 32, self._auto_relocate_pads),
        ):
            by_slot: Dict[Tuple[str, int], List[Tuple[str, str, int]]] = defaultdict(list)
            used: Set[Tuple[str, int]] = set()
            for key, entry in self._selections.items():
                if key[1] != kind:
                    continue
                dst = (entry.dst_bank.upper(), entry.dst_slot)
                if auto_reloc and dst in used:
                    reloc = next(
                        (
                            (bf, sl)
                            for bf in [dst[0], *(f for f in bank_ids if f != dst[0])]
                            for sl in range(slots_per_bank)
                            if (bf, sl) not in used
                        ),
                        None,
                    )
                    if reloc is not None:
                        dst = reloc
                used.add(dst)
                resolved[key] = dst
                by_slot[dst].append(key)
            for keys_at_slot in by_slot.values():
                if len(keys_at_slot) > 1:
                    conflicts.update(keys_at_slot)
        return resolved, conflicts

    def _recalculate_stats(self) -> None:
        pcm_by_hash: Dict[bytes, int] = {}
        pcm_ref_count: Dict[bytes, int] = defaultdict(int)
        sounds: Set[Tuple[str, int, int]] = set()
        dks: Set[Tuple[str, int, int]] = set()
        selected_counts = {"style": 0, "perf": 0, "pad": 0}
        perf_lookup = self._perf_lookup()

        for key, entry in self._selections.items():
            selected_counts[key[1]] += 1
            p_map, s_keys, d_keys = entry.deps(perf_lookup)
            pcm_by_hash.update(p_map)
            for h in p_map:
                pcm_ref_count[h] += 1
            sounds.update(s_keys)
            dks.update(d_keys)

        resolved_dsts, conflicts = self._resolve_final_slots()

        total_bytes = sum(pcm_by_hash.values())
        mib = total_bytes / (1024 * 1024)
        limit_mib = PA600_MAX_PCM_BYTES / (1024 * 1024)
        ratio = min(1.0, total_bytes / max(1, PA600_MAX_PCM_BYTES))
        self._ram_bar.setValue(int(ratio * 1000))
        self._ram_bar.setFormat(f"{mib:.2f} / {limit_mib:.2f} MiB")
        color = "#EF4444" if total_bytes > PA600_MAX_PCM_BYTES else ("#F59E0B" if ratio >= 0.85 else "#10B981")
        self._apply_ram_bar_style(color)

        self._stats_lbl.setText(
            tr(
                "status.summary_bar",
                styles=selected_counts["style"],
                perfs=selected_counts["perf"],
                pads=selected_counts["pad"],
            )
            + f"\u2066Sounds: {len(sounds)}/256\u2069 | "
            f"\u2066DrumKits: {len(dks)}/128\u2069"
        )

        blocking_conflicts = len(conflicts)
        if blocking_conflicts:
            self._collision_btn.setText(tr("status.collisions_btn", count=blocking_conflicts))
            self._collision_btn.setStyleSheet(
                "color: #F87171; font-size: 11px; font-weight: 700; border: none; padding: 0 4px;"
            )
            c_menu = QMenu(self._collision_btn)
            sorted_conflicts = sorted(
                conflicts,
                key=lambda k: (k[1], resolved_dsts[k][0], resolved_dsts[k][1], self._selections[k].effective_name()),
            )
            for c_key in sorted_conflicts:
                c_entry = self._selections[c_key]
                c_bf, c_sl = resolved_dsts[c_key]
                c_page, c_pos = c_sl // 8, (c_sl % 8) + 1
                act = c_menu.addAction(
                    f"[{c_key[1]}] {c_bf} P{c_page + 1} #{c_pos} — {c_entry.effective_name()}"
                )
                act.triggered.connect(
                    lambda _chk=False, k=c_key[1], bf=c_bf, pg=c_page, off=c_sl % 8: self._jump_to_target_slot(
                        k, bf, pg, off
                    )
                )
            self._collision_btn.setMenu(c_menu)
        else:
            self._collision_btn.setMenu(None)
            self._collision_btn.setText(tr("status.no_collisions"))
            self._collision_btn.setStyleSheet(
                "color: #34D399; font-size: 11px; font-weight: 700; border: none; padding: 0 4px;"
            )

        self._btn_build.setEnabled(
            sum(selected_counts.values()) > 0
            and total_bytes <= PA600_MAX_PCM_BYTES
            and len(sounds) <= 256
            and len(dks) <= 128
            and blocking_conflicts == 0
            and self._worker is None
            and self._load_worker is None
        )

        self._sync_perf_choices(resolved_dsts)
        self._refresh_all_previews(pcm_ref_count, resolved_dsts)

    def _refresh_all_previews(
        self,
        pcm_ref_count: Dict[bytes, int],
        resolved_dsts: Dict[Tuple[str, str, int], Tuple[str, int]],
    ) -> None:
        mib_div = 1024 * 1024
        perf_lookup = self._perf_lookup()

        @staticmethod
        def _build_style_breakdown(
            it: BuilderItem,
            overrides: Dict[str, Tuple[str, str, int]],
        ) -> Tuple[Optional[float], Dict[str, Tuple[float, List[Tuple[str, float]]]]]:
            if it.kind != "style":
                return None, {}
            acc = it.section_deps.get("Accompany")
            acc_mb = (sum(acc.pcm_hashes.values()) / mib_div) if acc else 0.0
            bd: Dict[str, Tuple[float, List[Tuple[str, float]]]] = {}
            for sec in STS_SECTIONS:
                ov = overrides.get(sec)
                sd = None
                if ov is not None:
                    p_item = perf_lookup.get(ov)
                    if p_item is not None:
                        sd = p_item.section_deps.get("Keyboard") or next(iter(p_item.section_deps.values()), None)
                if sd is None:
                    sd = it.section_deps.get(sec)
                if sd is not None:
                    sec_mb = sum(sd.pcm_hashes.values()) / mib_div
                    snd_list = [(sn_lbl, sd.sound_sizes.get(sn_lbl, 0) / mib_div) for sn_lbl in sd.sound_names]
                    bd[sec] = (sec_mb, snd_list)
            return acc_mb, bd

        # 1. Refresh Target ("הסט הסופי") preview
        self._target_entry_keys = []
        target_slots: Dict[str, KindSlotsMap] = {"style": defaultdict(list), "perf": defaultdict(list), "pad": defaultdict(list)}
        for key, entry in self._selections.items():
            target_idx = len(self._target_entry_keys)
            self._target_entry_keys.append(key)
            p_map, _, _ = entry.deps(perf_lookup)
            raw_mb = sum(p_map.values()) / mib_div
            net_mb = sum(sz for h, sz in p_map.items() if pcm_ref_count.get(h, 0) == 1) / mib_div
            dst = resolved_dsts[key]
            it = entry.item
            acc_mb, sts_bd = _build_style_breakdown(it, entry.sts_overrides)
            target_slots[key[1]][dst].append(
                PreviewSlotInfo(
                    item_index=target_idx,
                    name=entry.effective_name(),
                    orig_name=it.name,
                    source_set=it.set_name,
                    source_loc=f"{it.bank_label} | {it.page_label} | {it.pos_num}",
                    pcm_hashes=p_map,
                    raw_mb=raw_mb,
                    net_mb=net_mb,
                    sounds_summary=self._format_sounds_summary(it, entry.sts_mask if it.kind == "style" else None),
                    is_selected=True,
                    dst_bank=dst[0],
                    dst_slot=dst[1],
                    sts_mask=entry.sts_mask,
                    format_name=it.format_name,
                    sts_names=dict(it.sts_names),
                    sts_overrides=dict(entry.sts_overrides),
                    tempo=entry.tempo_override if entry.tempo_override is not None else it.tempo,
                    default_tempo=it.tempo,
                    pad_volume_pct=entry.pad_volume_pct,
                    accompaniment_raw_mb=acc_mb,
                    sts_breakdown=sts_bd,
                )
            )
        self._organ_preview.update_preview(
            {k: dict(v) for k, v in target_slots.items()},
            dict(self._target_bank_names),
            target_pcm_ref_count=pcm_ref_count,
        )
        occupied_by_kind: Dict[str, Set[Tuple[str, int]]] = {
            k: set(v.keys()) for k, v in target_slots.items()
        }
        self._organ_preview.set_occupied_target_slots(
            occupied_by_kind,
            target_bank_names=self._target_bank_names,
        )

        # 2. Refresh each Source .SET tab
        first_sel_by_base: Dict[Tuple[str, str, int], SelectedEntry] = {}
        for k, entry in self._selections.items():
            base = (k[0], k[1], k[2])
            if base not in first_sel_by_base:
                first_sel_by_base[base] = entry
        for sn, src_widget in self._source_previews.items():
            src_slots: Dict[str, KindSlotsMap] = {"style": defaultdict(list), "perf": defaultdict(list), "pad": defaultdict(list)}
            for kind, items in self._source_items.get(sn, {}).items():
                for idx, it in enumerate(items):
                    key = (sn, kind, idx)
                    sel = self._selections.get(key) or first_sel_by_base.get(key)
                    if sel is not None:
                        p_map, _, _ = sel.deps(perf_lookup)
                        net_mb = sum(sz for h, sz in p_map.items() if pcm_ref_count.get(h, 0) == 1) / mib_div
                        mask = sel.sts_mask
                        dst_b, dst_sl = sel.dst_bank, sel.dst_slot
                        ov_map = dict(sel.sts_overrides)
                    else:
                        mask = self._source_sts_prefs.get(key, STS_SECTIONS) if kind == "style" else STS_SECTIONS
                        p_map = it.deps_for_sts(mask)[0] if kind == "style" else it.pcm_hashes
                        net_mb = sum(sz for h, sz in p_map.items() if h not in pcm_ref_count) / mib_div
                        dst_b, dst_sl = None, None
                        ov_map = {}
                    acc_mb, sts_bd = _build_style_breakdown(it, ov_map)
                    src_slots[kind][(it.bank_file.upper(), it.slot_index)].append(
                        PreviewSlotInfo(
                            item_index=idx,
                            name=sel.effective_name() if sel is not None else it.name,
                            orig_name=it.name,
                            source_set=sn,
                            source_loc=f"{it.bank_label} | {it.page_label} | {it.pos_num}",
                            pcm_hashes=p_map,
                            raw_mb=sum(p_map.values()) / mib_div,
                            net_mb=net_mb,
                            sounds_summary=self._format_sounds_summary(it, mask if kind == "style" else None),
                            is_selected=sel is not None,
                            dst_bank=dst_b,
                            dst_slot=dst_sl,
                            sts_mask=mask,
                            format_name=it.format_name,
                            sts_names=dict(it.sts_names),
                            sts_overrides=ov_map,
                            tempo=(
                                sel.tempo_override
                                if (sel is not None and sel.tempo_override is not None)
                                else it.tempo
                            ),
                            default_tempo=it.tempo,
                            pad_volume_pct=sel.pad_volume_pct if sel is not None else 100,
                            accompaniment_raw_mb=acc_mb,
                            sts_breakdown=sts_bd,
                        )
                    )
            src_widget.update_preview(
                {k: dict(v) for k, v in src_slots.items()},
                dict(self._source_bank_names.get(sn, {})),
                target_pcm_ref_count=pcm_ref_count,
            )
            src_widget.set_occupied_target_slots(
                occupied_by_kind,
                target_bank_names=self._target_bank_names,
            )

    def _refresh_target_slot_metadata(self) -> None:
        """Sync tempo, pad_volume_pct, and name onto existing target PreviewSlotInfo entries."""
        for slots_map in self._organ_preview._slots_by_kind.values():
            for entries in slots_map.values():
                for info in entries:
                    if 0 <= info.item_index < len(self._target_entry_keys):
                        key = self._target_entry_keys[info.item_index]
                        entry = self._selections.get(key)
                        if entry is not None:
                            info.name = entry.effective_name()
                            info.tempo = (
                                entry.tempo_override
                                if entry.tempo_override is not None
                                else entry.item.tempo
                            )
                            info.pad_volume_pct = entry.pad_volume_pct
        self._organ_preview._refresh_view()
