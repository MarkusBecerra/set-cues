"""Whole runs against a made-up library, from the first prompt to the database."""

import json

import pytest
from pyrekordbox.masterdb import models as m

from library import FakeLibrary
from set_cues import rekordbox
from set_cues.cli import App, Cancelled
from set_cues.config import Settings
from set_cues.rekordbox import Library, LibraryError
from set_cues.state import State

OLD = [(1, 0), (2, 1000), (0, 0)]


class Session:
    def __init__(self, tmp_path, monkeypatch):
        self.lib = FakeLibrary(tmp_path / "rekordbox")
        self.folder = tmp_path / "state"
        self.running = [False]
        monkeypatch.setattr(rekordbox, "is_running", lambda: self.running[0])
        monkeypatch.setattr(rekordbox, "app_version", lambda: "7.2.20")
        monkeypatch.setattr("pyrekordbox.masterdb.database.get_rekordbox_pid", lambda: 0)

    def app(self, *answers):
        self.output, self.left = [], list(answers)

        def ask(prompt):
            self.output.append(prompt)
            if not self.left:
                raise AssertionError(f"unexpected question: {prompt}")
            answer = self.left.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer() if callable(answer) else answer

        state = State(self.folder)
        return App(Settings(), state, lambda: Library(self.lib.root, encrypted=False), ask, self.output.append)

    def run(self, *answers, **options):
        """Answers come after "rekordbox is closed" and the version question."""
        if State(self.folder).accepted_versions:
            app = self.app("", *answers)
        else:
            app = self.app("", "y", *answers)
        app.run("Need Cues", **options)
        assert not self.left, f"unused answers: {self.left}"
        return "\n".join(self.output)

    def undo(self):
        self.app("", "").undo()
        return "\n".join(self.output)


@pytest.fixture
def s(tmp_path, monkeypatch):
    return Session(tmp_path, monkeypatch)


def test_writes_cues_loops_and_labels_the_way_rekordbox_stores_them(s):
    s.lib.add_track("1", "Club Track", vocals=[(24, 40)])
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    cues = s.lib.cues("1")
    assert [(c["Kind"], c["InMsec"], c["Comment"], c["ColorTableIndex"]) for c in cues] == [
        (1, 0, "auto: first beat", 56), (2, 32000, "auto: 16 bars", 32), (3, 96000, "auto: breakdown", 5),
        (5, 128000, "auto: drop", 42), (6, 192000, "auto: exit", 56), (7, 48000, "auto: vocal loop", 22),
        (8, 64000, "auto: vocal loop", 22),
        (9, 240000, "auto: outro loop (4 bars)", 38),
        (0, 0, "auto: first beat", 0), (0, 96000, "auto: breakdown", 0), (0, 128000, "auto: drop", 0),
        (0, 192000, "auto: ending soon", 0),
    ]
    drop, loop, memory = cues[3], cues[7], cues[-1]
    assert (drop["InFrame"], drop["OutMsec"], drop["Color"], drop["BeatLoopSize"]) == (19200, -1, -1, None)
    assert (loop["OutMsec"], loop["OutFrame"], loop["BeatLoopSize"]) == (248000, 37200, 16 << 16 | 1)
    assert [c["ActiveLoop"] for c in cues] == [0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0]
    assert memory["Color"] == 255
    assert len({c["ID"] for c in cues}) == 12 and all(int(c["ID"]) < 2**32 for c in cues)
    assert {c["ContentUUID"] for c in cues} == {"uuid-1"}


def test_the_second_copy_of_the_cues_matches_the_first(s):
    s.lib.add_track("1", "Club Track")
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    (mirror,) = s.lib.rows(m.ContentCue, ContentID="1")
    copy = json.loads(mirror["Cues"])
    assert mirror["rb_cue_count"] == len(copy) == len(s.lib.cues("1"))
    assert {c["ID"] for c in copy} == {c["ID"] for c in s.lib.cues("1")}
    assert "BeatLoopSize" not in copy[0]  # rekordbox leaves empty fields out
    assert s.lib.rows(m.DjmdContent, ID="1")[0]["CueUpdated"] == str(len(copy))


def test_every_track_in_the_playlist_is_done_in_one_run(s):
    for i in range(1, 6):
        s.lib.add_track(str(i), f"Track {i}")
    s.lib.add_track("9", "Not in the playlist")
    s.lib.add_playlist("Need Cues", ["3", "1", "2", "5", "4"])
    text = s.run("")
    assert "[5/5]" in text and "Processed 5 tracks" in text
    assert s.lib.in_playlist("Cues Done") == ["3", "1", "2", "5", "4"]
    assert s.lib.cues("9") == []


