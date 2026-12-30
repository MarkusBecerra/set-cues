from dataclasses import replace

import pytest

from helpers import BAR_MS, CLUB, B, C, D, I, O, U, V, make_track
from set_cues.config import Layout
from set_cues.placement import plan_cues


def bars(plan):
    return {c.pad: c.ms / BAR_MS for c in plan.hot}


def memory(plan):
    return {c.label: c.ms / BAR_MS for c in plan.memory}


# The pads are Markus's. How each spot is found follows the written rules in the creator's videos, see docs/cue-system.md.
LONG = [(0, I), (16, U), (32, C), (48, D), (64, C), (80, D), (96, C), (144, O)]  # two breakdowns, long last drop
LONG_QUIET = [(48, 64), (80, 96)]


def test_club_track_gets_all_eight_pads():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(20, 26), (66, 72), (100, 108)]), Layout())
    assert bars(plan) == {"A": 0, "B": 16, "C": 48, "D": 64, "E": 96, "F": 20, "G": 66, "H": 120}
    assert [c.label for c in plan.hot] == [
        "auto: first beat", "auto: 16 bars", "auto: breakdown", "auto: drop", "auto: exit",
        "auto: vocal loop", "auto: vocal loop", "auto: outro loop (4 bars)"]
    assert [c.pad for c in plan.hot if c.active] == ["H"]


def test_the_track_shown_in_the_video_comes_out_the_same():
    # "Girl In The Club", read off the screen: about 184 bars at 128 BPM.
    sections = [(0, I), (8, U), (16, C), (32, D), (40, U), (48, C), (64, U), (80, C), (94, D), (100, U), (120, C),
                (152, C), (160, C), (168, D), (176, O)]  # fmt: skip
    track = make_track(184, sections, quiet=[(0, 8), (32, 48), (64, 80), (94, 120), (168, 184)])
    faster = replace(track, beats=tuple(replace(b, ms=b.ms * 120 / 128) for b in track.beats))
    plan = plan_cues(faster, Layout())
    at = {pad: bar * 128 / 120 for pad, bar in bars(plan).items()}
    assert (at["A"], at["C"], at["D"], at["E"]) == (0, 32, 48, 160)
    assert 176 < at["H"] <= 180
    assert {bar * 128 / 120 for bar in memory(plan).values()} == {0, 8, 32, 48, 64, 80, 94, 120, 152}


def test_first_cue_is_the_first_downbeat_not_the_first_beat():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], lead_in=2), Layout())
    assert plan.pad("A").ms == 1000.0


def test_breakdown_follows_the_quiet_part_even_when_the_phrase_label_says_verse():
    # The first track in the videos: its "bridge" is loud, and the real breakdown sits inside a verse.
    sections = [(0, I), (16, V), (52, B), (68, V), (120, C), (184, O)]
    plan = plan_cues(make_track(216, sections, quiet=[(104, 120)]), Layout())
    assert bars(plan)["C"] == 104 and bars(plan)["D"] == 120


