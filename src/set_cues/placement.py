"""Decide where the cues go on one track. Pure arithmetic on bars, no rekordbox and no files.

The pads are Markus's. How each spot is found follows the DJ in the reference videos. docs/cue-system.md has the rules.

Positions are bar numbers counted from the first downbeat, so every cue lands on the first beat of a bar.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import groupby
from statistics import quantiles

from .config import Layout
from .model import Cue, Plan, Section, Track

SNAP_BARS = 2  # a loudness change this close to a phrase boundary belongs to that boundary
SHORT_DROP_BARS = 32  # pad E goes to the start of the last drop when that drop is no longer than this
EXIT_BARS = 16  # otherwise this far before the outro, and always at least this far before the outro loop
MAX_OUTRO_BARS = 32  # the loop on pad H starts no earlier than this before the end, or it would trap the track
LONG_OUTRO_BARS = 16  # in an outro this long, the loop waits 8 bars
ENDING_SOON_S = (45, 65)  # how long before the end the "ending soon" cue should sit
ENDING_SOON_LIMITS_S = (30, 90)
LONG_MIX_S = 600  # above this it's probably several songs in one file
MAX_MEMORY_CUES = 10  # rekordbox's own limit


@dataclass(frozen=True)
class _Run:
    start: int
    end: int  # first bar after the run


@dataclass(frozen=True)
class _Breakdown:
    start: int
    end: int
    drop: int | None  # where the full energy comes back, if it does before the outro


class _Bars:
    """A track seen as a list of bars that ends where the music ends."""

    def __init__(self, track: Track):
        downbeats = [i for i, beat in enumerate(track.beats) if beat.in_bar == 1]
        # rekordbox counts the end from the phrase analysis. The grid itself can run on into silence.
        self.total = len(downbeats) if track.end_beat is None else bisect_left(downbeats, track.end_beat)
        self._downbeats = downbeats
        self._beats = track.beats
        self.energy = track.bar_energy[: self.total] if len(track.bar_energy) >= self.total else ()
        self.phrases = [
            (self._nearest(p.beat), p.section) for p in sorted(track.phrases, key=lambda p: p.beat)
        ]
        self.phrases = [(bar, section) for bar, section in self.phrases if bar < self.total]
        self.starts = sorted({bar for bar, _ in self.phrases})

    def _nearest(self, beat: int) -> int:
        after = bisect_left(self._downbeats, beat)
        if after == len(self._downbeats):
            return after - 1
        if after and beat - self._downbeats[after - 1] < self._downbeats[after] - beat:
            return after - 1
        return after

    def ms(self, bar: int) -> float:
        if bar < len(self._downbeats):
            return self._beats[self._downbeats[bar]].ms
        # One past the last bar: the length of the last bar tells us where it ends.
        last, before = (self._beats[self._downbeats[i]].ms for i in (-1, -2))
        return last + (last - before) * (bar - len(self._downbeats) + 1)

    def runs_of(self, section: Section) -> list[_Run]:
        """Neighbouring phrases of one kind, joined together."""
        runs, bars = [], self.phrases + [(self.total, None)]
        for same, group in groupby(range(len(self.phrases)), key=lambda i: self.phrases[i][1] is section):
            index = list(group)
            if same:
                runs.append(_Run(bars[index[0]][0], bars[index[-1] + 1][0]))
        return [r for r in runs if r.end > r.start]

    def snap(self, bar: int) -> int:
        """Move to a phrase boundary when one is right next door."""
        near = [b for b, _ in self.phrases if abs(b - bar) <= SNAP_BARS]
        return min(near, key=lambda b: abs(b - bar)) if near else bar


def _quiet_runs(bars: _Bars, layout: Layout) -> list[_Run]:
    if not bars.energy:
        return []
    usual = quantiles(bars.energy, n=4)[2] if len(bars.energy) > 1 else bars.energy[0]
    quiet = [level < usual * layout.quiet_level for level in bars.energy]
    for i in range(1, len(quiet) - 1):  # ignore a single loud bar, such as a drum fill
        if not quiet[i] and quiet[i - 1] and quiet[i + 1]:
            quiet[i] = True
    position, runs = 0, []
    for is_quiet, group in groupby(quiet):
        length = len(list(group))
        if is_quiet:
            runs.append(_Run(position, position + length))
        position += length
    return runs


def _outro_start(bars: _Bars) -> int:
    if outros := bars.runs_of(Section.OUTRO):
        return outros[-1].start
    near_end = [b for b in bars.starts if 8 <= bars.total - b <= MAX_OUTRO_BARS]
    return near_end[-1] if near_end else max(bars.total - 16, 0)


def _breakdowns(bars: _Bars, quiet: list[_Run], outro: int, layout: Layout) -> list[_Breakdown]:
    """Quiet stretches with louder music on both sides, in order.

    Loudness comes first because phrase labels alone are not enough: on a track in the reference
    videos, the part labelled "bridge" is loud and the real breakdown is labelled "verse".
    """
    shortest = layout.min_spacing_bars

    def usable(run: _Run) -> bool:
        return shortest <= run.start < outro and run.end - run.start >= shortest and run.end < bars.total

    inner = [_Run(bars.snap(r.start), bars.snap(r.end)) for r in quiet if r.start > 0 and r.end < bars.total]
    # A long outro that is loud right after a breakdown is really the drop.
    last = outro if bars.total - outro >= LONG_OUTRO_BARS else outro - 1
    if found := [_Breakdown(r.start, r.end, r.end if r.end <= last else None) for r in inner if usable(r)]:
        return found

    # Going by labels, the build-up after a "down" part still belongs to the breakdown.
    choruses = [r.start for r in bars.runs_of(Section.CHORUS)]
    for section in (Section.DOWN,) if bars.energy else (Section.DOWN, Section.BRIDGE):
        for run in filter(usable, bars.runs_of(section)):
            if found and (found[-1].drop is None or run.start < found[-1].drop):
                continue
            drop = next((c for c in choruses if run.end <= c < outro), None)
            found.append(_Breakdown(run.start, drop or run.end, drop))
        if found:
            break
    return found


def _next_change(bars: _Bars, after: int, before: int, spacing: int) -> int | None:
    """The next bar where the phrase analysis moves on to another kind of part."""
    changes = [b for (_, old), (b, new) in zip(bars.phrases, bars.phrases[1:]) if new is not old]
    return next((b for b in changes if after + spacing <= b < before), None)


def _outro_loop(bars: _Bars, outro: int, last_cue: int, layout: Layout) -> _Run | None:
    """A loop inside one phrase, never on its first bar, where the crash of the change still rings."""
    if (too_early := bars.total - MAX_OUTRO_BARS - outro) > 0:
        outro += -(-too_early // 8) * 8  # whole 8-bar blocks, to stay in step with the music
    first = outro + (8 if bars.total - outro >= LONG_OUTRO_BARS else 0)
    lengths = sorted({layout.loop_bars, min(layout.loop_bars, 2)}, reverse=True)
    after = [(range(first, first + 8), length) for length in lengths]
    # An outro of a bar or two has no room, so look back from it, but never past the last drop.
    earliest = max(last_cue + 1, bars.total - 24)
    before = [(range(first - length, earliest - 1, -1), length) for length in lengths]
    for spots, length in after + before:
        for bar in spots:
            if bar + length <= bars.total and not any(b in bars.starts for b in range(bar, bar + length)):
                return _Run(bar, bar + length)
    return None


def _exit(bars: _Bars, breakdowns: list[_Breakdown], outro: int, loop: int, earliest: int) -> int | None:
    """Pad E: a late, still energetic spot to jump to when it's time to get out of the track."""

    def lively(bar: int) -> bool:
        return not any(b.start <= bar < b.end for b in breakdowns)

    drops = [b.drop for b in breakdowns if b.drop is not None]
    spots = {*bars.starts, *drops}
    for quieter in (outro, *(b.start for b in breakdowns)):
        # Where a phrase is too long to help, any bar this far ahead of a quieter part will do.
        bar = quieter - EXIT_BARS
        if not any(max(bar - 8, earliest) <= b <= bar for b in bars.starts):
            spots.add(bar)
    spots = {b for b in spots if earliest <= b < outro and lively(b)}

    room = [b for b in spots if b <= loop - EXIT_BARS]
    if drops and drops[-1] in room and outro - drops[-1] <= SHORT_DROP_BARS:
        return drops[-1]
    before_outro = [b for b in room if b <= outro - EXIT_BARS]
    for choice in (before_outro, room, [b for b in spots if b <= loop - 8]):
        if choice:
            return max(choice)
    # A long outro after the only drop still has a good spot to mix out of.
    late = outro + (loop - EXIT_BARS - outro) // 8 * 8
    return late if late >= earliest and lively(late) else None


