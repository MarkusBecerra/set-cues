from pathlib import Path

import pytest

from set_cues.config import Settings, SettingsError, load_settings


def write(tmp_path, text):
    path = tmp_path / "settings.toml"
    path.write_text(text)
    return path


def test_the_settings_file_we_ship_matches_the_defaults():
    assert load_settings(Path(__file__).parent.parent / "settings.toml") == Settings()


def test_one_setting_can_be_changed(tmp_path):
    settings = load_settings(write(tmp_path, '[playlists]\ntodo = "needcue"\n'))
    assert settings.playlists.todo == "needcue" and settings.playlists.done == "Cues Done"


@pytest.mark.parametrize("text", [
    "[layout]\nloop_bar = 8", "[layout]\nloop_bars = \"8\"", "[layout]\nmin_spacing_bars = -1",
    "[layuot]\n", "[layout", "[layout]\nvocal_loops = 4", "[layout]\noutro_loop_active = 1",
    "[layout]\nloop_bars = true",
])
def test_mistakes_are_reported(tmp_path, text):
    with pytest.raises(SettingsError):
        load_settings(write(tmp_path, text))


def test_missing_file(tmp_path):
    with pytest.raises(SettingsError):
        load_settings(tmp_path / "nope.toml")
