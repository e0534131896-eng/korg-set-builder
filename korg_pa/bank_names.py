"""Read and write custom Favorite Style bank names in Korg Pa600 GLOBAL/SETUP.GBL."""

from __future__ import annotations

from pathlib import Path
import struct
from typing import Dict, List, Tuple
import warnings

from .korf import KorfBuildItem, build_korf_bytes, parse_korf_file
from .merger import _write_bytes
from .oc31 import decompress_oc3x

FAVORITE_BANK_FILES: Tuple[str, ...] = tuple(f"FAVORITE{i:02d}.STY" for i in range(1, 13))
_DEFAULT_SENTINEL = "{_#^#_}"
_GLOBAL_EDIT_HEADER = b"\x0e\x01\x00\x18"
_GLOBAL_EDIT_TAG = b"\x0a\x03\x00\x10"
_GLOBAL_SUB_EXTRA_META = b"\x03\x00\x00"


def read_favorite_bank_names(set_dir: Path) -> Dict[str, str]:
    """Return `{bank_file_upper: custom_name}` for renamed Favorite Style banks."""
    gbl_path = Path(set_dir) / "GLOBAL" / "SETUP.GBL"
    if not gbl_path.is_file():
        return {}
    kf = parse_korf_file(gbl_path)
    for entry, chunk in zip(kf.toc_entries, kf.data_chunks):
        if entry.name == "GlobalEdit" or (entry.bank_id == 12 and entry.slot_index == 4):
            raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
            if len(raw) < 12:
                return {}
            count = struct.unpack(">I", raw[8:12])[0]
            parts = raw[12:].split(b"\x00")
            names: Dict[str, str] = {}
            for idx in range(min(count, 12, len(parts))):
                text = parts[idx].decode("latin-1", errors="replace").strip()
                if text and text != _DEFAULT_SENTINEL:
                    names[f"FAVORITE{idx + 1:02d}.STY"] = text
            return names
    return {}


def write_favorite_bank_names(set_dir: Path, names_by_bank: Dict[str, str]) -> bool:
    """Write custom Favorite Style bank names into `GLOBAL/SETUP.GBL` (`GlobalEdit`)."""
    gbl_path = Path(set_dir) / "GLOBAL" / "SETUP.GBL"
    if not gbl_path.is_file():
        warnings.warn(
            f"Cannot write Favorite bank names: missing {gbl_path}",
            RuntimeWarning,
            stacklevel=2,
        )
        return False
    kf = parse_korf_file(gbl_path)

    strings_12: List[str] = []
    for i in range(1, 13):
        bf = f"FAVORITE{i:02d}.STY"
        val = (names_by_bank.get(bf) or "").strip()
        if not val:
            val = _DEFAULT_SENTINEL
        else:
            val = val.encode("latin-1", errors="replace").decode("latin-1")[:17]
        strings_12.append(val)

    body = struct.pack(">I", 12) + b"".join(s.encode("latin-1") + b"\x00" for s in strings_12)
    raw_chunk = _GLOBAL_EDIT_HEADER + struct.pack(">I", len(body)) + body

    items: List[KorfBuildItem] = []
    replaced = False
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        is_ge = e.name == "GlobalEdit" or (e.bank_id == 12 and e.slot_index == 4)
        if is_ge:
            items.append(
                KorfBuildItem(
                    name="GlobalEdit",
                    resource_type=0x03,
                    bank_id=12,
                    slot_index=4,
                    extra_meta=e.extra_meta,
                    chunk_tag=_GLOBAL_EDIT_TAG,
                    payload=raw_chunk,
                    raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
                )
            )
            replaced = True
        else:
            items.append(
                KorfBuildItem(
                    name=e.name,
                    resource_type=e.resource_type,
                    bank_id=e.bank_id,
                    slot_index=e.slot_index,
                    extra_meta=e.extra_meta,
                    chunk_tag=c.tag,
                    payload=c.payload,
                    raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
                )
            )

    if not replaced:
        items.append(
            KorfBuildItem(
                name="GlobalEdit",
                resource_type=0x03,
                bank_id=12,
                slot_index=4,
                extra_meta=_GLOBAL_SUB_EXTRA_META,
                chunk_tag=_GLOBAL_EDIT_TAG,
                payload=raw_chunk,
            )
        )

    _write_bytes(gbl_path, build_korf_bytes(items))
    return True
