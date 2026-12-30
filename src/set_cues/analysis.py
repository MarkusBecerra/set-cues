"""Turn rekordbox's analysis files into the plain data the placement rules use."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path

from pyrekordbox.anlz import AnlzFile

from .model import Beat, Phrase, Section, Span

_S = Section
_VERSES = {n: _S.VERSE for n in range(2, 8)}
# https://djl-analysis.deepsymmetry.org/rekordbox-export-analysis/anlz.html
_SECTIONS = {
    1: {1: _S.INTRO, 2: _S.UP, 3: _S.DOWN, 5: _S.CHORUS, 6: _S.OUTRO},  # high mood
    2: {1: _S.INTRO, **_VERSES, 8: _S.BRIDGE, 9: _S.CHORUS, 10: _S.OUTRO},  # mid
    3: {1: _S.INTRO, **_VERSES, 8: _S.BRIDGE, 9: _S.CHORUS, 10: _S.OUTRO},  # low
}

WAVEFORM_HZ = 150
VOICE_CLEAR = 3  # rekordbox scores each slice of audio from 0 (no voice) to 4 (clear voice)
VOICE_GAP_MS = 1000  # a breath this long doesn't end a vocal


def _content(files: Mapping[str, AnlzFile], kind: str, tag: str):
    file = files.get(kind)
    return file.get_tag(tag).content if file is not None and tag in file else None


def read_beats(files: Mapping[str, AnlzFile]) -> tuple[Beat, ...]:
    grid = _content(files, "DAT", "PQTZ")
    return tuple(Beat(float(e.time), int(e.beat)) for e in grid.entries) if grid else ()


def read_phrases(files: Mapping[str, AnlzFile]) -> tuple[tuple[Phrase, ...], int | None]:
    structure = _content(files, "EXT", "PSSI")
    if structure is None or not structure.entries:
        return (), None
    names = _SECTIONS.get(int(structure.mood), {})
    # rekordbox counts beats from 1.
    phrases = tuple(Phrase(names[e.kind], e.beat - 1) for e in structure.entries if e.kind in names and e.beat > 0)
    return phrases, max(int(structure.end_beat) - 1, 0) or None


def read_bar_energy(files: Mapping[str, AnlzFile], beats: tuple[Beat, ...]) -> tuple[float, ...]:
    waveform = _content(files, "EXT", "PWV3")
    if waveform is None or not waveform.entries:
        return ()
    heights = [value & 0x1F for value in waveform.entries]  # the top bits are the colour
    starts = [round(b.ms * WAVEFORM_HZ / 1000) for b in beats if b.in_bar == 1]
    levels = []
    for start, end in zip(starts, [*starts[1:], len(heights)]):
        part = heights[start:end]
        levels.append(sum(part) / len(part) / 31 if part else 0.0)
    return tuple(levels)


def read_vocals(files: Mapping[str, AnlzFile]) -> tuple[Span, ...]:
    vocal = _content(files, "2EX", "PVDI")
    if vocal is None:
        return ()
    # The header is the slice size in samples, then the sample rate in the upper half of the next field.
    rate = int(vocal.u2) >> 16
    if not vocal.u1 or not rate:
        return ()
    slice_ms = int(vocal.u1) * 1000 / rate
    spans: list[Span] = []
    for i, score in enumerate(vocal.confidence):
        if score < VOICE_CLEAR:
            continue
        start, end = i * slice_ms, (i + 1) * slice_ms
        if spans and start - spans[-1].end_ms <= VOICE_GAP_MS:
            spans[-1] = Span(spans[-1].start_ms, end)
        else:
            spans.append(Span(start, end))
    return tuple(spans)


def read_files(folder: Path) -> dict[str, AnlzFile]:
    files = {}
    for path in sorted(folder.glob("ANLZ*.*")):
        kind = path.suffix[1:].upper()
        if kind in ("DAT", "EXT", "2EX"):
            files[kind] = AnlzFile.parse_file(path)
    return files


def is_variable_bitrate_mp3(path: Path) -> bool:
    """True for VBR and ABR files, where rekordbox needs seek data that we can't work out yet.

    Encoders usually mark the first frame: "Xing" or "VBRI" for variable bitrate, "Info" for constant. Some leave the
    mark out, so the bitrates of the frames themselves are compared too. One different frame is enough: rekordbox
    is reported to go by any change (https://github.com/M-Igashi/baken/pull/401), and a skipped track is easy to spot,
    while cues in the wrong place are not.
    """
    data = path.read_bytes()
    start = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        start = 10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9])
    frames = _mp3_frames(data, start)
    first = next(frames, None)
    head = data[start : start + 512]
    if first:
        head += data[first[0] : first[0] + 512]
    if b"Xing" in head or b"VBRI" in head:
        return True
    bitrates = {bitrate for _, bitrate in frames}
    if first and b"Info" not in head:
        bitrates.add(first[1])
    return len(bitrates) > 1


# Bitrates in kbps by (MPEG version 1?, layer), for the index in a frame header. 0 and 15 aren't usable.
_KBPS = {
    (True, 1): (32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (True, 2): (32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (True, 3): (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (False, 1): (32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (False, 2): (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (False, 3): (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_HZ = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}  # by version bits


def _mp3_frame(data: bytes, at: int) -> tuple[tuple[int, int, int], int, int] | None:
    """What a frame header says: what kind of audio, the bitrate, and the frame's length in bytes."""
    if at + 4 > len(data) or data[at] != 0xFF or data[at + 1] & 0xE0 != 0xE0:
        return None
    version, layer = data[at + 1] >> 3 & 3, 4 - (data[at + 1] >> 1 & 3)
    index, rate, padding = data[at + 2] >> 4, data[at + 2] >> 2 & 3, data[at + 2] >> 1 & 1
    if version == 1 or layer == 4 or index in (0, 15) or rate == 3:
        return None
    kbps, hz = _KBPS[version == 3, layer][index - 1], _HZ[version][rate]
    if layer == 1:
        size = (12000 * kbps // hz + padding) * 4
    else:
        size = (72000 if layer == 3 and version != 3 else 144000) * kbps // hz + padding
    return (version, layer, hz), kbps, size


def _mp3_frames(data: bytes, at: int) -> Iterator[tuple[int, int]]:
    """The place and bitrate of every frame that has another one of the same kind right behind it."""
    while (at := data.find(b"\xff", at)) >= 0:
        frame = _mp3_frame(data, at)
        after = _mp3_frame(data, at + frame[2]) if frame else None
        if frame and after and after[0] == frame[0]:
            yield at, frame[1]
            at += frame[2]
        else:
            at += 1