def _vocal_loops(bars: _Bars, track: Track, layout: Layout, pads: set[int], outro_loop: int | None) -> list[int]:
    """Spots in the vocals. One from each vocal first, then more from the long ones."""
    spans = []
    for span in sorted(track.vocals, key=lambda s: s.start_ms):
        spans.append([
            b for b in range(bars.total - layout.loop_bars + 1)
            # A singer often starts just ahead of the bar line, or just after it.
            if bars.ms(b) >= span.start_ms - _half_bar(bars, b)
            and bars.ms(b + layout.loop_bars) <= span.end_ms + _half_bar(bars, b)
        ])  # fmt: skip
    loops = [] if outro_loop is None else [outro_loop]
    chosen: list[int] = []

    def pick(spots: list[int]) -> bool:
        # Loops keep their distance from each other. They may sit right next to a plain cue.
        spot = next((b for b in spots if b not in pads and _clear(b, loops, layout.min_spacing_bars)), None)
        if spot is None or len(chosen) >= layout.vocal_loops:
            return False
        chosen.append(spot)
        loops.append(spot)
        return True

    for spots in spans:
        pick(spots)
    for spots in spans:
        while pick(spots):
            pass
    return sorted(chosen)


def _ending_soon(bars: _Bars, last_change: int, spacing: int) -> int | None:
    """The phrase that starts about a minute before the end, when nothing else happens after it."""
    end = bars.ms(bars.total)
    low, high = ENDING_SOON_S
    left = {b: (end - bars.ms(b)) / 1000 for b in bars.starts if b >= last_change + spacing}
    shortest, longest = ENDING_SOON_LIMITS_S
    spots = [b for b, seconds in left.items() if shortest <= seconds <= longest]
    return min(spots, key=lambda b: (max(low - left[b], left[b] - high, 0), abs(left[b] - (low + high) / 2)), default=None)


