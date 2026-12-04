"""Read MP3 duration from frame headers. This does not pad, trim, or rewrite the file."""

from __future__ import annotations

from dataclasses import dataclass

# ISO/IEC 11172-3 bitrate indexes, kilobits per second. Index 0 and 15 are not usable here.
_BITRATE_MPEG1_L1 = (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448, 0)
_BITRATE_MPEG2_L1 = (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256, 0)
_BITRATE_MPEG1_L2 = (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 0)
_BITRATE_MPEG2_L2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_BITRATE_MPEG1_L3 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_BITRATE_MPEG2_L3 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_RATE_MPEG1 = (44100, 48000, 32000)
_RATE_MPEG2 = (22050, 24000, 16000)
_RATE_MPEG25 = (11025, 12000, 8000)


@dataclass(frozen=True)
class _Frame:
    length: int
    samples: int
    sample_rate: int
    channel_mode: int
    crc_bytes: int
    mpeg1: bool
    layer_id: int


def read_mp3_duration_seconds(data: bytes | bytearray) -> float | None:
    """Return seconds from MPEG frames, or None when the bytes are not a readable MP3."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 4:
        return None
    offset = _id3v2_end(data)
    frames = 0
    samples = 0
    sample_rate = 0
    declared_frames = None
    declared_samples = 0
    declared_rate = 0
    while offset + 4 <= len(data):
        if data[offset : offset + 3] == b"TAG" and len(data) - offset == 128:
            break
        info = _parse_header(data[offset : offset + 4])
        if info is None or offset + info.length > len(data):
            break
        frame = data[offset : offset + info.length]
        if frames == 0:
            count = _xing_frames(frame, info)
            if count is not None:
                declared_frames = count
                declared_samples = info.samples
                declared_rate = info.sample_rate
        frames += 1
        samples += info.samples
        sample_rate = info.sample_rate
        offset += info.length
    if frames == 0 or sample_rate <= 0:
        return None
    if declared_frames is not None and declared_frames != frames:
        return None
    if declared_frames is not None:
        seconds = declared_frames * declared_samples / declared_rate
    else:
        seconds = samples / sample_rate
    if seconds <= 0:
        return None
    return float(seconds)


def _id3v2_end(data: bytes | bytearray) -> int:
    if len(data) < 10 or data[0:3] != b"ID3" or data[3] == 0xFF or data[4] == 0xFF:
        return 0
    size = 0
    for byte in data[6:10]:
        if byte >= 0x80:
            return 0
        size = (size << 7) | byte
    total = 10 + size
    if data[5] & 0x10:
        total += 10
    if total > len(data):
        return 0
    return total


def _parse_header(word: bytes | bytearray) -> _Frame | None:
    if len(word) < 4 or word[0] != 0xFF or (word[1] & 0xE0) != 0xE0:
        return None
    version_id = (word[1] >> 3) & 0x03
    layer_id = (word[1] >> 1) & 0x03
    bitrate_index = (word[2] >> 4) & 0x0F
    sample_index = (word[2] >> 2) & 0x03
    padding = (word[2] >> 1) & 0x01
    channel_mode = (word[3] >> 6) & 0x03
    if version_id == 0x01 or layer_id == 0x00 or sample_index == 0x03 or bitrate_index in {0, 0x0F}:
        return None
    mpeg1 = version_id == 0x03
    if layer_id == 0x03:
        table = _BITRATE_MPEG1_L1 if mpeg1 else _BITRATE_MPEG2_L1
        samples = 384
        coefficient = 12
        slot = 4
    elif layer_id == 0x02:
        table = _BITRATE_MPEG1_L2 if mpeg1 else _BITRATE_MPEG2_L2
        samples = 1152
        coefficient = 144
        slot = 1
    else:
        table = _BITRATE_MPEG1_L3 if mpeg1 else _BITRATE_MPEG2_L3
        samples = 1152 if mpeg1 else 576
        coefficient = 144 if mpeg1 else 72
        slot = 1
    if mpeg1:
        sample_rate = _RATE_MPEG1[sample_index]
    elif version_id == 0x02:
        sample_rate = _RATE_MPEG2[sample_index]
    else:
        sample_rate = _RATE_MPEG25[sample_index]
    bitrate = table[bitrate_index] * 1000
    length = (coefficient * bitrate // sample_rate + padding) * slot
    if length < 4:
        return None
    crc_bytes = 0 if word[1] & 0x01 else 2
    return _Frame(length, samples, sample_rate, channel_mode, crc_bytes, mpeg1, layer_id)


def _xing_frames(frame: bytes | bytearray, info: _Frame) -> int | None:
    if info.layer_id != 0x01:
        return None
    if info.mpeg1:
        side = 17 if info.channel_mode == 3 else 32
    else:
        side = 9 if info.channel_mode == 3 else 17
    offset = 4 + info.crc_bytes + side
    if offset + 12 > len(frame):
        return None
    if bytes(frame[offset : offset + 4]) not in {b"Xing", b"Info"}:
        return None
    flags = int.from_bytes(frame[offset + 4 : offset + 8], "big")
    if flags & 0x01 == 0:
        return None
    count = int.from_bytes(frame[offset + 8 : offset + 12], "big")
    if count <= 0:
        return None
    return count