def test_existing_cues_are_kept_when_you_just_press_return(s):
    s.lib.add_track("1", "Has Cues", cues=OLD)
    s.lib.add_playlist("Need Cues", ["1"])
    before = s.lib.cues("1")
    assert "Nothing to write" in s.run("")
    assert s.lib.cues("1") == before
    assert not (s.folder / "backups").exists()


def test_replace_all_removes_every_old_cue(s):
    s.lib.add_track("1", "Has Cues", cues=OLD)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("r", "")
    assert "Energy 5" not in {c["Comment"] for c in s.lib.cues("1")}
    assert len(s.lib.rows(m.ContentCue)) == 1


def test_track_by_track_only_replaces_the_ones_you_say_yes_to(s):
    s.lib.add_track("1", "One", cues=OLD)
    s.lib.add_track("2", "Two", cues=OLD)
    s.lib.add_track("3", "Three")
    s.lib.add_playlist("Need Cues", ["1", "2", "3"])
    text = s.run("t", "n", "y", "")
    assert len(s.lib.cues("1")) == 3 and len(s.lib.cues("2")) > 3 and len(s.lib.cues("3")) > 3
    assert "Kept the existing cues on 1 track." in text


def test_a_mistyped_answer_is_asked_again(s):
    s.lib.add_track("1", "One", cues=OLD)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("yes", "s")
    assert len(s.lib.cues("1")) == 3


def test_second_run_leaves_finished_tracks_alone_unless_redo(s):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    before = s.lib.cues("1")
    assert "1 track already in" in s.run()
    assert s.lib.cues("1") == before
    s.run("r", "", redo=True)
    assert {c["ID"] for c in s.lib.cues("1")} != {c["ID"] for c in before}
    assert s.lib.in_playlist("Cues Done") == ["1"]


def test_bad_grid_goes_to_check_grid_until_you_take_it_out(s):
    s.lib.add_track("1", "Off Grid", shift=1)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    assert s.lib.in_playlist("Check Grid") == ["1"] and s.lib.cues("1") == []
    assert "WAITING" in s.run()
    assert s.lib.cues("1") == []
    s.lib.remove_from("Check Grid", "1")
    s.run("")
    assert s.lib.cues("1")


@pytest.mark.parametrize("broken,reason", [
    (dict(phrases=[]), "no phrase analysis"),
    (dict(file_type=1, path="/nope.mp3"), "audio file can't be opened"),
])
def test_unusable_tracks_are_reported_and_the_rest_still_run(s, broken, reason):
    s.lib.add_track("1", "Broken", **broken)
    s.lib.add_track("2", "Fine")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    assert reason in s.run("")
    assert s.lib.cues("1") == [] and s.lib.cues("2")


def test_damaged_analysis_file_does_not_stop_the_batch(s):
    s.lib.add_track("1", "Damaged")
    s.lib.add_track("2", "Fine")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    (s.lib.root / "share/PIONEER/USBANLZ/1/ANLZ0000.EXT").write_bytes(b"PMAI\0\0\0\x1c\0\0\xff\xffgarbage")
    assert "can't be read" in s.run("")
    assert s.lib.cues("2")


def test_variable_bitrate_mp3_is_skipped_and_constant_is_not(s, tmp_path):
    for id, marker in (("1", b"Xing"), ("2", b"Info")):
        path = tmp_path / f"{id}.mp3"
        path.write_bytes(b"ID3\x04\0\0\0\0\x02\0" + bytes(256) + b"\xff\xfb\xe0\x64" + bytes(32) + marker + bytes(900))
        s.lib.add_track(id, f"MP3 {id}", file_type=1, path=path)
    s.lib.add_playlist("Need Cues", ["1", "2"])
    assert "variable bitrate" in s.run("")
    assert s.lib.cues("1") == [] and s.lib.cues("2")


def test_undo_puts_everything_back_exactly(s):
    s.lib.add_track("1", "Has Cues", cues=OLD)
    s.lib.add_track("2", "Empty")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    before = s.lib.cues("1"), s.lib.rows(m.ContentCue)[0]["Cues"]
    s.run("r", "")
    s.undo()

    def ignoring_counters(rows):
        return [{k: v for k, v in r.items() if k not in ("rb_local_usn", "updated_at")} for r in rows]

    assert ignoring_counters(s.lib.cues("1")) == ignoring_counters(before[0])
    assert s.lib.rows(m.ContentCue)[0]["Cues"] == before[1]
    assert s.lib.cues("2") == [] and s.lib.in_playlist("Cues Done") == []
    s.app("").undo()
    assert "no run to undo" in "\n".join(s.output)


