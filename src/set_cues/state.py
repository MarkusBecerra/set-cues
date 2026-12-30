"""What Set Cues remembers between runs: backups, undo records and a few answers."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .rekordbox import Changes, LibraryError, TrackUndo

LIBRARY_FILES = ("master.db", "master.db-wal", "master.db-shm", "masterPlaylists6.xml")


def default_folder() -> Path:
    return Path.home() / "Library" / "Application Support" / "set-cues"


class State:
    def __init__(self, folder: Path):
        self.folder = folder
        self._file = folder / "state.json"
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as err:
            raise LibraryError(f"Can't read {self._file}: {err}. Move it away to start fresh.") from err
        # Tracks sent to Check Grid, for each library. One that has since left that playlist was approved by hand.
        self._flagged: dict[str, list[str]] = data.get("flagged", {})
        self.accepted_versions: set[str] = set(data.get("accepted_versions", []))

    def save(self) -> None:
        self._write(
            self._file,
            {"flagged": self._flagged, "accepted_versions": sorted(self.accepted_versions)},
        )

    def flagged(self, library: Path) -> set[str]:
        return set(self._flagged.get(str(library.resolve()), []))

    def set_flagged(self, library: Path, ids: set[str]) -> None:
        self._flagged[str(library.resolve())] = sorted(ids)
        self.save()

    def _write(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(partial, path)

    def back_up(self, library: Path) -> Path:
        """Copy the library's database files. Raises when anything can't be copied in full."""
        target = self.folder / "backups" / datetime.now().strftime("%Y-%m-%d %H.%M.%S.%f")
        try:
            target.mkdir(parents=True)
            for name in LIBRARY_FILES:
                source = library / name
                if source.exists():
                    shutil.copy2(source, target / name)
                    if (target / name).stat().st_size != source.stat().st_size:
                        raise OSError(f"{name} was not copied in full")
            if not (target / "master.db").exists():
                raise OSError("master.db was not found")
        except OSError as err:
            raise LibraryError(f"The backup failed, so nothing was changed: {err}") from err
        return target

    # Undo records, newest last. Each belongs to one library.

    def _records(self) -> list[Path]:
        return sorted((self.folder / "undo").glob("*.json"))

    def save_undo(self, library: Path, changes: Changes) -> Path:
        path = self.folder / "undo" / f"{datetime.now():%Y-%m-%d %H.%M.%S.%f}.json"
        self._write(path, {"library": str(library.resolve()), **asdict(changes)})
        return path

    def last_undo(self, library: Path) -> tuple[Path, Changes] | None:
        for path in reversed(self._records()):
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["library"] == str(library.resolve()):
                return path, Changes(
                    [TrackUndo(**t) for t in data["tracks"]], data["playlist_rows"], data["flagged"]
                )
        return None

    def undone(self, record: Path) -> None:
        record.rename(record.with_suffix(".undone"))
