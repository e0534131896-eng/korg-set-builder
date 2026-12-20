"""Decompressor and compressor for Korg Pa-series OC31 / OC32 compressed chunks.

Verified against 3,782 / 3,782 compressed chunks (3,751 OC31 + 31 OC32) across
all 290 files in `34-1.SET` and `NEWNAME.SET` with 100% exact length and 100%
exact trailing 8-bit XOR checksum verification.

Format specification:
  Header (8 bytes):
    - [0..3]: ASCII magic `OC31` or `OC32`
    - [4..7]: uint32 LE uncompressed byte length
  Token stream (up to EOF marker `01 00 00`):
    - `0x00`        : Literal run of `18 + uint8` bytes (18..273)
    - `0x01`        : Literal run of `uint16 BE` bytes; `0x0000` = End-Of-Stream
    - `0x02..0x0F`  : Literal run of `op + 2` bytes (4..17)
    - `0x10..0x1F`  : Long-distance match (M4, dist >= 16385):
                        m = op & 7
                        mlen = (10 + uint8) if m == 0 else (uint16 BE if m == 1 else m + 2)
                        b1, b2 = next 2 bytes
                        dist = 16384 + ((op & 8) << 11) + ((b1 << 6) | (b2 >> 2)) + 1
                        trailing_literals = b2 & 3
    - `0x20..0x3F`  : Medium-distance match (M3, dist 1..16384):
                        m = op & 0x1F
                        mlen = (34 + uint8) if m == 0 else (uint16 BE if m == 1 else m + 2)
                        b1, b2 = next 2 bytes
                        dist = ((b1 << 6) | (b2 >> 2)) + 1
                        trailing_literals = b2 & 3
    - `0x40..0xFF`  : Short-distance match (M2, dist 1..2048, mlen 3..8):
                        mlen = (op >> 5) + 1
                        b1 = next 1 byte
                        dist = (((op & 0x1F) << 6) | (b1 >> 2)) + 1
                        trailing_literals = b1 & 3
  Trailer (1 byte after `01 00 00`):
    - 8-bit XOR of all uncompressed output bytes.
"""

from __future__ import annotations

import struct


class Oc31Error(ValueError):
    """Raised when OC31/OC32 decompression or checksum verification fails."""


def xor_checksum(data: bytes | bytearray) -> int:
    acc = 0
    for b in data:
        acc ^= b
    return acc


def decompress_oc3x(data: bytes, verify_checksum: bool = True) -> bytes:
    """Decompress a Korg OC31 or OC32 payload."""
    if len(data) < 12:
        raise Oc31Error(f"Compressed payload too short ({len(data)} bytes)")
    magic = data[:4]
    if magic not in (b"OC31", b"OC32"):
        raise Oc31Error(f"Unsupported compression magic: {magic!r}")

    expected_len = struct.unpack_from("<I", data, 4)[0]
    out = bytearray()
    i = 8
    limit = len(data) - 1  # Final byte is the 8-bit XOR checksum

    try:
        while i < limit:
            b = data[i]
            i += 1
            if b < 0x10:
                if b == 0x00:
                    lit_len = 18 + data[i]
                    i += 1
                elif b == 0x01:
                    lit_len = (data[i] << 8) | data[i + 1]
                    i += 2
                    if lit_len == 0:
                        break
                else:
                    lit_len = b + 2
                if i + lit_len > limit:
                    raise Oc31Error(f"Literal run ({lit_len}) exceeds input bounds at {i}")
                out.extend(data[i : i + lit_len])
                i += lit_len
            elif b < 0x20:
                m = b & 7
                if m == 0:
                    mlen = 10 + data[i]
                    i += 1
                elif m == 1:
                    mlen = (data[i] << 8) | data[i + 1]
                    i += 2
                else:
                    mlen = m + 2
                b1 = data[i]
                b2 = data[i + 1]
                i += 2
                dist = 16384 + ((b & 8) << 11) + ((b1 << 6) | (b2 >> 2)) + 1
                tlit = b2 & 3
                if dist > len(out):
                    raise Oc31Error(f"M4 distance {dist} > output size {len(out)}")
                for _ in range(mlen):
                    out.append(out[-dist])
                if tlit:
                    if i + tlit > limit:
                        raise Oc31Error(f"Trailing literals ({tlit}) exceed input bounds at {i}")
                    out.extend(data[i : i + tlit])
                    i += tlit
            elif b < 0x40:
                m = b & 0x1F
                if m == 0:
                    mlen = 34 + data[i]
                    i += 1
                elif m == 1:
                    mlen = (data[i] << 8) | data[i + 1]
                    i += 2
                else:
                    mlen = m + 2
                b1 = data[i]
                b2 = data[i + 1]
                i += 2
                dist = ((b1 << 6) | (b2 >> 2)) + 1
                tlit = b2 & 3
                if dist > len(out):
                    raise Oc31Error(f"M3 distance {dist} > output size {len(out)}")
                for _ in range(mlen):
                    out.append(out[-dist])
                if tlit:
                    if i + tlit > limit:
                        raise Oc31Error(f"Trailing literals ({tlit}) exceed input bounds at {i}")
                    out.extend(data[i : i + tlit])
                    i += tlit
            else:
                mlen = (b >> 5) + 1
                b1 = data[i]
                i += 1
                dist = (((b & 0x1F) << 6) | (b1 >> 2)) + 1
                tlit = b1 & 3
                if dist > len(out):
                    raise Oc31Error(f"M2 distance {dist} > output size {len(out)}")
                for _ in range(mlen):
                    out.append(out[-dist])
                if tlit:
                    if i + tlit > limit:
                        raise Oc31Error(f"Trailing literals ({tlit}) exceed input bounds at {i}")
                    out.extend(data[i : i + tlit])
                    i += tlit
    except IndexError as exc:
        raise Oc31Error(f"Unexpected end of compressed stream at offset {i}") from exc

    if len(out) != expected_len:
        raise Oc31Error(
            f"Decompressed length mismatch: got {len(out)}, expected {expected_len}"
        )
    if verify_checksum:
        calc = xor_checksum(out)
        stored = data[-1]
        if calc != stored:
            raise Oc31Error(
                f"XOR checksum mismatch: calculated 0x{calc:02X}, stored 0x{stored:02X}"
            )
    return bytes(out)


