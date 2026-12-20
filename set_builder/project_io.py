"""Save and load Set Builder MVP project state (.korgproj JSON)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .clipboard_ops import SelectionKey
from .models import STS_SECTIONS, SelectedEntry


def _encode_sts_pref_key(key: Union[Tuple[str, str, int], str]) -> str:
    if isinstance(key, tuple):
        return f"{key[0]}|{key[1]}|{key[2]}"
    return str(key)


def parse_source_sts_pref_key(key: str) -> Optional[Tuple[str, str, int]]:
    parts = key.rsplit("|", 2)
    if len(parts) != 3:
        return None
    sn, kind, idx_str = parts
    try:
        return (sn, kind, int(idx_str))
    except ValueError:
        return None


def save_builder_project(
    path: Path,
    source_dirs: Dict[str, Path],
    selections: Dict[SelectionKey, SelectedEntry],
    target_bank_names: Dict[str, str],
    auto_relocate_perfs: bool,
    auto_relocate_pads: bool,
    source_sts_prefs: Optional[Mapping[Union[Tuple[str, str, int], str], Sequence[str]]] = None,
) -> None:
    """Serialize current Set Builder state to a UTF-8 JSON project file."""
    sel_list: List[Dict[str, Any]] = []
    for key, entry in selections.items():
        sn, kind = key[0], key[1]
        it = entry.item
        sel_list.append(
            {
                "set_name": sn,
                "kind": kind,
                "src_bank": it.bank_file.upper(),
                "src_slot": it.slot_index,
                "dst_bank": entry.dst_bank.upper(),
                "dst_slot": entry.dst_slot,
                "sts_mask": list(entry.sts_mask) if kind == "style" else list(STS_SECTIONS),
                "custom_name": entry.custom_name,
                "sts_overrides": {
                    sec: [p_sn, p_bf, p_sl] for sec, (p_sn, p_bf, p_sl) in entry.sts_overrides.items()
                }
                if kind == "style" and entry.sts_overrides
                else {},
                "tempo_override": entry.tempo_override if kind == "style" else None,
                "pad_volume_pct": int(entry.pad_volume_pct) if kind == "pad" else 100,
            }
        )

    encoded_prefs: Dict[str, List[str]] = {}
    if source_sts_prefs:
        for k, v in source_sts_prefs.items():
            encoded_prefs[_encode_sts_pref_key(k)] = [str(s) for s in v]

    payload = {
        "version": 1,
        "sources": {sn: str(p) for sn, p in source_dirs.items()},
        "target_bank_names": dict(target_bank_names),
        "auto_relocate_perfs": bool(auto_relocate_perfs),
        "auto_relocate_pads": bool(auto_relocate_pads),
        "source_sts_prefs": encoded_prefs,
        "selections": sel_list,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_builder_project(path: Path) -> Dict[str, Any]:
    """Read and validate a Set Builder JSON project file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1:
        from .i18n import tr

        raise ValueError(tr("dialog.project.invalid_file"))
    raw_prefs = data.get("source_sts_prefs")
    if isinstance(raw_prefs, dict):
        data["source_sts_prefs"] = {
            str(k): [str(s) for s in v]
            for k, v in raw_prefs.items()
            if isinstance(v, list)
        }
    else:
        data["source_sts_prefs"] = {}
    for rec in data.get("selections", []):
        if isinstance(rec, dict):
            rec.setdefault("tempo_override", None)
            if rec.get("pad_volume_pct") is None:
                rec["pad_volume_pct"] = 100
            else:
                rec["pad_volume_pct"] = int(rec["pad_volume_pct"])
    return data
