"""Read from and write to the rekordbox library (master.db).

rekordbox has no official way to add cues from outside, so the values here follow what other projects
measured in real rekordbox 7 libraries. docs/rekordbox-format.md lists them, and what still has to be checked.
"""

from __future__ import annotations

import json
import plistlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pyrekordbox.masterdb import MasterDatabase
from pyrekordbox.masterdb.models import ContentCue, DjmdContent, DjmdCue, DjmdPlaylist, DjmdSongPlaylist
from pyrekordbox.utils import get_rekordbox_pid

from . import analysis
from .model import Cue, Plan, Track
from .placement import MAX_MEMORY_CUES

# Pad D is 5, not 4: rekordbox uses 4 for the active memory loop.
PAD_KIND = {"A": 1, "B": 2, "C": 3, "D": 5, "E": 6, "F": 7, "G": 8, "H": 9}
# Numbers in rekordbox's hot cue colour palette, one colour for each kind of cue.
PURPLE, YELLOW, LIGHT_BLUE, RED, GREEN, ORANGE = 56, 32, 5, 42, 22, 38
PAD_COLOR = {
    "A": PURPLE, "B": YELLOW, "C": LIGHT_BLUE, "D": RED, "E": PURPLE, "F": GREEN, "G": GREEN, "H": ORANGE,
}  # fmt: skip
MP3 = 1


class LibraryError(Exception):
    """Something about the library stops us. The message is for the person running the program."""


@dataclass(frozen=True)
class Entry:
    """One track in a playlist, or the reason it can't be used."""

    id: str
    title: str
    track: Track | None = None
    problem: str | None = None
    cues: tuple = ()  # the cues on it now, to notice later edits


@dataclass
class TrackUndo:
    content_id: str
    title: str
    old_rows: list[dict]
    old_mirror: str | None  # the contentCue JSON as it was
    new_cues: list[list]  # what the run wrote, to notice later edits


@dataclass
class Changes:
    """Everything one run changed, which is all that undo needs."""

    tracks: list[TrackUndo] = field(default_factory=list)
    playlist_rows: dict[str, str] = field(default_factory=dict)  # row id: track id
    flagged: list[str] = field(default_factory=list)  # tracks this run sent to Check Grid


def is_running() -> bool:
    return bool(get_rekordbox_pid())


def app_version(applications: Path = Path("/Applications")) -> str | None:
    """The newest installed rekordbox 6 or 7, or None when there isn't one here."""
    versions = []
    for plist in applications.glob("rekordbox [67]/rekordbox.app/Contents/Info.plist"):
        try:
            versions.append(str(plistlib.loads(plist.read_bytes())["CFBundleShortVersionString"]))
        except (OSError, KeyError, plistlib.InvalidFileException):
            continue
    return max(versions, key=lambda v: [int(n) if n.isdigit() else 0 for n in v.split(".")], default=None)