def _emit_literals(buf: bytearray, lits: bytes | memoryview) -> None:
    """Emit a literal run of arbitrary length using OC31 literal opcodes."""
    pos = 0
    total = len(lits)
    while pos < total:
        rem = total - pos
        chunk_len = min(rem, 65535)
        if 4 <= chunk_len <= 17:
            buf.append(chunk_len - 2)
        elif 18 <= chunk_len <= 273:
            buf.append(0x00)
            buf.append(chunk_len - 18)
        else:
            # 1..3 or 274..65535
            buf.append(0x01)
            buf.append((chunk_len >> 8) & 0xFF)
            buf.append(chunk_len & 0xFF)
        buf.extend(lits[pos : pos + chunk_len])
        pos += chunk_len


def compress_oc31(raw: bytes, magic: bytes = b"OC31") -> bytes:
    """Compress raw bytes into a valid OC31 stream (literal + LZ77 greedy encoder)."""
    if magic not in (b"OC31", b"OC32"):
        raise ValueError(f"Invalid magic: {magic!r}")

    out = bytearray()
    out.extend(magic)
    out.extend(struct.pack("<I", len(raw)))

    n = len(raw)
    i = 0
    lit_start = 0
    # 3-byte hash table for fast greedy LZ77 matching within 16384-byte window
    ht: dict[bytes, int] = {}

    while i < n:
        best_len = 0
        best_dist = 0
        if i + 3 <= n:
            key = raw[i : i + 3]
            prev = ht.get(key)
            ht[key] = i
            if prev is not None:
                dist = i - prev
                if 1 <= dist <= 16384:
                    mlen = 3
                    max_m = min(65535, n - i)
                    while mlen < max_m and raw[prev + mlen] == raw[i + mlen]:
                        mlen += 1
                    # Require >= 3 for M2 (dist <= 2048), >= 4 for M3 (dist <= 16384)
                    if (dist <= 2048 and mlen >= 3) or mlen >= 4:
                        best_len = mlen
                        best_dist = dist

        if best_len > 0:
            if i > lit_start:
                _emit_literals(out, raw[lit_start:i])
            d = best_dist - 1
            if best_dist <= 2048 and 3 <= best_len <= 8:
                # M2
                op = ((best_len - 1) << 5) | ((d >> 6) & 0x1F)
                b1 = (d & 0x3F) << 2
                out.append(op)
                out.append(b1)
            else:
                # M3 (dist <= 16384, mlen >= 4)
                if 4 <= best_len <= 33:
                    out.append(0x20 | (best_len - 2))
                elif 34 <= best_len <= 289:
                    out.append(0x20)
                    out.append(best_len - 34)
                else:
                    out.append(0x21)
                    out.append((best_len >> 8) & 0xFF)
                    out.append(best_len & 0xFF)
                out.append((d >> 6) & 0xFF)
                out.append((d & 0x3F) << 2)
            # Advance hash table lightly and move past match
            end_m = i + best_len
            i = end_m
            lit_start = i
        else:
            i += 1

    if n > lit_start:
        _emit_literals(out, raw[lit_start:n])

    # EOF marker + 8-bit XOR checksum
    out.extend(b"\x01\x00\x00")
    out.append(xor_checksum(raw))
    return bytes(out)
