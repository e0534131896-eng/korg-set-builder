"""Direction-aware HTML rendering and RAM stat calculation helpers for PropertiesPanel."""

from __future__ import annotations

import html
from typing import Dict, List, Sequence, Tuple

from .i18n import is_rtl, tr
from .properties_widgets import PreviewSlotInfo


def ltr(val: object) -> str:
    escaped = html.escape(str(val))
    return f"<span dir='ltr'>\u2066{escaped}\u2069</span>" if is_rtl() else f"<span dir='ltr'>{escaped}</span>"


def rtl_doc(body_html: str) -> str:
    if is_rtl():
        return f"<div dir='rtl' style='text-align:right; color:#E5E7EB; line-height:1.45;'>{body_html}</div>"
    return f"<div dir='ltr' style='text-align:left; color:#E5E7EB; line-height:1.45;'>{body_html}</div>"


def kv_rows(rows: Sequence[Tuple[str, str]]) -> str:
    if is_rtl():
        # Qt QTextDocument does not mirror table columns reliably in dir='rtl',
        # so place value left and Hebrew label right in an explicit LTR table.
        trs = "".join(
            f"<tr>"
            f"<td align='left' dir='ltr' style='color:#E5E7EB; padding:3px 0; vertical-align:top;'>{v}</td>"
            f"<td width='12'></td>"
            f"<td align='right' dir='rtl' style='color:#9CA3AF; font-weight:700; padding:3px 0; white-space:nowrap; vertical-align:top;'>{k}:</td>"
            f"</tr>"
            for k, v in rows
        )
    else:
        trs = "".join(
            f"<tr>"
            f"<td align='left' dir='ltr' style='color:#9CA3AF; font-weight:700; padding:3px 0; white-space:nowrap; vertical-align:top;'>{k}:</td>"
            f"<td width='12'></td>"
            f"<td align='left' dir='ltr' style='color:#E5E7EB; padding:3px 0; vertical-align:top;'>{v}</td>"
            f"</tr>"
            for k, v in rows
        )
    return f"<table dir='ltr' width='100%' cellspacing='0' cellpadding='2' style='border-collapse:collapse;'>{trs}</table>"


def slot_list_table(entries_by_pos: Sequence[Sequence[PreviewSlotInfo]], include_selected_mark: bool = False) -> str:
    """Render an aligned 3-column slot list mirroring column order for RTL vs LTR."""
    rtl = is_rtl()
    rows: List[str] = []
    for i, entries in enumerate(entries_by_pos):
        num_bg = "#374151" if entries else "#272B33"
        num_fg = "#E5E7EB" if entries else "#6B7280"
        badge = (
            f"<td width='28' align='center' style='padding:3px 0; vertical-align:middle;'>"
            f"<span style='background:{num_bg}; color:{num_fg}; font-size:10px; font-weight:700; "
            f"padding:1px 5px;'>{i + 1:02d}</span></td>"
        )
        if not entries:
            empty_lbl = tr("common.empty")
            if rtl:
                rows.append(
                    f"<tr>"
                    f"<td align='left' style='padding:3px 0;'></td>"
                    f"<td align='right' dir='rtl' style='color:#6B7280; padding:3px 6px; font-size:12px;'>{empty_lbl}</td>"
                    f"{badge}</tr>"
                )
            else:
                rows.append(
                    f"<tr>{badge}"
                    f"<td align='left' dir='ltr' style='color:#6B7280; padding:3px 6px; font-size:12px;'>{empty_lbl}</td>"
                    f"<td align='right' style='padding:3px 0;'></td></tr>"
                )
        elif len(entries) == 1:
            e = entries[0]
            name_color = "#34D399" if (include_selected_mark and e.is_selected) else "#E5E7EB"
            mark = "✓ " if (include_selected_mark and e.is_selected) else ""
            if rtl:
                rows.append(
                    f"<tr>"
                    f"<td align='left' dir='ltr' style='color:#9CA3AF; padding:3px 4px 3px 0; font-size:11px; white-space:nowrap;'>"
                    f"{ltr(e.source_set)}</td>"
                    f"<td align='right' dir='ltr' style='color:{name_color}; font-weight:600; padding:3px 6px; font-size:12px;'>"
                    f"{mark}{ltr(e.name)}</td>"
                    f"{badge}</tr>"
                )
            else:
                rows.append(
                    f"<tr>{badge}"
                    f"<td align='left' dir='ltr' style='color:{name_color}; font-weight:600; padding:3px 6px; font-size:12px;'>"
                    f"{mark}{ltr(e.name)}</td>"
                    f"<td align='right' dir='ltr' style='color:#9CA3AF; padding:3px 0 3px 4px; font-size:11px; white-space:nowrap;'>"
                    f"{ltr(e.source_set)}</td></tr>"
                )
        else:
            col_lbl = tr("props.collision_count", count=len(entries))
            if rtl:
                rows.append(
                    f"<tr>"
                    f"<td colspan='2' align='right' dir='rtl' style='color:#F87171; font-weight:700; padding:3px 6px; font-size:12px;'>"
                    f"{col_lbl}</td>"
                    f"{badge}</tr>"
                )
            else:
                rows.append(
                    f"<tr>{badge}"
                    f"<td colspan='2' align='left' dir='ltr' style='color:#F87171; font-weight:700; padding:3px 6px; font-size:12px;'>"
                    f"{col_lbl}</td></tr>"
                )
    return (
        "<table dir='ltr' width='100%' cellspacing='0' cellpadding='2' "
        "style='border-collapse:collapse; margin-top:4px;'>"
        + "".join(rows)
        + "</table>"
    )


def compute_group_ram_stats(
    entries: Sequence[PreviewSlotInfo],
    target_pcm_ref_count: Dict[bytes, int],
) -> Tuple[float, float, float]:
    mib_div = 1024 * 1024
    all_pcm: Dict[bytes, int] = {}
    unsel_pcm: Dict[bytes, int] = {}
    sel_pcm: Dict[bytes, int] = {}
    sel_counts: Dict[bytes, int] = {}
    for e in entries:
        all_pcm.update(e.pcm_hashes)
        if e.is_selected:
            for h, sz in e.pcm_hashes.items():
                sel_pcm[h] = sz
                sel_counts[h] = sel_counts.get(h, 0) + 1
        else:
            unsel_pcm.update(e.pcm_hashes)
    unique_mb = sum(all_pcm.values()) / mib_div
    add_mb = sum(sz for h, sz in unsel_pcm.items() if h not in target_pcm_ref_count) / mib_div
    rem_mb = (
        sum(sz for h, sz in sel_pcm.items() if target_pcm_ref_count.get(h, 0) == sel_counts.get(h, 0))
        / mib_div
    )
    return unique_mb, add_mb, rem_mb
