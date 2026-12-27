"""Spot beat grids that would put cues in the wrong place."""

from __future__ import annotations

from statistics import median

from .model import Track

MIN_BARS = 16


def grid_problem(track: Track) -> str | None:
    """Say what looks wrong with the beat grid, or None when it looks fine."""
    beats = track.beats
    if len(beats) < MIN_BARS * 4:
        return "the beat grid is missing or very short"
    gaps = [b.ms - a.ms for a, b in zip(beats, beats[1:])]
    if min(gaps) <= 0:
        return "the beat grid runs backwards in places"
    if any(b.in_bar != a.in_bar % 4 + 1 for a, b in zip(beats, beats[1:])):
        return "the bar count restarts partway through"
    usual = median(gaps)
    if sum(abs(gap - usual) > usual * 0.08 for gap in gaps) > len(gaps) * 0.02:
        return "the tempo jumps around"
    # Phrases start on downbeats. When many don't, the grid was moved, or its "1" is on the wrong beat.
    off = sum(1 for p in track.phrases if p.beat < len(beats) and beats[p.beat].in_bar != 1)
    if track.phrases and off / len(track.phrases) > 0.25:
        return "the first beat of the bar doesn't line up with the phrases"
    return None
