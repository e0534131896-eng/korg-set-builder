"""Save and load PA SET Studio merge projects (`.pasetproj.json`)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .editor import (
    CleanUnusedPcmOp,
    DeletePerfOp,
    DeleteSoundOp,
    DeleteStyleOp,
    EditOperation,
    ImportPadsOp,
    ImportPerformancesOp,
    ImportSoundsOp,
    ImportStylesOp,
    MovePerfOp,
    MoveSoundOp,
    MoveStyleOp,
    RenamePerfOp,
    RenameSoundOp,
    RenameStyleOp,
)


@dataclass
class StudioProject:
    name: str
    target_set: Optional[Path] = None
    source_sets: List[Path] = field(default_factory=list)
    pending_ops: List[EditOperation] = field(default_factory=list)
    model: str = "Korg Pa600"


def _serialize_op(op: EditOperation) -> Dict[str, Any]:
    if isinstance(op, RenameStyleOp):
        return {"type": "RenameStyleOp", "bank_file": op.bank_file, "slot_index": op.slot_index, "new_name": op.new_name}
    if isinstance(op, DeleteStyleOp):
        return {"type": "DeleteStyleOp", "bank_file": op.bank_file, "slot_index": op.slot_index}
    if isinstance(op, MoveStyleOp):
        return {"type": "MoveStyleOp", "src_bank": op.src_bank, "src_slot": op.src_slot, "dst_bank": op.dst_bank, "dst_slot": op.dst_slot}
    if isinstance(op, RenameSoundOp):
        return {"type": "RenameSoundOp", "bank_file": op.bank_file, "slot_index": op.slot_index, "new_name": op.new_name}
    if isinstance(op, DeleteSoundOp):
        return {"type": "DeleteSoundOp", "bank_file": op.bank_file, "slot_index": op.slot_index}
    if isinstance(op, MoveSoundOp):
        return {"type": "MoveSoundOp", "src_bank": op.src_bank, "src_slot": op.src_slot, "dst_bank": op.dst_bank, "dst_slot": op.dst_slot}
    if isinstance(op, RenamePerfOp):
        return {"type": "RenamePerfOp", "bank_file": op.bank_file, "slot_index": op.slot_index, "new_name": op.new_name}
    if isinstance(op, DeletePerfOp):
        return {"type": "DeletePerfOp", "bank_file": op.bank_file, "slot_index": op.slot_index}
    if isinstance(op, MovePerfOp):
        return {"type": "MovePerfOp", "src_bank": op.src_bank, "src_slot": op.src_slot, "dst_bank": op.dst_bank, "dst_slot": op.dst_slot}
    if isinstance(op, ImportStylesOp):
        return {"type": "ImportStylesOp", "donor_dir": str(op.donor_dir), "style_refs": [list(r) for r in op.style_refs]}
    if isinstance(op, ImportSoundsOp):
        return {"type": "ImportSoundsOp", "donor_dir": str(op.donor_dir), "sound_refs": [list(r) for r in op.sound_refs]}
    if isinstance(op, ImportPadsOp):
        return {"type": "ImportPadsOp", "donor_dir": str(op.donor_dir), "pad_refs": [list(r) for r in op.pad_refs]}
    if isinstance(op, ImportPerformancesOp):
        return {"type": "ImportPerformancesOp", "donor_dir": str(op.donor_dir), "perf_refs": [list(r) for r in op.perf_refs]}
    if isinstance(op, CleanUnusedPcmOp):
        return {"type": "CleanUnusedPcmOp"}
    raise ValueError(f"Unsupported op type: {type(op)}")


def _deserialize_op(d: Dict[str, Any]) -> EditOperation:
    t = d["type"]
    if t == "RenameStyleOp":
        return RenameStyleOp(d["bank_file"], int(d["slot_index"]), d["new_name"])
    if t == "DeleteStyleOp":
        return DeleteStyleOp(d["bank_file"], int(d["slot_index"]))
    if t == "MoveStyleOp":
        return MoveStyleOp(d["src_bank"], int(d["src_slot"]), d["dst_bank"], int(d["dst_slot"]))
    if t == "RenameSoundOp":
        return RenameSoundOp(d["bank_file"], int(d["slot_index"]), d["new_name"])
    if t == "DeleteSoundOp":
        return DeleteSoundOp(d["bank_file"], int(d["slot_index"]))
    if t == "MoveSoundOp":
        return MoveSoundOp(d["src_bank"], int(d["src_slot"]), d["dst_bank"], int(d["dst_slot"]))
    if t == "RenamePerfOp":
        return RenamePerfOp(d["bank_file"], int(d["slot_index"]), d["new_name"])
    if t == "DeletePerfOp":
        return DeletePerfOp(d["bank_file"], int(d["slot_index"]))
    if t == "MovePerfOp":
        return MovePerfOp(d["src_bank"], int(d["src_slot"]), d["dst_bank"], int(d["dst_slot"]))
    if t == "ImportStylesOp":
        return ImportStylesOp(Path(d["donor_dir"]), tuple((r[0], int(r[1])) for r in d["style_refs"]))
    if t == "ImportSoundsOp":
        return ImportSoundsOp(Path(d["donor_dir"]), tuple((r[0], int(r[1])) for r in d["sound_refs"]))
    if t == "ImportPadsOp":
        return ImportPadsOp(Path(d["donor_dir"]), tuple((r[0], int(r[1])) for r in d["pad_refs"]))
    if t == "ImportPerformancesOp":
        return ImportPerformancesOp(Path(d["donor_dir"]), tuple((r[0], int(r[1])) for r in d["perf_refs"]))
    if t == "CleanUnusedPcmOp":
        return CleanUnusedPcmOp()
    raise ValueError(f"Unknown serialized op type: {t}")


def save_project(project: StudioProject, path: Path | str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "name": project.name,
        "model": project.model,
        "target_set": str(project.target_set) if project.target_set else None,
        "source_sets": [str(s) for s in project.source_sets],
        "pending_ops": [_serialize_op(op) for op in project.pending_ops],
    }
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def load_project(path: Path | str) -> StudioProject:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    return StudioProject(
        name=str(data.get("name", p.stem)),
        model=str(data.get("model", "Korg Pa600")),
        target_set=Path(data["target_set"]) if data.get("target_set") else None,
        source_sets=[Path(s) for s in data.get("source_sets", [])],
        pending_ops=[_deserialize_op(d) for d in data.get("pending_ops", [])],
    )
