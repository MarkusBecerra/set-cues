"""Turn rekordbox's analysis files into the plain data the placement rules use."""

from __future__ import annotations

from collections.abc import Mapping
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

    Encoders mark the first audio frame "Xing" or "VBRI" for variable bitrate and "Info" for constant.
    """
    with path.open("rb") as file:
        head = file.read(10)
        skip = 0
        if head[:3] == b"ID3" and len(head) == 10:
            size = head[6] << 21 | head[7] << 14 | head[8] << 7 | head[9]
            skip = 10 + size
        file.seek(skip)
        frame = file.read(4096)
    return b"Xing" in frame[:512] or b"VBRI" in frame[:512]
