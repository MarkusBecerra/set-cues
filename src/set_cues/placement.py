"""Decide where the cues go on one track. Pure arithmetic on bars, no rekordbox and no files.

Positions are bar numbers counted from the first downbeat, so every cue lands on the first beat of a bar.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from itertools import groupby
from statistics import mean, quantiles

from .config import Layout
from .model import Cue, Plan, Section, Track

SNAP_BARS = 2  # a loudness change this close to a phrase boundary belongs to that boundary


@dataclass(frozen=True)
class _Run:
    start: int
    end: int  # first bar after the run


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


def _breakdowns(bars: _Bars, layout: Layout) -> list[_Run]:
    """Quiet stretches with louder music on both sides, in order.

    Loudness comes first because phrase labels alone are not enough: on the track in the reference
    video, the part labelled "bridge" is loud and the real breakdown is labelled "verse".
    """
    spacing = layout.min_spacing_bars

    def usable(runs: list[_Run]) -> list[_Run]:
        return [r for r in runs if r.start >= spacing and r.end - r.start >= spacing and r.end < bars.total]

    if bars.energy:
        usual = quantiles(bars.energy, n=4)[2] if len(bars.energy) > 1 else bars.energy[0]
        quiet = [level < usual * layout.quiet_level for level in bars.energy]
        for i in range(1, len(quiet) - 1):  # ignore a single loud bar, such as a drum fill
            if not quiet[i] and quiet[i - 1] and quiet[i + 1]:
                quiet[i] = True
        position, runs = 0, []
        for is_quiet, group in groupby(quiet):
            length = len(list(group))
            if is_quiet and position > 0 and position + length < bars.total:
                runs.append(_Run(bars.snap(position), bars.snap(position + length)))
            position += length
        return usable(runs) or usable(bars.runs_of(Section.DOWN))
    return usable(bars.runs_of(Section.DOWN)) or usable(bars.runs_of(Section.BRIDGE))


def _drops(bars: _Bars, breakdowns: list[_Run]) -> list[_Run]:
    """Choruses, without any part that is in a breakdown."""
    drops = []
    for run in bars.runs_of(Section.CHORUS):
        cuts = [b.end for b in breakdowns if run.start < b.end < run.end]
        edges = [run.start, *cuts, run.end]
        pieces = [_Run(a, b) for a, b in zip(edges, edges[1:])]
        drops += [p for p in pieces if not any(b.start <= p.start < b.end for b in breakdowns)]
    return drops


def plan_cues(track: Track, layout: Layout) -> Plan:
    bars = _Bars(track)
    if bars.total < 2:
        return Plan((), ("the track has no usable beat grid",))

    spacing = layout.min_spacing_bars
    notes: list[str] = []
    main: dict[str, int] = {"A": 0}

    def clear(bar: int, others) -> bool:
        return 0 <= bar < bars.total and all(abs(bar - other) >= spacing for other in others)

    breakdowns = _breakdowns(bars, layout)
    if breakdowns:
        main["C"] = breakdowns[0].start
    else:
        notes.append("no breakdown found")

    drops = _drops(bars, breakdowns)
    drop = next((d for d in drops if d.start >= main.get("C", 0) + spacing), None)
    if drop:
        main["D"] = drop.start
    else:
        notes.append("no drop found")

    outros = bars.runs_of(Section.OUTRO)
    wanted = outros[-1].start if outros else 0
    earliest, latest = bars.total - layout.mix_out_max_bars, bars.total - layout.mix_out_min_bars
    for bar in (min(max(wanted, earliest), latest), latest):
        if bar >= max(main.values()) + spacing:
            main["E"] = bar
            break
    else:
        notes.append("no room for a mix-out cue")

    if clear(layout.second_cue_bars, main.values()):
        main["B"] = layout.second_cue_bars
    else:
        notes.append("16-bar cue left out, too close to another cue")

    labels = {
        "A": layout.label_start, "B": layout.label_second, "C": layout.label_breakdown,
        "D": layout.label_drop, "E": layout.label_mix_out,
    }  # fmt: skip
    hot = [Cue(pad, labels[pad], bars.ms(main[pad])) for pad in sorted(main)]
    taken = set(main.values())

    def loop(pad: str, label: str, bar: int) -> None:
        hot.append(Cue(pad, label, bars.ms(bar), bars.ms(bar + layout.loop_bars), layout.loop_bars * 4))
        taken.add(bar)

    # The outro loop is worked out before the vocals so that a vocal can't take its place.
    outro_loop = next(
        (
            bars.total - back
            for back in (layout.outro_loop_bars_from_end, layout.outro_loop_fallback_bars)
            if back >= layout.loop_bars and clear(bars.total - back, taken)
        ),
        None,
    )
    if outro_loop is None:
        notes.append("no room for an outro loop")
    else:
        taken.add(outro_loop)

    pads = iter("FG"[: layout.vocal_loops])
    for span in sorted(track.vocals, key=lambda s: s.start_ms):
        inside = [
            b for b in range(bars.total - layout.loop_bars + 1)
            # A singer often starts just ahead of the bar line, or just after it.
            if bars.ms(b) >= span.start_ms - _half_bar(bars, b)
            and bars.ms(b + layout.loop_bars) <= span.end_ms + _half_bar(bars, b)
        ]  # fmt: skip
        spot = next((b for b in inside if clear(b, taken)), None)
        if spot is None:
            continue
        pad = next(pads, None)
        if pad is None:
            break
        loop(pad, layout.label_vocal, spot)
    if outro_loop is not None:
        loop("H", layout.label_outro_loop, outro_loop)

    memory = {bar: labels[pad] for pad, bar in main.items()}
    if len(breakdowns) > 1 and clear(breakdowns[1].start, memory):
        memory[breakdowns[1].start] = layout.label_breakdown_2
    if big := _big_drop(bars, drops, drop):
        if clear(big.start, memory):
            memory[big.start] = layout.label_big_drop

    return Plan(
        tuple(hot) + tuple(Cue(None, label, bars.ms(bar)) for bar, label in sorted(memory.items())),
        tuple(notes),
    )


def _half_bar(bars: _Bars, bar: int) -> float:
    return (bars.ms(bar + 1) - bars.ms(bar)) / 2


def _big_drop(bars: _Bars, drops: list[_Run], first: _Run | None) -> _Run | None:
    """The loudest chorus, when it is clearly louder than the one already on pad D."""
    if not bars.energy or first is None:
        return None
    loudness = {d: mean(bars.energy[d.start : d.end]) for d in drops}
    loudest = max(drops, key=loudness.__getitem__)
    return loudest if loudness[loudest] > loudness[first] * 1.02 else None
