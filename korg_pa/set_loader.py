"""High-level read-only inspector for a Korg Pa600 .SET directory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Dict, List

from .korf import KorfFile, parse_korf_file

PA600_PCM_LIMIT_BYTES = 96 * 1024 * 1024  # 96 MiB hardware limit
KNOWN_KORG_EXTENSIONS = frozenset({
    ".STY", ".PRF", ".PAD", ".PCG", ".KMP", ".PCM",
    ".GBL", ".AUD", ".MPR", ".QTP", ".SBD", ".SBL",
})


@dataclass
class SetSummary:
    set_path: Path
    files_by_folder: Dict[str, List[KorfFile]]
    pcm_disk_bytes: int
    pcm_payload_bytes: int
    pcm_sample_count: int
    style_count: int
    sound_count: int
    drumkit_count: int
    pad_count: int
    performance_count: int
    songbook_entry_count: int


def inspect_set(set_dir: Path | str) -> SetSummary:
    root = Path(set_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"SET directory not found: {root}")

    files_by_folder: Dict[str, List[KorfFile]] = {}
    pcm_disk_bytes = 0
    pcm_payload_bytes = 0
    pcm_sample_count = 0
    style_count = 0
    sound_count = 0
    drumkit_count = 0
    pad_count = 0
    performance_count = 0
    songbook_entry_count = 0

    for fp in sorted(root.rglob("*")):
        if not fp.is_file():
            continue
        if fp.suffix.upper() not in KNOWN_KORG_EXTENSIONS:
            continue
        rel = fp.relative_to(root)
        top_folder = rel.parts[0].upper() if len(rel.parts) > 1 else "."
        kf = parse_korf_file(fp)
        files_by_folder.setdefault(top_folder, []).append(kf)

        if top_folder == "PCM":
            pcm_disk_bytes += fp.stat().st_size
            pcm_payload_bytes += sum(len(c.payload) for c in kf.data_chunks)
            pcm_sample_count += len(kf.toc_entries)
        elif top_folder == "STYLE":
            style_count += sum(1 for e in kf.toc_entries if e.resource_type == 0x02)
        elif top_folder == "SOUND":
            if fp.name.upper() == "USERDK.PCG":
                drumkit_count += len(kf.toc_entries)
            else:
                sound_count += len(kf.toc_entries)
        elif top_folder == "PAD":
            pad_count += len(kf.toc_entries)
        elif top_folder == "PERFORM":
            performance_count += len(kf.toc_entries)
        elif top_folder == "SONGBOOK":
            songbook_entry_count += sum(1 for e in kf.toc_entries if e.resource_type == 0x0B)

    return SetSummary(
        set_path=root,
        files_by_folder=files_by_folder,
        pcm_disk_bytes=pcm_disk_bytes,
        pcm_payload_bytes=pcm_payload_bytes,
        pcm_sample_count=pcm_sample_count,
        style_count=style_count,
        sound_count=sound_count,
        drumkit_count=drumkit_count,
        pad_count=pad_count,
        performance_count=performance_count,
        songbook_entry_count=songbook_entry_count,
    )


def format_summary(summary: SetSummary) -> str:
    total_files = sum(len(v) for v in summary.files_by_folder.values())
    pcm_mb = summary.pcm_disk_bytes / (1024 * 1024)
    pcm_payload_mb = summary.pcm_payload_bytes / (1024 * 1024)
    pct = (summary.pcm_disk_bytes / PA600_PCM_LIMIT_BYTES) * 100.0
    lines = [
        f"=== Korg .SET Summary: {summary.set_path.name} ===",
        f"Total KORF files : {total_files}",
        f"Folders          : {', '.join(f'{k}({len(v)})' for k, v in sorted(summary.files_by_folder.items()))}",
        f"Styles           : {summary.style_count}",
        f"User Sounds      : {summary.sound_count}",
        f"User Drum Kits   : {summary.drumkit_count}",
        f"Pads             : {summary.pad_count}",
        f"Performances     : {summary.performance_count}",
        f"SongBook Entries : {summary.songbook_entry_count}",
        f"PCM Samples      : {summary.pcm_sample_count}",
        f"PCM Disk Size    : {pcm_mb:.2f} MiB / 96.00 MiB ({pct:.1f}%)",
        f"PCM Payload Size : {pcm_payload_mb:.2f} MiB",
    ]
    return "\n".join(lines)


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print("Usage: python -m korg_pa.set_loader <path-to-.SET> [...]")
        return 1
    for arg in argv[1:]:
        summary = inspect_set(arg)
        print(format_summary(summary))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
