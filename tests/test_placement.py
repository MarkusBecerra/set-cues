from dataclasses import replace

import pytest

from helpers import BAR_MS, CLUB, B, C, I, O, U, V, make_track
from set_cues.config import Layout
from set_cues.placement import plan_cues


def bars(plan):
    return {c.pad: c.ms / BAR_MS for c in plan.hot}


def memory(plan):
    return {c.label: c.ms / BAR_MS for c in plan.memory}


def test_club_track_gets_the_five_main_cues_and_outro_loop():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)]), Layout())
    assert bars(plan) == {"A": 0, "B": 16, "C": 48, "D": 64, "E": 96 + 16, "H": 120}
    assert [c.label for c in plan.hot][:5] == [
        "auto: first beat", "auto: 16 bars", "auto: breakdown", "auto: drop", "auto: mix out"]


def test_first_cue_is_the_first_downbeat_not_the_first_beat():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], lead_in=2), Layout())
    assert plan.pad("A").ms == 1000.0
    assert plan.pad("B").ms == 1000.0 + 16 * BAR_MS


def test_breakdown_follows_the_quiet_part_even_when_the_phrase_label_says_verse():
    # The track in the video: its "bridge" is loud, and the real breakdown sits inside a verse.
    sections = [(0, I), (16, V), (52, B), (68, V), (120, C), (184, O)]
    plan = plan_cues(make_track(216, sections, quiet=[(104, 120)]), Layout())
    assert bars(plan)["C"] == 104
    assert bars(plan)["D"] == 120


def test_breakdown_falls_back_to_phrase_labels_without_a_waveform():
    plan = plan_cues(make_track(128, CLUB, energy=False), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 64


def test_quiet_intro_and_quiet_ending_are_not_breakdowns():
    plan = plan_cues(make_track(128, [(0, I), (16, U), (64, C), (112, O)], quiet=[(0, 16), (112, 128)]), Layout())
    assert "C" not in bars(plan)
    assert bars(plan)["D"] == 64
    assert any("breakdown" in n for n in plan.notes)


def test_missing_chorus_is_left_empty_and_reported():
    plan = plan_cues(make_track(128, [(0, I), (16, U), (112, O)], quiet=[(48, 64)]), Layout())
    assert "D" not in bars(plan)
    assert any("drop" in n for n in plan.notes)


def test_16_bar_cue_gives_way_when_it_crowds_the_breakdown():
    plan = plan_cues(make_track(128, [(0, I), (36, C), (112, O)], quiet=[(20, 36)]), Layout())
    assert "B" not in bars(plan) and bars(plan)["C"] == 20


@pytest.mark.parametrize("outro,expected", [(104, 104), (80, 96), (124, 112), (None, 96)])
def test_mix_out_stays_16_to_32_bars_before_the_end(outro, expected):
    sections = [(0, I), (16, U), (64, C)] + ([(outro, O)] if outro else [])
    assert bars(plan_cues(make_track(128, sections, quiet=[(48, 64)]), Layout()))["E"] == expected


def test_mix_out_counts_back_from_where_the_music_ends_not_the_silence():
    plan = plan_cues(make_track(140, CLUB, quiet=[(48, 64)], end_bar=128), Layout())
    assert bars(plan)["E"] == 112


def test_outro_loop_sits_16_bars_out_or_8_when_that_crowds_the_mix_out():
    far = plan_cues(make_track(128, [(0, I), (64, C), (96, O)], quiet=[(48, 64)]), Layout())
    near = plan_cues(make_track(128, CLUB, quiet=[(48, 64)]), Layout())
    assert bars(far)["H"] == 112 and bars(near)["H"] == 120
    loop = far.pad("H")
    assert loop.loop_end_ms - loop.ms == 4 * BAR_MS


def test_memory_cues_match_the_main_cues_plus_second_breakdown_and_big_drop():
    sections = [(0, I), (32, U), (48, V), (64, C), (80, U), (96, V), (112, C), (128, O)]
    track = make_track(160, sections, quiet=[(48, 64), (96, 112)])
    levels = list(track.bar_energy)
    levels[112:128] = [1.0] * 16
    plan = plan_cues(replace(track, bar_energy=tuple(levels)), Layout())
    assert memory(plan) == {
        "auto: first beat": 0, "auto: 16 bars": 16, "auto: breakdown": 48, "auto: drop": 64,
        "auto: breakdown 2": 96, "auto: big drop": 112, "auto: mix out": 128}


def test_no_big_drop_when_the_first_chorus_is_the_loudest():
    assert "auto: big drop" not in memory(plan_cues(make_track(128, CLUB, quiet=[(48, 64)]), Layout()))


def test_vocal_loops_go_on_f_and_g_inside_the_vocal_and_clear_of_other_cues():
    track = make_track(160, [(0, I), (64, C), (128, O)], quiet=[(48, 64)], vocals=[(24, 40), (64, 90), (100, 110)])
    plan = plan_cues(track, Layout())
    assert bars(plan)["F"] == 24 and bars(plan)["G"] == 72
    assert plan.pad("F").loop_end_ms - plan.pad("F").ms == 4 * BAR_MS


def test_snippets_shorter_than_the_loop_are_not_vocal_loops():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(28, 30)]), Layout())
    assert "F" not in bars(plan)


def test_nothing_is_ever_closer_than_eight_bars():
    for total in range(24, 200, 7):
        for quiet in range(4, total, 5):
            for chorus in range(0, total, 9):
                sections = [(0, I), (chorus, C)]
                t = make_track(total, sections, quiet=[(quiet, quiet + 10)], vocals=[(0, total)])
                plan = plan_cues(t, Layout())
                for group in (plan.hot, plan.memory):
                    at = sorted(c.ms / BAR_MS for c in group)
                    assert all(b - a >= 8 for a, b in zip(at, at[1:])), (total, quiet, chorus, at)
                    assert all(0 <= x < total for x in at)


def test_drop_is_where_the_music_comes_back_not_inside_the_breakdown():
    plan = plan_cues(make_track(128, [(0, I), (48, V), (64, C), (96, O)], quiet=[(48, 80)]), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 80


def test_a_short_quiet_moment_does_not_hide_a_labelled_breakdown():
    plan = plan_cues(make_track(128, CLUB, quiet=[(30, 32)]), Layout())
    assert bars(plan)["C"] == 48
