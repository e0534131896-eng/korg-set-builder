"""Korg Pa600 .SET read-only parser and inspection toolkit."""

from .korf import (
    KorfChunk,
    KorfFile,
    KorfHeader,
    KorfTocEntry,
    parse_korf_bytes,
    parse_korf_file,
    serialize_korf,
)

from .kmp import (
    DrumSampleEntry,
    KeyboardZone,
    KmpParseError,
    MultiSampleEntry,
    MultiSamplesData,
    SampleEntry,
    parse_kmp_bytes,
    parse_kmp_file,
)
from .oc31 import Oc31Error, compress_oc31, decompress_oc3x, xor_checksum
from .pcg import (
    DrumLayerRef,
    OscillatorInfo,
    OscMultiSampleRef,
    PcgParseError,
    SoundEntry,
    parse_pcg_file,
    parse_sound_chunk,
)
from .pcm import PCM_HEADER_SIZE, PcmParseError, PcmSample, parse_pcm_chunk, parse_pcm_file

__all__ = [
    "DrumLayerRef",
    "DrumSampleEntry",
    "KeyboardZone",
    "KmpParseError",
    "KorfChunk",
    "KorfFile",
    "KorfHeader",
    "KorfTocEntry",
    "MultiSampleEntry",
    "MultiSamplesData",
    "Oc31Error",
    "OscMultiSampleRef",
    "OscillatorInfo",
    "PCM_HEADER_SIZE",
    "PcgParseError",
    "PcmParseError",
    "PcmSample",
    "SampleEntry",
    "SoundEntry",
    "compress_oc31",
    "decompress_oc3x",
    "parse_kmp_bytes",
    "parse_kmp_file",
    "parse_korf_bytes",
    "parse_korf_file",
    "parse_pcg_file",
    "parse_pcm_chunk",
    "parse_pcm_file",
    "parse_sound_chunk",
    "serialize_korf",
    "xor_checksum",
]