def _memory(
    bars: _Bars, quiet: list[_Run], breakdowns: list[_Breakdown], outro: int, layout: Layout
) -> dict[int, str]:
    """Countdown markers: only where something really changes, so the next one is always worth waiting for."""
    spacing = layout.min_spacing_bars
    drops = [b.drop for b in breakdowns if b.drop is not None]
    long_mix = (bars.ms(bars.total) - bars.ms(0)) / 1000 > LONG_MIX_S
    starts = [] if long_mix else [b.start for b in breakdowns]

    def numbered(spots: list[int], label: str) -> list[tuple[int, str]]:
        return [(bar, label if n == 1 else f"{label} {n}") for n, bar in enumerate(spots, start=1)]

    # Most important first, in case they don't all fit.
    wanted = [(0, layout.label_start)]
    ending = _ending_soon(bars, max([0, *starts, *drops]), spacing)
    if ending is not None:
        wanted.append((ending, layout.label_ending_soon))
    all_drops, all_starts = numbered(drops, layout.label_drop), numbered(starts, layout.label_breakdown)
    wanted += all_drops[:1] + all_starts[:1] + all_drops[1:]
    if quiet and quiet[0].start == 0:
        wanted.append((bars.snap(quiet[0].end), layout.label_beat_in))
    wanted += all_starts[1:]
    if not long_mix:
        # Only some tracks have parts labelled "verse". rekordbox calls them "up" and "down" in energetic ones.
        last = ending if ending is not None else outro
        verses = [r.start for r in bars.runs_of(Section.VERSE) if r.start < last]
        verses = [v for v in verses if not any(b.start <= v < b.end for b in breakdowns)]
        wanted += numbered([v for v in verses if _clear(v, [bar for bar, _ in wanted], spacing)], layout.label_verse)

    memory: dict[int, str] = {}
    for bar, label in wanted:
        if len(memory) < MAX_MEMORY_CUES and bar < bars.total and _clear(bar, memory, spacing):
            memory[bar] = label
    return memory