def test_breakdown_falls_back_to_phrase_labels_without_a_waveform():
    plan = plan_cues(make_track(128, CLUB, energy=False), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 64


def test_by_labels_the_build_up_still_belongs_to_the_breakdown():
    sections = [(0, I), (16, C), (48, D), (56, U), (64, C), (112, O)]
    plan = plan_cues(make_track(128, sections, energy=False), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 64


def test_drop_needs_no_chorus_label():
    plan = plan_cues(make_track(128, [(0, I), (16, U), (112, O)], quiet=[(48, 64)]), Layout())
    assert bars(plan)["D"] == 64


def test_drop_is_where_the_music_comes_back_not_inside_the_breakdown():
    plan = plan_cues(make_track(128, [(0, I), (48, V), (64, C), (96, O)], quiet=[(48, 80)]), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 80


def test_the_beat_coming_in_after_the_intro_is_not_the_drop():
    plan = plan_cues(make_track(128, CLUB, quiet=[(0, 16), (48, 64)]), Layout())
    assert bars(plan)["C"] == 48 and bars(plan)["D"] == 64
    assert memory(plan)["auto: beat in"] == 16


def test_without_a_clear_breakdown_c_and_d_are_guesses_that_say_so():
    plan = plan_cues(make_track(128, [(0, I), (16, U), (64, C), (88, U), (112, O)], quiet=[(0, 16), (112, 128)]), Layout())
    assert (plan.pad("C").label, plan.pad("D").label) == ("auto: breakdown (check)", "auto: drop (check)")
    assert bars(plan)["B"] == 16  # a guess never takes the place of the 16-bar cue
    assert bars(plan)["C"] == 64 and bars(plan)["D"] == 88
    assert not any("check" in label for label in memory(plan))
    assert len(plan.notes) == 2


def test_a_short_quiet_moment_does_not_hide_a_labelled_breakdown():
    plan = plan_cues(make_track(128, CLUB, quiet=[(30, 32)]), Layout())
    assert bars(plan)["C"] == 48


@pytest.mark.parametrize("last_drop,expected", [(112, 112), (120, 120), (96, 128)])
def test_exit_is_the_last_drop_or_16_bars_before_the_outro_when_that_drop_is_long(last_drop, expected):
    sections = [(0, I), (16, U), (48, D), (64, C), (last_drop - 16, D), (last_drop, C), (128, C), (144, O)]
    track = make_track(160, sections, quiet=[(48, 64), (last_drop - 16, last_drop)])
    assert bars(plan_cues(track, Layout()))["E"] == expected


def test_exit_moves_to_a_later_phrase_when_the_track_has_one_drop():
    sections = [(0, I), (32, D), (48, C), (64, C), (80, O)]
    assert bars(plan_cues(make_track(96, sections, quiet=[(32, 48)]), Layout()))["E"] == 64


def test_exit_is_left_out_when_nothing_fits_after_the_only_drop():
    plan = plan_cues(make_track(56, [(0, I), (16, D), (32, C), (48, O)], quiet=[(16, 32)]), Layout())
    assert bars(plan)["D"] == 32 and "E" not in bars(plan)
    assert "no room for an exit cue" in plan.notes


@pytest.mark.parametrize("sections,start,length", [
    ([(112, O)], 120, 4),  # 16 bars of outro: wait 8
    ([(120, O)], 121, 4),  # short: one bar in, away from the crash
    ([(112, O), (120, O)], 121, 4),  # never on the first bar of a phrase
    ([(124, O)], 125, 2),  # 4 bars don't fit
])
def test_outro_loop(sections, start, length):
    head = [(0, I), (16, U), (48, D), (64, C)]
    loop = plan_cues(make_track(128, head + sections, quiet=[(48, 64)]), Layout()).pad("H")
    assert loop.ms / BAR_MS == start and loop.loop_end_ms - loop.ms == length * BAR_MS
    assert loop.loop_beats == length * 4 and loop.label == f"auto: outro loop ({length} bars)"


def test_a_very_long_outro_does_not_trap_the_track_in_a_loop_far_from_the_end():
    sections = [(0, I), (32, D), (48, C), (80, O)]
    plan = plan_cues(make_track(160, sections, quiet=[(32, 48), (96, 112)]), Layout())
    assert bars(plan)["H"] == 136
    # The rest still goes by the outro that rekordbox found.
    assert bars(plan)["E"] == 64
    assert "auto: breakdown 2" not in memory(plan)


def test_a_long_outro_keeps_the_exit_and_the_guesses_out_of_it():
    sections = [(0, I), (48, D), (80, C), (112, O)]
    assert bars(plan_cues(make_track(160, sections, quiet=[(48, 80)]), Layout()))["E"] == 96
    assert "D" not in bars(plan_cues(make_track(160, [(0, I), (16, C), (40, U), (80, O)]), Layout()))


def test_a_tiny_outro_puts_the_loop_just_before_it():
    plan = plan_cues(make_track(128, CLUB[:-1] + [(126, O)], quiet=[(48, 64)]), Layout())
    assert bars(plan)["H"] == 122 and plan.pad("H").loop_beats == 16
    assert bars(plan)["E"] <= 122 - 16


def test_the_outro_loop_never_traps_the_track_before_its_last_drop():
    sections = [(0, I), (32, D), (48, C), (106, D), (122, C), (126, O)]
    loop = plan_cues(make_track(128, sections, quiet=[(32, 48), (106, 122)]), Layout()).pad("H")
    assert loop.ms / BAR_MS == 124 and loop.loop_beats == 8


@pytest.mark.parametrize("sections,quiet,total,energy,expected", [
    ([(0, I), (16, D), (32, C), (64, D), (80, C), (88, O)], [(16, 32), (64, 80)], 96, True, 48),
    ([(0, I), (16, D), (48, C), (80, C), (96, D), (112, O)], [], 128, False, 80),
])
def test_exit_never_jumps_into_a_breakdown(sections, quiet, total, energy, expected):
    plan = plan_cues(make_track(total, sections, quiet=quiet, energy=energy), Layout())
    assert bars(plan)["E"] == expected


def test_exit_comes_after_a_guessed_drop():
    sections = [(0, I), (64, V), (108, D), (148, V), (164, U), (184, O)]
    plan = plan_cues(make_track(192, sections, energy=False), Layout())
    assert plan.pad("D").label == "auto: drop (check)" and bars(plan)["E"] == 164


def test_exit_takes_the_latest_lively_spot_between_late_breakdowns():
    sections = [(0, I), (16, D), (32, C), (64, D), (84, C), (96, D), (112, C), (120, O)]
    plan = plan_cues(make_track(128, sections, quiet=[(16, 32), (64, 84), (96, 112)]), Layout())
    assert bars(plan)["E"] == 84


def test_exit_keeps_16_bars_of_room_when_a_phrase_allows_it():
    sections = [(0, I), (20, V), (28, D), (32, V), (36, C), (44, C), (68, U), (84, U), (92, O)]
    plan = plan_cues(make_track(96, sections, quiet=[(36, 52), (72, 80)]), Layout())
    assert bars(plan)["E"] == 68


def test_a_long_loud_outro_right_after_a_breakdown_is_the_drop():
    plan = plan_cues(make_track(128, [(0, I), (48, D), (64, O)], quiet=[(48, 64)]), Layout())
    assert bars(plan)["D"] == 64 and bars(plan)["E"] == 88 and bars(plan)["H"] == 104


def test_cues_inside_a_long_outro_stay_in_step_with_its_8_bar_blocks():
    plan = plan_cues(make_track(130, [(0, I), (48, D), (64, O)], quiet=[(48, 64)]), Layout())
    assert bars(plan)["H"] == 112 and bars(plan)["E"] == 96


def test_a_tiny_outro_after_a_tiny_phrase_still_gets_a_loop():
    sections = [(0, I), (48, D), (64, C), (124, U), (126, O)]
    assert bars(plan_cues(make_track(128, sections, quiet=[(48, 64)]), Layout()))["H"] == 120


def test_exit_is_left_out_when_the_only_spot_left_is_a_guess_inside_a_breakdown():
    sections = [(0, I), (16, C), (80, D), (96, U), (112, O)]
    plan = plan_cues(make_track(128, sections, quiet=[(80, 118)]), Layout())
    assert plan.pad("D").label == "auto: drop (check)" and "E" not in bars(plan)
    assert "no room for an exit cue" in plan.notes


def test_exit_goes_before_a_breakdown_that_runs_into_the_outro():
    sections = [(0, I), (48, D), (64, C), (128, O)]
    plan = plan_cues(make_track(144, sections, quiet=[(48, 64), (110, 128)]), Layout())
    assert bars(plan)["E"] == 94


def test_exit_skips_a_drop_that_goes_straight_back_to_quiet():
    sections = [(0, I), (32, D), (40, C), (64, D), (80, D), (96, O)]
    plan = plan_cues(make_track(112, sections, quiet=[(32, 40), (64, 78), (80, 96)]), Layout())
    assert bars(plan)["E"] == 48


def test_outro_counts_back_from_where_the_music_ends_not_the_silence():
    plan = plan_cues(make_track(140, CLUB, quiet=[(48, 64)], end_bar=128), Layout())
    assert bars(plan)["H"] == 120


def test_the_outro_loop_can_be_left_inactive():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)]), Layout(outro_loop_active=False))
    assert not plan.pad("H").active