def test_undo_twice_goes_back_two_runs(s):
    s.lib.add_track("1", "Has Cues", cues=OLD)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("r", "")
    s.run("r", "", redo=True)
    s.undo()
    assert len(s.lib.cues("1")) > 3
    s.undo()
    assert {c["Comment"] for c in s.lib.cues("1")} == {"Energy 5"}


def test_undo_forgets_that_a_grid_was_flagged(s):
    s.lib.add_track("1", "Off Grid", shift=1)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    s.undo()
    assert s.lib.in_playlist("Check Grid") == []
    assert "CHECK GRID" in s.run("") and s.lib.cues("1") == []


def test_undo_still_works_when_saving_fails_after_the_database_was_written(s, monkeypatch):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])

    def fail(self):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("pyrekordbox.masterdb.aux_files.MasterPlaylistXml.save", fail)
        with pytest.raises(LibraryError, match="Saving failed partway"):
            s.run("")
    assert s.lib.cues("1")
    s.undo()
    assert s.lib.cues("1") == []


def test_undo_leaves_tracks_you_edited_afterwards(s):
    s.lib.add_track("1", "Edited")
    s.lib.add_track("2", "Not edited")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    s.run("")
    with s.lib.engine.begin() as db:
        db.exec_driver_sql("DELETE FROM djmdCue WHERE ContentID='1' AND Kind=1")
    kept = s.lib.cues("1")
    assert "LEFT ALONE" in s.undo()
    assert s.lib.cues("1") == kept and s.lib.cues("2") == []


def test_waits_while_rekordbox_is_open(s):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    s.running[0] = True

    def quit_it():
        s.running[0] = False
        return ""

    s.app("", quit_it, "y", "").run("Need Cues")
    assert "still open" in "\n".join(s.output) and s.lib.cues("1")


def test_nothing_is_saved_when_rekordbox_opens_during_the_run(s):
    s.lib.add_track("1", "One", cues=OLD)
    s.lib.add_playlist("Need Cues", ["1"])
    before = s.lib.cues("1")

    def reopen():
        s.running[0] = True
        return ""

    with pytest.raises(LibraryError, match="opened again"):
        s.run("r", reopen)
    assert s.lib.cues("1") == before and s.lib.in_playlist("Cues Done") == []
    assert list((s.folder / "undo").glob("*.json")) == []


def test_nothing_is_saved_when_one_track_fails(s, monkeypatch):
    s.lib.add_track("1", "One")
    s.lib.add_track("2", "Two")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    real = Library.replace_cues

    def fail_on_two(self, content_id, plan):
        if content_id == "2":
            raise RuntimeError("disk full")
        return real(self, content_id, plan)

    monkeypatch.setattr(Library, "replace_cues", fail_on_two)
    with pytest.raises(LibraryError, match="nothing was changed: disk full"):
        s.run("")
    assert s.lib.cues("1") == []


