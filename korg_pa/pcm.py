"""Parser and .WAV exporter for Korg Pa600 PCM/RAM*.PCM sample chunks.

Verified against all 1,259 PCM sample chunks across `34-1.SET` (557) and
`NEWNAME.SET` (702).

Each uncompressed `12 00 00 18` chunk has a 66-byte (0x42) big-endian header:
  - 0x00..0x07: uint64 BE `sample_id` (matches `SampleEntry.sample_id` in RAM.KMP)
  - 0x08      : uint8 `channels` (1 = mono)
  - 0x09      : uint8 `bits_per_sample` (16 = Linear PCM S16BE)
  - 0x0A..0x0B: uint16 BE reserved/flags (0)
  - 0x0C..0x0D: uint16 BE `sample_rate` (Hz, e.g. 48000, 44100, 22050)
  - 0x0E..0x11: uint32 BE `n_samples`
  - 0x12..0x35: 36 bytes (9 x uint32 BE metadata/unknowns)
  - 0x36..0x39: uint32 BE `loop_start`
  - 0x3A..0x41: 8 bytes (metadata/unknowns)
  - 0x42..end : `n_samples * 2` bytes of big-endian signed 16-bit PCM audio
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from pathlib import Path
import struct
from typing import List
import wave

from .korf import KorfBuildItem, build_korf_bytes, parse_korf_file

PCM_HEADER_SIZE = 66
PCM_CHUNK_TAG = b"\x12\x00\x00\x18"
PA600_MAX_PCM_BYTES = 96 * 1024 * 1024  # 96 MiB hardware cap
PA600_MAX_PCM_BANKS = 99                # RAM01.PCM .. RAM99.PCM
PA600_MAX_PCM_SAMPLES_PER_BANK = 256    # KORF TOC slot_index is 1 byte (0..255)


class PcmParseError(ValueError):
    """Raised when a PCM sample chunk fails validation."""


class PcmLimitExceededError(ValueError):
    """Raised when packed User PCM exceeds the 96 MiB Pa600 hardware limit."""


@dataclass
class PcmSample:
    name: str
    source_file: str
    slot_index: int
    sample_id: int
    channels: int
    bits_per_sample: int
    sample_rate: int
    n_samples: int
    loop_start: int
    raw_header: bytes
    audio_s16be: bytes

    @property
    def raw_chunk_bytes(self) -> bytes:
        return self.raw_header + self.audio_s16be

    def to_s16le_bytes(self) -> bytes:
        """Convert big-endian 16-bit PCM samples to little-endian 16-bit PCM."""
        samples = array("h")
        samples.frombytes(self.audio_s16be)
        samples.byteswap()
        return samples.tobytes()

    def export_wav(self, out_path: Path | str) -> Path:
        """Export the sample as a standard uncompressed 16-bit PCM .WAV file."""
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(self.bits_per_sample // 8)
            wf.setframerate(self.sample_rate)
            wf.writeframes(self.to_s16le_bytes())
        return out


def parse_pcm_chunk(
    payload: bytes, name: str = "", source_file: str = "", slot_index: int = 0
) -> PcmSample:
    if len(payload) < PCM_HEADER_SIZE:
        raise PcmParseError(f"PCM chunk too short: {len(payload)} bytes")

    sample_id = struct.unpack_from(">Q", payload, 0)[0]
    channels = payload[8]
    bits = payload[9]
    sample_rate = struct.unpack_from(">H", payload, 12)[0]
    n_samples = struct.unpack_from(">I", payload, 14)[0]
    loop_start = struct.unpack_from(">I", payload, 54)[0]

    expected_audio_bytes = n_samples * (bits // 8) * channels
    actual_audio_bytes = len(payload) - PCM_HEADER_SIZE
    if actual_audio_bytes != expected_audio_bytes:
        raise PcmParseError(
            f"PCM audio size mismatch in {source_file}[{slot_index}]: "
            f"expected {expected_audio_bytes}, got {actual_audio_bytes}"
        )

    return PcmSample(
        name=name,
        source_file=source_file,
        slot_index=slot_index,
        sample_id=sample_id,
        channels=channels,
        bits_per_sample=bits,
        sample_rate=sample_rate,
        n_samples=n_samples,
        loop_start=loop_start,
        raw_header=payload[:PCM_HEADER_SIZE],
        audio_s16be=payload[PCM_HEADER_SIZE:],
    )


def pack_pcm_banks(
    samples: List[PcmSample],
    max_total_bytes: int = PA600_MAX_PCM_BYTES,
    target_bank_bytes: int = 1024 * 1024,
) -> List[tuple[str, bytes]]:
    """Pack PcmSamples into `RAM01.PCM`..`RAM99.PCM` KORF binary files.

    Enforces the 96 MiB Pa600 hardware RAM cap and the 99-file bank limit.
    Returns a list of `(filename, file_bytes)` tuples.
    """
    if not samples:
        return []

    total_payload = sum(len(s.raw_chunk_bytes) for s in samples)
    if total_payload > max_total_bytes:
        raise PcmLimitExceededError(
            f"User PCM size {total_payload / (1024*1024):.2f} MiB exceeds "
            f"Pa600 limit of {max_total_bytes / (1024*1024):.2f} MiB"
        )

    # Distribute into <= 99 banks, max 256 samples per bank
    effective_target = max(target_bank_bytes, (total_payload // PA600_MAX_PCM_BANKS) + 1)
    buckets: List[List[PcmSample]] = [[]]
    cur_bytes = 0
    for s in samples:
        slen = len(s.raw_chunk_bytes)
        if len(buckets[-1]) >= PA600_MAX_PCM_SAMPLES_PER_BANK:
            if len(buckets) >= PA600_MAX_PCM_BANKS:
                raise PcmLimitExceededError(
                    f"PCM sample count ({len(samples)}) exceeds Pa600 limit of "
                    f"{PA600_MAX_PCM_BANKS * PA600_MAX_PCM_SAMPLES_PER_BANK} "
                    f"({PA600_MAX_PCM_BANKS} banks x {PA600_MAX_PCM_SAMPLES_PER_BANK} samples)"
                )
            buckets.append([])
            cur_bytes = 0
        elif buckets[-1] and cur_bytes + slen > effective_target and len(buckets) < PA600_MAX_PCM_BANKS:
            buckets.append([])
            cur_bytes = 0
        buckets[-1].append(s)
        cur_bytes += slen

    if len(buckets) > PA600_MAX_PCM_BANKS or any(
        len(b) > PA600_MAX_PCM_SAMPLES_PER_BANK for b in buckets
    ):
        raise PcmLimitExceededError(
            f"Packed PCM exceeds Pa600 bank limits (banks={len(buckets)}/{PA600_MAX_PCM_BANKS}, "
            f"max_samples_per_bank={max((len(b) for b in buckets), default=0)}/{PA600_MAX_PCM_SAMPLES_PER_BANK})"
        )

    out_files: List[tuple[str, bytes]] = []
    total_disk = 0
    for bank_idx, bucket in enumerate(buckets):
        items = [
            KorfBuildItem(
                name=s.name,
                resource_type=0x06,
                bank_id=bank_idx,
                slot_index=slot_idx,
                extra_meta=b"\x00\x00\x00",
                chunk_tag=PCM_CHUNK_TAG,
                payload=s.raw_chunk_bytes,
            )
            for slot_idx, s in enumerate(bucket)
        ]
        fbytes = build_korf_bytes(items)
        total_disk += len(fbytes)
        out_files.append((f"RAM{bank_idx + 1:02d}.PCM", fbytes))

    if total_disk > max_total_bytes:
        raise PcmLimitExceededError(
            f"Packed PCM disk size {total_disk / (1024*1024):.2f} MiB exceeds "
            f"Pa600 limit of {max_total_bytes / (1024*1024):.2f} MiB"
        )
    return out_files


def parse_pcm_file(path: Path | str) -> List[PcmSample]:
    p = Path(path)
    kf = parse_korf_file(p)
    return [
        parse_pcm_chunk(
            chunk.payload,
            name=entry.name,
            source_file=p.name,
            slot_index=entry.slot_index,
        )
        for entry, chunk in zip(kf.toc_entries, kf.data_chunks)
    ]