def test_memory_cues_count_down_to_every_breakdown_and_drop_and_the_end():
    plan = plan_cues(make_track(160, LONG, quiet=LONG_QUIET), Layout())
    assert memory(plan) == {
        "auto: first beat": 0, "auto: breakdown": 48, "auto: drop": 64, "auto: breakdown 2": 80, "auto: drop 2": 96,
        "auto: ending soon": 144}  # fmt: skip


def test_ending_soon_prefers_45_to_65_seconds_and_is_left_out_under_30():
    head = [(0, I), (16, U), (48, D), (64, C)]
    def ending(*starts):
        track = make_track(128, head + [(b, C) for b in starts] + [(120, O)], quiet=[(48, 64)])
        return memory(plan_cues(track, Layout())).get("auto: ending soon")
    assert ending(88, 100, 112) == 100
    assert ending(112) == 112
    assert ending(114) is None


def test_tracks_over_ten_minutes_get_no_breakdown_memory_cues():
    plan = plan_cues(make_track(320, [(0, I), (48, D), (64, C), (290, O)], quiet=[(48, 64)]), Layout())
    assert list(memory(plan)) == ["auto: first beat", "auto: drop", "auto: ending soon"]


def test_never_more_memory_cues_than_rekordbox_allows():
    quiet = [(b, b + 8) for b in range(16, 200, 16)]
    plan = plan_cues(make_track(250, [(0, I), (216, C), (224, C), (240, O)], quiet=quiet), Layout())
    assert len(plan.memory) == 10
    assert {"auto: breakdown", "auto: drop", "auto: ending soon"} <= set(memory(plan))


