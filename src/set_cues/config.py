"""Settings: where cues go, what they are called, and which playlists are used."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path


class SettingsError(Exception):
    """The settings file has a mistake in it."""


@dataclass(frozen=True)
class Layout:
    second_cue_bars: int = 16  # pad B, counted from the first downbeat
    min_spacing_bars: int = 8  # no two cues sit closer than this
    mix_out_min_bars: int = 16  # pad E stays between these two, counted back from the end
    mix_out_max_bars: int = 32
    outro_loop_bars_from_end: int = 16
    outro_loop_fallback_bars: int = 8
    loop_bars: int = 4
    vocal_loops: int = 2  # pads F and G
    quiet_level: float = 0.6  # a bar is "quiet" below this share of the track's usual loudness

    label_start: str = "auto: first beat"
    label_second: str = "auto: 16 bars"
    label_breakdown: str = "auto: breakdown"
    label_drop: str = "auto: drop"
    label_mix_out: str = "auto: mix out"
    label_vocal: str = "auto: vocal loop"
    label_outro_loop: str = "auto: outro loop"
    label_breakdown_2: str = "auto: breakdown 2"
    label_big_drop: str = "auto: big drop"


@dataclass(frozen=True)
class Playlists:
    todo: str = "Need Cues"
    done: str = "Cues Done"
    check_grid: str = "Check Grid"


@dataclass(frozen=True)
class Settings:
    layout: Layout = field(default_factory=Layout)
    playlists: Playlists = field(default_factory=Playlists)


def _section(cls, data: object, name: str):
    if not isinstance(data, dict):
        raise SettingsError(f"[{name}] should be a section with settings under it.")
    known = {f.name: f for f in fields(cls)}
    for key, value in data.items():
        if key not in known:
            raise SettingsError(f"[{name}] has an unknown setting: {key}")
        default = known[key].default
        if isinstance(default, str):
            ok = isinstance(value, str) and value.strip() != ""
        elif isinstance(default, int):
            ok = isinstance(value, int) and not isinstance(value, bool) and value >= (0 if key == "vocal_loops" else 1)
        else:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1
        if not ok:
            raise SettingsError(f"[{name}] {key} can't be {value!r}. The default is {default!r}.")
    return cls(**data)


def load_settings(path: Path | None) -> Settings:
    if path is None:
        return Settings()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise SettingsError(f"Can't read the settings file {path}: {err.strerror}") from err
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        raise SettingsError(f"The settings file {path} has a typo: {err}") from err
    if unknown := set(data) - {"layout", "playlists"}:
        raise SettingsError(f"Unknown section in the settings file: {', '.join(sorted(unknown))}")
    layout = _section(Layout, data.get("layout", {}), "layout")
    if layout.vocal_loops > 2:
        raise SettingsError("[layout] vocal_loops can be 0, 1 or 2, because only pads F and G are free.")
    if layout.mix_out_min_bars > layout.mix_out_max_bars:
        raise SettingsError("[layout] mix_out_min_bars can't be larger than mix_out_max_bars.")
    playlists = _section(Playlists, data.get("playlists", {}), "playlists")
    if len({playlists.todo, playlists.done, playlists.check_grid}) < 3:
        raise SettingsError("[playlists] needs three different names.")
    return Settings(layout, playlists)