def plan_cues(track: Track, layout: Layout) -> Plan:
    bars = _Bars(track)
    if bars.total < 2:
        return Plan((), ("the track has no usable beat grid",))

    spacing = layout.min_spacing_bars
    notes: list[str] = []
    quiet = _quiet_runs(bars, layout)
    outro = _outro_start(bars)
    breakdowns = _breakdowns(bars, quiet, outro, layout)
    drops = [b.drop for b in breakdowns if b.drop is not None]

    main = {"A": (0, layout.label_start)}
    if breakdowns:
        main["C"] = (breakdowns[0].start, layout.label_breakdown)
    if drops:
        main["D"] = (drops[0], layout.label_drop)

    def room_for_second() -> bool:
        return 0 < layout.second_cue_bars < outro and _clear(second, [bar for bar, _ in main.values()], spacing)

    # The second cue is a fixed spot that Markus wants, so guesses go after it. Real breakdowns and drops come first.
    second = layout.second_cue_bars
    not_before = second if room_for_second() else 0
    for pad, name, label in (("C", "breakdown", layout.label_check_breakdown), ("D", "drop", layout.label_check_drop)):
        if pad in main:
            continue
        guess = _next_change(bars, max(not_before, *(bar for bar, _ in main.values())), outro, spacing)
        if guess is None:
            notes.append(f"no {name} found")
        else:
            main[pad] = (guess, label)
            notes.append(f"no clear {name}, so check pad {pad}")

    outro_loop = _outro_loop(bars, outro, max([*drops, *(bar for bar, _ in main.values())]), layout)
    if outro_loop is None:
        notes.append("no room for an outro loop")
    loop_start = outro_loop.start if outro_loop else outro
    earliest = max(bar for bar, _ in main.values()) + spacing
    way_out = _exit(bars, breakdowns, outro, loop_start, earliest)
    if way_out is None:
        notes.append("no room for an exit cue")
    else:
        main["E"] = (way_out, layout.label_exit)
    taken = {bar for bar, _ in main.values()}  # a vocal loop may share its bar with the second cue, but not with these
    if room_for_second():
        main["B"] = (second, f"auto: {second} bars")
    elif second:
        notes.append(f"{second}-bar cue left out, too close to another one")

    hot = [Cue(pad, label, bars.ms(bar)) for pad, (bar, label) in sorted(main.items())]

    def loop(pad: str, label: str, bar: int, length: int, active: bool = False) -> None:
        hot.append(Cue(pad, label, bars.ms(bar), bars.ms(bar + length), length * 4, active))

    spots = _vocal_loops(bars, track, layout, taken, outro_loop.start if outro_loop else None)
    for pad, bar in zip("FG", spots):
        loop(pad, layout.label_vocal, bar, layout.loop_bars)
    if outro_loop:
        length = outro_loop.end - outro_loop.start
        loop("H", f"{layout.label_outro_loop} ({length} bar{'' if length == 1 else 's'})", outro_loop.start, length,
             layout.outro_loop_active)  # fmt: skip

    memory = _memory(bars, quiet, breakdowns, outro, layout)
    return Plan(
        tuple(hot) + tuple(Cue(None, label, bars.ms(bar)) for bar, label in sorted(memory.items())),
        tuple(notes),
    )


def _clear(bar: int, others: Iterable[int], spacing: int) -> bool:
    return all(abs(bar - other) >= spacing for other in others)


def _half_bar(bars: _Bars, bar: int) -> float:
    return (bars.ms(bar + 1) - bars.ms(bar)) / 2
