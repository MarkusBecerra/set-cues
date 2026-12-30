from set_cues.model import Beat, Phrase, Section, Span, Track

BAR_MS = 2000.0  # 120 BPM, 4 beats of 500 ms


def make_track(bars=128, sections=(), quiet=(), end_bar=None, vocals=(), lead_in=0, energy=True, **kw):
    """Build a track. `sections` is [(bar, Section)], `quiet` and `vocals` are [(first_bar, last_bar)]."""
    beats = [Beat(i * 500.0, 4 - lead_in + i + 1) for i in range(lead_in)]
    beats += [Beat((lead_in + i) * 500.0, i % 4 + 1) for i in range(bars * 4)]
    offset = lead_in * 500.0
    levels = tuple(0.2 if any(a <= b < z for a, z in quiet) else 0.8 for b in range(bars))
    return Track(
        id=kw.pop("id", "1"),
        title=kw.pop("title", "Test Track"),
        beats=tuple(beats),
        phrases=tuple(Phrase(s, lead_in + bar * 4) for bar, s in sections),
        end_beat=None if end_bar is None else lead_in + end_bar * 4,
        bar_energy=levels if energy else (),
        vocals=tuple(Span(offset + a * BAR_MS, offset + z * BAR_MS) for a, z in vocals),
        **kw,
    )


I, V, B, C, O, D, U = (
    Section.INTRO, Section.VERSE, Section.BRIDGE, Section.CHORUS, Section.OUTRO, Section.DOWN, Section.UP,
)
CLUB = [(0, I), (16, U), (48, D), (64, C), (80, U), (96, C), (112, O)]