class Library:
    def __init__(self, folder: Path | None = None, *, encrypted: bool = True):
        path = folder / "master.db" if folder else None
        try:
            self._db = MasterDatabase(path=path, unlock=encrypted)
            self._db.get_content().first()
        except FileNotFoundError as err:
            raise LibraryError(f"Can't find a rekordbox 6 or 7 library. {err}") from err
        except Exception as err:
            raise LibraryError(f"Can't open the rekordbox library: {err}") from err

    @property
    def folder(self) -> Path:
        return self._db.db_directory

    def close(self) -> None:
        self._db.close()

    # Reading

    def _playlist(self, name: str) -> DjmdPlaylist | None:
        found = [
            p for p in self._db.query(DjmdPlaylist).filter_by(Name=name, rb_local_deleted=0) if not p.is_folder
        ]
        if len(found) > 1:
            raise LibraryError(f'There are {len(found)} playlists called "{name}". Rename all but one.')
        return found[0] if found else None

    def playlist_ids(self, name: str) -> list[str] | None:
        """Track ids in playlist order, each once. None when there is no such playlist."""
        playlist = self._playlist(name)
        if playlist is None:
            return None
        if playlist.is_smart_playlist:
            return [str(c.ID) for c in self._db.get_playlist_contents(playlist)]
        songs = (
            self._db.query(DjmdSongPlaylist)
            .filter_by(PlaylistID=playlist.ID, rb_local_deleted=0)
            .order_by(DjmdSongPlaylist.TrackNo)
        )
        return list(dict.fromkeys(str(s.ContentID) for s in songs))

    def _content(self, content_id: str) -> DjmdContent | None:
        return self._db.query(DjmdContent).filter_by(ID=content_id, rb_local_deleted=0).one_or_none()

    def _cues(self, content_id: str) -> list[DjmdCue]:
        return list(self._db.query(DjmdCue).filter_by(ContentID=content_id, rb_local_deleted=0))

    def read(self, content_id: str) -> Entry:
        content = self._content(content_id)
        if content is None:
            return Entry(content_id, f"track {content_id}", problem="it is no longer in the collection")
        title = printable(content.Title or content.FileNameL or f"track {content_id}")

        def problem(text: str) -> Entry:
            return Entry(content_id, title, problem=text)

        if not content.AnalysisDataPath:
            return problem("rekordbox hasn't analyzed it")
        share = self._db.share_directory.resolve()
        folder = self._db.get_anlz_dir(content).resolve()
        if not folder.is_relative_to(share) or not folder.is_dir():
            return problem("its analysis files are missing")
        try:
            files = analysis.read_files(folder)
            beats = analysis.read_beats(files)
            phrases, end_beat = analysis.read_phrases(files)
            energy = analysis.read_bar_energy(files, beats)
            vocals = analysis.read_vocals(files)
        except Exception as err:  # a damaged file must not stop the rest of the batch
            return problem(f"its analysis files can't be read ({type(err).__name__})")
        if not phrases:
            return problem("it has no phrase analysis")
        if content.FileType == MP3:
            try:
                if analysis.is_variable_bitrate_mp3(Path(content.FolderPath or "")):
                    return problem("it is a variable bitrate MP3, which isn't supported yet")
            except OSError:
                return problem("its audio file can't be opened, so its MP3 type can't be checked")
        cues = self._cues(content_id)
        return Entry(
            content_id,
            title,
            Track(
                id=content_id,
                title=title,
                beats=beats,
                phrases=phrases,
                end_beat=end_beat,
                bar_energy=energy,
                vocals=vocals,
                hot_cues=sum(1 for c in cues if c.is_hot_cue and c.Kind != 4),
                memory_cues=sum(1 for c in cues if c.Kind in (0, 4)),
            ),
            cues=tuple(map(tuple, _fingerprint(cues))),
        )

    # Writing. Nothing below is saved until commit().

    def replace_cues(self, content_id: str, plan: Plan) -> TrackUndo:
        """Remove every cue on a track and add the planned ones."""
        if len(plan.memory) > MAX_MEMORY_CUES:
            raise LibraryError(f"rekordbox allows {MAX_MEMORY_CUES} memory cues on a track.")
        content = self._require(content_id)
        mirror = self._mirror(content_id)
        undo = TrackUndo(
            content_id,
            printable(content.Title or ""),
            [_row_to_json(c) for c in self._cues(content_id)],
            mirror.Cues if mirror else None,
            [],
        )
        for cue in self._cues(content_id):
            self._db.delete(cue)
        rows = [self._new_row(content, cue) for cue in plan.cues]
        for row in rows:
            self._db.add(row)
            self._db.flush()  # so that the next unused id is really unused
        undo.new_cues = _fingerprint(rows)
        self._save_mirror(content, _mirror_json(rows) if rows else None, len(rows))
        _count_updates(content, len(undo.old_rows) + len(rows))
        return undo

    def add_to_playlist(self, name: str, content_ids: Iterable[str]) -> dict[str, str]:
        """Add tracks that aren't there yet, creating the playlist if needed. Returns {row id: track id}."""
        present = self.playlist_ids(name)
        missing = [i for i in dict.fromkeys(content_ids) if i not in set(present or ())]
        if not missing:
            return {}
        playlist = self._playlist(name)
        if playlist is None:
            playlist = self._db.create_playlist(name)
            self._db.flush()
        elif not playlist.is_playlist:
            raise LibraryError(f'"{name}" is a smart playlist. Rename it, because Set Cues adds tracks to it.')
        rows = {}
        for content_id in missing:
            rows[str(self._db.add_to_playlist(playlist, self._require(content_id)).ID)] = content_id
            self._db.flush()
        return rows

    def changed_since(self, undo: TrackUndo) -> bool:
        """True when a track is gone, or its cues are no longer exactly the ones that run wrote."""
        return self._content(undo.content_id) is None or _fingerprint(self._cues(undo.content_id)) != undo.new_cues

    def restore_cues(self, undo: TrackUndo) -> None:
        content = self._require(undo.content_id)
        for cue in self._cues(undo.content_id):
            self._db.delete(cue)
        self._db.flush()
        for values in undo.old_rows:
            self._db.add(_row_from_json(values))
        self._db.flush()
        self._save_mirror(content, undo.old_mirror, len(undo.old_rows))
        _count_updates(content, len(undo.old_rows) + len(undo.new_cues))

    def remove_playlist_rows(self, row_ids: Sequence[str]) -> None:
        rows = [s for s in self._db.query(DjmdSongPlaylist).filter(DjmdSongPlaylist.ID.in_(row_ids))]
        playlists = {r.PlaylistID for r in rows}
        for row in rows:
            self._db.delete(row)
        self._db.flush()
        for playlist_id in playlists:
            songs = self._db.query(DjmdSongPlaylist).filter_by(PlaylistID=playlist_id, rb_local_deleted=0)
            for number, song in enumerate(songs.order_by(DjmdSongPlaylist.TrackNo).all(), start=1):
                if song.TrackNo != number:
                    song.TrackNo = number

    def commit(self) -> None:
        """Save everything. A LibraryError means nothing was saved; after any other error, some may have been."""
        try:
            if is_running():
                raise RuntimeError
            self._db.commit()
        except RuntimeError as err:  # pyrekordbox makes the same check and raises this
            raise LibraryError("rekordbox was opened again. Nothing was changed. Quit it and start over.") from err

    def rollback(self) -> None:
        """Drop unsaved changes, and read everything afresh from now on."""
        self._db.rollback()

    def _require(self, content_id: str) -> DjmdContent:
        content = self._content(content_id)
        if content is None:
            raise LibraryError(f"Track {content_id} is no longer in the collection.")
        return content

    def _new_row(self, content: DjmdContent, cue: Cue) -> DjmdCue:
        start = round(cue.ms)
        loop = {"OutMsec": -1, "OutFrame": 0}
        if cue.loop_end_ms is not None:
            end = round(cue.loop_end_ms)
            loop = {"OutMsec": end, "OutFrame": _frame(end), "BeatLoopSize": cue.loop_beats << 16 | 1}
        return DjmdCue.create(
            ID=str(self._db.generate_unused_id(DjmdCue, is_28_bit=False)),
            ContentID=str(content.ID),
            ContentUUID=content.UUID,
            UUID=str(uuid4()),
            InMsec=start,
            InFrame=_frame(start),
            InMpegFrame=0,
            InMpegAbs=0,
            OutMpegFrame=0,
            OutMpegAbs=0,
            Kind=PAD_KIND[cue.pad] if cue.pad else 0,
            Color=-1 if cue.pad else 255,
            ColorTableIndex=PAD_COLOR[cue.pad] if cue.pad else 0,
            ActiveLoop=int(cue.active),
            Comment=cue.label,
            **loop,
        )

    # rekordbox keeps a second copy of each track's cues, as JSON, in contentCue.

    def _mirror(self, content_id: str) -> ContentCue | None:
        return self._db.query(ContentCue).filter_by(ContentID=content_id, rb_local_deleted=0).first()

    def _save_mirror(self, content: DjmdContent, text: str | None, count: int) -> None:
        mirror = self._mirror(str(content.ID))
        if text is None:
            if mirror:
                self._db.delete(mirror)
        elif mirror:
            mirror.Cues = text
            mirror.rb_cue_count = count
        else:
            uuid = str(uuid4())
            self._db.add(
                ContentCue.create(ID=uuid, UUID=uuid, ContentID=str(content.ID), Cues=text, rb_cue_count=count)
            )
        self._db.flush()