def test_the_16_bar_cue_is_a_hot_cue_only():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)]), Layout())
    assert bars(plan)["B"] == 16 and 16 not in memory(plan).values()


@pytest.mark.parametrize("breakdown", [16, 12, 20])
def test_the_16_bar_cue_gives_way_when_it_would_crowd_another_pad(breakdown):
    sections = [(0, I), (breakdown, D), (breakdown + 16, C), (112, O)]
    plan = plan_cues(make_track(128, sections, quiet=[(breakdown, breakdown + 16)]), Layout())
    assert "B" not in bars(plan) and bars(plan)["C"] == breakdown
    assert any("16-bar cue" in n for n in plan.notes)


def test_a_late_second_cue_gives_way_to_the_exit():
    track = make_track(160, LONG, quiet=LONG_QUIET)
    usual = plan_cues(track, Layout())
    late = plan_cues(track, Layout(second_cue_bars=int(bars(usual)["E"]) - 4))
    assert "B" not in bars(late)
    assert {k: v for k, v in bars(usual).items() if k != "B"} == bars(late)


def test_a_vocal_that_starts_at_16_bars_keeps_its_loop():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(16, 20)]), Layout())
    assert bars(plan)["B"] == bars(plan)["F"] == 16


def test_the_16_bar_cue_can_be_moved_or_turned_off():
    track = make_track(128, CLUB, quiet=[(48, 64)])
    moved = plan_cues(track, Layout(second_cue_bars=32)).pad("B")
    assert moved.ms / BAR_MS == 32 and moved.label == "auto: 32 bars"
    assert plan_cues(track, Layout(second_cue_bars=0)).pad("B") is None


def test_memory_cues_also_mark_where_a_verse_starts():
    sections = [(0, I), (16, V), (32, V), (48, C), (64, V), (80, B), (96, C), (144, O)]
    plan = plan_cues(make_track(160, sections, quiet=[(80, 96)]), Layout())
    assert memory(plan) == {
        "auto: first beat": 0, "auto: verse": 16, "auto: verse 2": 64, "auto: breakdown": 80, "auto: drop": 96,
        "auto: ending soon": 144}  # fmt: skip


def test_a_verse_inside_a_breakdown_or_after_ending_soon_gets_no_memory_cue():
    sections = [(0, I), (16, C), (48, B), (56, V), (72, C), (104, C), (120, V), (136, O)]
    plan = plan_cues(make_track(144, sections, quiet=[(48, 72)]), Layout())
    assert "auto: ending soon" in memory(plan) and "auto: verse" not in memory(plan)


def test_one_long_vocal_fills_the_pads_without_landing_on_another_cue():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(48, 90)]), Layout())
    assert [bars(plan)[p] for p in "FG"] == [49, 57]


def test_vocals_near_a_cue_still_get_a_loop():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(50, 55)]), Layout())
    assert bars(plan)["F"] == 50


def test_snippets_shorter_than_the_loop_are_not_vocal_loops():
    plan = plan_cues(make_track(128, CLUB, quiet=[(48, 64)], vocals=[(28, 30)]), Layout())
    assert "F" not in bars(plan)


def test_memory_cues_and_loops_keep_their_distance_on_any_track():
    for total in range(2, 200, 7):
        for quiet in range(0, total, 5):
            for chorus in range(0, total, 9):
                for outro in (None, total * 3 // 4, total - 5):
                    sections = [(0, I), (chorus, C)] + ([(outro, O)] if outro and outro > chorus else [])
                    t = make_track(total, sections, quiet=[(quiet, quiet + 10)], vocals=[(0, total)])
                    plan = plan_cues(t, Layout())
                    loops = [c for c in plan.hot if c.loop_end_ms]
                    for group in (loops, plan.memory):
                        at = sorted(c.ms / BAR_MS for c in group)
                        assert all(b - a >= 8 for a, b in zip(at, at[1:])), (total, quiet, chorus, outro, at)
                    assert all(0 <= c.ms < (c.loop_end_ms or c.ms + 1) <= total * BAR_MS for c in plan.cues)
                    main = [bars(plan)[p] for p in "ACDE" if p in bars(plan)]
                    assert main == sorted(main), (total, quiet, chorus, outro, main)
