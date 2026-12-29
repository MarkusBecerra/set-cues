"""Plain data the rest of the program works with. Nothing here knows about rekordbox."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Section(Enum):
    """What rekordbox's phrase analysis calls a part of a track."""

    INTRO = "intro"
    UP = "up"
    DOWN = "down"
    VERSE = "verse"
    BRIDGE = "bridge"
    CHORUS = "chorus"
    OUTRO = "outro"


@dataclass(frozen=True)
class Beat:
    ms: float
    in_bar: int  # 1 to 4; 1 is the downbeat


@dataclass(frozen=True)
class Phrase:
    section: Section
    beat: int  # index into Track.beats


@dataclass(frozen=True)
class Span:
    """A stretch of time, such as a sung line."""

    start_ms: float
    end_ms: float


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    beats: tuple[Beat, ...]
    phrases: tuple[Phrase, ...] = ()
    # Index of the beat where the last phrase ends. The beat grid itself often runs on into silence.
    end_beat: int | None = None
    # Loudness of each bar, 0 to 1. Empty when rekordbox has no waveform for the track.
    bar_energy: tuple[float, ...] = ()
    vocals: tuple[Span, ...] = ()
    hot_cues: int = 0
    memory_cues: int = 0

    @property
    def has_cues(self) -> bool:
        return bool(self.hot_cues or self.memory_cues)


@dataclass(frozen=True)
class Cue:
    pad: str | None  # "A" to "H", or None for a memory cue
    label: str
    ms: float
    loop_end_ms: float | None = None
    loop_beats: int = 0
    active: bool = False  # starts looping by itself when playback reaches it


@dataclass(frozen=True)
class Plan:
    cues: tuple[Cue, ...]
    notes: tuple[str, ...] = field(default=())  # why a cue was left out

    def pad(self, name: str) -> Cue | None:
        return next((c for c in self.cues if c.pad == name), None)

    @property
    def hot(self) -> tuple[Cue, ...]:
        return tuple(c for c in self.cues if c.pad)

    @property
    def memory(self) -> tuple[Cue, ...]:
        return tuple(c for c in self.cues if not c.pad)