def printable(text: str) -> str:
    """Track titles come from files off the internet, so drop anything that could steer the terminal."""
    return "".join(c for c in text if c.isprintable()).strip()


# ActiveLoop is left out on purpose. We don't know yet whether rekordbox rewrites it, and if it does, undo would refuse
# every track. All it could miss is someone switching off a loop that undo is about to remove anyway.
def _fingerprint(cues: Iterable[DjmdCue]) -> list[list]:
    return sorted([str(c.ID), c.Kind, c.InMsec, c.OutMsec, c.Color, c.ColorTableIndex, c.Comment or ""] for c in cues)


def _frame(ms: int) -> int:
    return ms * 150 // 1000


def _count_updates(content: DjmdContent, changes: int) -> None:
    try:
        before = int(content.CueUpdated or 0)
    except ValueError:
        before = 0
    content.CueUpdated = str(before + changes)


_MIRRORED = [
    "ID", "ContentID", "InMsec", "InFrame", "InMpegFrame", "InMpegAbs", "OutMsec", "OutFrame", "OutMpegFrame",
    "OutMpegAbs", "Kind", "Color", "ColorTableIndex", "ActiveLoop", "Comment", "BeatLoopSize", "CueMicrosec",
    "InPointSeekInfo", "OutPointSeekInfo", "ContentUUID", "UUID", "created_at", "updated_at",
]  # fmt: skip


def _mirror_json(rows: Sequence[DjmdCue]) -> str:
    cues = []
    for row in rows:
        values = {name: getattr(row, name) for name in _MIRRORED}
        for name in ("created_at", "updated_at"):
            moment = values[name].astimezone(timezone.utc)
            values[name] = moment.isoformat(timespec="milliseconds")
        cues.append({k: v for k, v in values.items() if v is not None})
    return json.dumps(cues, separators=(",", ":"), ensure_ascii=False)


def _row_to_json(row: DjmdCue) -> dict:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.to_dict().items()}


def _row_from_json(values: dict) -> DjmdCue:
    values = dict(values)
    for name in ("created_at", "updated_at"):
        if values.get(name):
            moment = datetime.fromisoformat(values[name])
            # pyrekordbox 0.5 writes a broken timestamp when there is no fraction of a second.
            values[name] = moment if moment.microsecond else moment.replace(microsecond=1000)
    return DjmdCue.create(**values)
