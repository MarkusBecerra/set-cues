from dataclasses import replace

import pytest

from helpers import CLUB, make_track
from set_cues.grid import grid_problem
from set_cues.model import Beat


def test_a_steady_grid_is_fine():
    assert grid_problem(make_track(sections=CLUB)) is None


def test_one_odd_beat_is_tolerated():
    track = make_track(sections=CLUB)
    beats = [Beat(b.ms + (60 if i >= 200 else 0), b.in_bar) for i, b in enumerate(track.beats)]
    assert grid_problem(replace(track, beats=tuple(beats))) is None


@pytest.mark.parametrize("change,reason", [
    (lambda beats: beats[:20], "very short"),
    (lambda beats: beats[:100] + beats[101:], "bar count restarts"),
    (lambda beats: beats[:9] + (beats[8],) + beats[10:], "runs backwards"),
    (lambda beats: tuple(Beat(b.ms + (90 if i % 8 == 0 else 0), b.in_bar) for i, b in enumerate(beats)), "tempo"),
    (lambda beats: tuple(Beat(b.ms, b.in_bar % 4 + 1) for b in beats), "doesn't line up"),
])
def test_broken_grids_are_named(change, reason):
    track = make_track(sections=CLUB)
    assert reason in grid_problem(replace(track, beats=tuple(change(tuple(track.beats)))))