def test_failed_backup_stops_the_run(s, monkeypatch):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    monkeypatch.setattr("shutil.copy2", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(LibraryError, match="backup failed"):
        s.run("")
    assert s.lib.cues("1") == []


def test_backup_holds_the_library_as_it_was(s):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    before = (s.lib.root / "master.db").read_bytes()
    s.run("")
    (backup,) = (s.folder / "backups").iterdir()
    assert (backup / "master.db").read_bytes() == before
    assert (backup / "masterPlaylists6.xml").exists()


@pytest.mark.parametrize("answers", [[KeyboardInterrupt()], ["", "n"], ["", "y", EOFError()]])
def test_cancelling_changes_nothing(s, answers):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    with pytest.raises(Cancelled):
        s.app(*answers).run("Need Cues")
    assert s.lib.cues("1") == []


def test_preview_asks_nothing_and_changes_nothing(s):
    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    before = (s.lib.root / "master.db").read_bytes()
    s.app().run("Need Cues", preview_only=True)
    assert "2:08" in "\n".join(s.output)
    assert (s.lib.root / "master.db").read_bytes() == before


def test_missing_playlist_says_what_to_do(s):
    with pytest.raises(LibraryError, match="Create it in rekordbox"):
        s.run()


def test_titles_cannot_control_the_terminal(s):
    s.lib.add_track("1", "Bad\x1b[2J Title")
    s.lib.add_playlist("Need Cues", ["1"])
    assert "\x1b" not in s.run("")


def test_works_on_an_encrypted_library_like_the_real_one(s):
    from pyrekordbox.masterdb.database import BLOB, deobfuscate
    from sqlcipher3 import dbapi2

    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    folder = s.lib.root / "encrypted"
    folder.mkdir()
    with dbapi2.connect(str(s.lib.root / "master.db")) as db:
        db.execute("ATTACH DATABASE ? AS locked KEY ?", (str(folder / "master.db"), deobfuscate(BLOB)))
        db.execute("SELECT sqlcipher_export('locked')")
    (s.lib.root / "share").rename(folder / "share")
    (s.lib.root / "masterPlaylists6.xml").rename(folder / "masterPlaylists6.xml")
    assert not (folder / "master.db").read_bytes().startswith(b"SQLite")

    app = s.app("", "y", "")
    app.open_library = lambda: Library(folder)
    app.run("Need Cues")
    library = Library(folder)
    assert library.read("1").track.hot_cues == 6
    assert library.playlist_ids("Cues Done") == ["1"]
    library.close()


def edit(s, sql):
    with s.lib.engine.begin() as db:
        db.exec_driver_sql(sql)


@pytest.mark.parametrize("change", ["Comment='mine'", "InMsec=64000", "Color=3", "OutMsec=66000"])
def test_undo_leaves_a_track_alone_when_a_cue_was_edited_in_place(s, change):
    s.lib.add_track("1", "Edited")
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    edit(s, f"UPDATE djmdCue SET {change} WHERE ContentID='1' AND Kind=3")
    kept = s.lib.cues("1")
    assert "LEFT ALONE" in s.undo()
    assert s.lib.cues("1") == kept
    assert s.lib.in_playlist("Cues Done") == ["1"]  # still finished, so the next run skips it


def test_undo_skips_a_track_that_left_the_collection(s):
    s.lib.add_track("1", "Removed")
    s.lib.add_track("2", "Still here")
    s.lib.add_playlist("Need Cues", ["1", "2"])
    s.run("")
    edit(s, "DELETE FROM djmdContent WHERE ID='1'")
    s.undo()
    assert s.lib.cues("2") == []


@pytest.mark.parametrize("when", ["cues", "grid"])
def test_stops_when_a_track_changes_after_the_table_was_shown(s, when):
    s.lib.add_track("1", "Busy")
    s.lib.add_playlist("Need Cues", ["1"])

    def use_rekordbox():
        if when == "cues":
            edit(s, "INSERT INTO djmdCue (ID, ContentID, Kind, InMsec, Comment, rb_local_deleted) "
                    "VALUES ('77', '1', 1, 5, 'mine', 0)")
        else:
            path = s.lib.root / "share/PIONEER/USBANLZ/1/ANLZ0000.DAT"
            path.write_bytes(path.read_bytes()[:-4] + (999999).to_bytes(4, "big"))
        return ""

    with pytest.raises(LibraryError, match="changed while"):
        s.run(use_rekordbox)
    assert [c["Comment"] for c in s.lib.cues("1")] == (["mine"] if when == "cues" else [])


def test_undo_stops_when_a_track_changes_at_the_prompt(s):
    s.lib.add_track("1", "Busy")
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")

    def use_rekordbox():
        edit(s, "UPDATE djmdCue SET Comment='mine' WHERE Kind=1")
        return ""

    with pytest.raises(LibraryError, match="changed while"):
        s.app("", use_rekordbox).undo()
    assert "mine" in {c["Comment"] for c in s.lib.cues("1")}


def test_a_grid_flagged_in_one_library_is_not_approved_in_another(s, tmp_path):
    s.lib.add_track("1", "Off Grid", shift=1)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    s.lib = FakeLibrary(tmp_path / "other")
    s.lib.add_track("1", "Off Grid", shift=1)
    s.lib.add_playlist("Need Cues", ["1"])
    s.lib.add_playlist("Check Grid", [], id="501")
    assert "CHECK GRID" in s.run("")
    assert s.lib.cues("1") == []


def test_grid_is_checked_again_when_the_check_grid_playlist_is_gone(s):
    s.lib.add_track("1", "Off Grid", shift=1)
    s.lib.add_playlist("Need Cues", ["1"])
    s.run("")
    edit(s, "DELETE FROM djmdSongPlaylist WHERE PlaylistID != '500'")
    edit(s, "DELETE FROM djmdPlaylist WHERE Name = 'Check Grid'")
    assert "CHECK GRID" in s.run("")


def test_ctrl_c_while_saving_waits_until_everything_is_saved(s, monkeypatch):
    import os
    import signal

    s.lib.add_track("1", "One")
    s.lib.add_playlist("Need Cues", ["1"])
    real = Library.commit

    def press_ctrl_c(self):
        os.kill(os.getpid(), signal.SIGINT)
        real(self)
        os.kill(os.getpid(), signal.SIGINT)

    monkeypatch.setattr(Library, "commit", press_ctrl_c)
    assert "Processed 1 track" in s.run("")
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
