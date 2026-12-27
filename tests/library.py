"""Build a small made-up rekordbox library: a real database schema and real binary analysis files."""

import struct
from datetime import datetime
from pathlib import Path

from pyrekordbox.masterdb import models as m
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

NOW = datetime(2026, 1, 2, 3, 4, 5, 678000)
CLUB_HIGH = [(0, 1), (16, 2), (48, 3), (64, 5), (80, 2), (96, 5), (112, 6)]  # (bar, rekordbox phrase number)


def _tag(name, header, body=b""):
    return struct.pack(">4sII", name, 12 + len(header), 12 + len(header) + len(body)) + header + body


def _file(*tags):
    body = b"".join(tags)
    return struct.pack(">4sIIIIII", b"PMAI", 28, 28 + len(body), 1, 0x10000, 0x10000, 0) + body


def write_analysis(folder: Path, *, bars=128, phrases=CLUB_HIGH, mood=1, quiet=((48, 64),), vocals=(), shift=0):
    """120 BPM: a beat is 500 ms and a bar is 2 s. `shift` puts the "1" on the wrong beat."""
    folder.mkdir(parents=True)
    n = bars * 4
    beats = b"".join(struct.pack(">HHI", (i + shift) % 4 + 1, 12000, i * 500) for i in range(n))
    (folder / "ANLZ0000.DAT").write_bytes(_file(_tag(b"PQTZ", struct.pack(">III", 0, 0x80000, n), beats)))

    entries = b"".join(
        struct.pack(">HHH", i + 1, bar * 4 + 1, kind) + bytes(18) for i, (bar, kind) in enumerate(phrases)
    )
    head = struct.pack(">HHHH6sH2sB1s", 0, 24, len(phrases), mood, bytes(6), n + 1, bytes(2), 0, bytes(1))
    wave = bytes(
        (6 if any(a <= i // 300 < z for a, z in quiet) else 26) | 0x40 for i in range(bars * 300)
    )
    waveform = _tag(b"PWV3", struct.pack(">III", 1, len(wave), 0x960000), wave)
    tags = [waveform] + ([_tag(b"PSSI", head, entries)] if phrases else [])
    (folder / "ANLZ0000.EXT").write_bytes(_file(*tags))

    slices = int(bars * 2 * 22050 / 1024)
    voice = bytes(4 if any(a * 2 <= i * 1024 / 22050 < z * 2 for a, z in vocals) else 0 for i in range(slices))
    pvdi = _tag(b"PVDI", struct.pack(">III", 1024, 22050 << 16 | 1, slices), voice)
    (folder / "ANLZ0000.2EX").write_bytes(_file(pvdi))


class FakeLibrary:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True)
        self.engine = create_engine(f"sqlite:///{root / 'master.db'}")
        for table in m.Base.metadata.tables.values():
            for column in table.columns:
                column.nullable = not column.primary_key  # as in real libraries; the models are stricter
        m.Base.metadata.create_all(self.engine)
        (root / "masterPlaylists6.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<MASTER_PLAYLIST Version="3.0.0" AutomaticSync="0">'
            '<PRODUCT Name="rekordbox" Version="7.0.0" Company="AlphaTheta"/><PLAYLISTS/></MASTER_PLAYLIST>'
        )
        with Session(self.engine) as s:
            s.add(m.AgentRegistry(registry_id="localUpdateCount", id_1="", id_2="", int_1=1000, int_2=0, str_1="", str_2="",
                                  text_1="", text_2="", date_1=NOW, date_2=NOW,
                                  created_at=NOW, updated_at=NOW))
            s.commit()

    def add_track(self, id, title, cues=(), file_type=11, path="", **analysis):
        folder = f"/PIONEER/USBANLZ/{id}"
        write_analysis(self.root / "share" / folder.strip("/"), **analysis)
        with Session(self.engine) as s:
            s.add(m.DjmdContent(ID=id, UUID=f"uuid-{id}", Title=title, FileType=file_type, FolderPath=str(path),
                                AnalysisDataPath=f"{folder}/ANLZ0000.DAT", created_at=NOW, updated_at=NOW))
            for number, (kind, ms) in enumerate(cues):
                s.add(m.DjmdCue(ID=f"{id}{number}", UUID=f"cue-{id}-{number}", ContentID=id, ContentUUID=f"uuid-{id}",
                                InMsec=ms, InFrame=ms * 150 // 1000, OutMsec=-1, Kind=kind, Color=-1,
                                Comment="Energy 5", created_at=NOW, updated_at=NOW))
            if cues:
                s.add(m.ContentCue(ID=f"cc-{id}", ContentID=id, Cues='[{"old":true}]', rb_cue_count=len(cues),
                                   created_at=NOW, updated_at=NOW))
            s.commit()

    def add_playlist(self, name, track_ids, id="500"):
        with Session(self.engine) as s:
            s.add(m.DjmdPlaylist(ID=id, Name=name, Attribute=0, ParentID="root", Seq=1, created_at=NOW, updated_at=NOW))
            for number, track in enumerate(track_ids, start=1):
                s.add(m.DjmdSongPlaylist(ID=f"{id}-{track}", PlaylistID=id, ContentID=track, TrackNo=number,
                                         created_at=NOW, updated_at=NOW))
            s.commit()

    def remove_from(self, name, track):
        with Session(self.engine) as s:
            playlist = s.query(m.DjmdPlaylist).filter_by(Name=name).one()
            s.query(m.DjmdSongPlaylist).filter_by(PlaylistID=playlist.ID, ContentID=track).delete()
            s.commit()

    def rows(self, table, **where):
        with Session(self.engine) as s:
            return [r.to_dict() for r in s.query(table).filter_by(**where)]

    def cues(self, track):
        return sorted(self.rows(m.DjmdCue, ContentID=track), key=lambda c: (c["Kind"] == 0, c["Kind"], c["InMsec"]))

    def in_playlist(self, name):
        found = self.rows(m.DjmdPlaylist, Name=name)
        songs = self.rows(m.DjmdSongPlaylist, PlaylistID=found[0]["ID"]) if found else []
        return [s["ContentID"] for s in sorted(songs, key=lambda s: s["TrackNo"])]
