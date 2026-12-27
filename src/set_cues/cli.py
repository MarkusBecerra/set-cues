"""The program you run: ask, preview, back up, write, report."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import rekordbox
from .config import Settings, SettingsError, load_settings
from .grid import grid_problem
from .model import Plan
from .placement import plan_cues
from .rekordbox import Changes, Entry, Library, LibraryError, TrackUndo
from .state import State, default_folder

TITLE_WIDTH = 34


class Cancelled(Exception):
    pass


@contextmanager
def uninterrupted() -> Iterator[None]:
    """Hold off Ctrl+C, so that a save and its undo record are always both there or both missing."""
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


@dataclass
class Batch:
    """What a run is going to do."""

    ready: list[tuple[Entry, Plan]] = field(default_factory=list)
    suspect: list[tuple[Entry, str]] = field(default_factory=list)  # goes to Check Grid
    waiting: list[Entry] = field(default_factory=list)  # already in Check Grid
    problems: list[Entry] = field(default_factory=list)
    done_before: int = 0


@dataclass
class App:
    settings: Settings
    state: State
    open_library: Callable[[], Library]
    ask: Callable[[str], str] = input
    say: Callable[[str], None] = print

    def question(self, prompt: str) -> str:
        try:
            return self.ask(prompt).strip().lower()
        except (EOFError, KeyboardInterrupt) as err:
            raise Cancelled from err

    # Before anything is written

    def wait_for_rekordbox_to_quit(self) -> None:
        self.say("rekordbox must be fully quit (Cmd+Q) before this starts.")
        self.question("Press Return once rekordbox is closed (or Ctrl+C to cancel)...")
        while rekordbox.is_running():
            self.question("rekordbox is still open. Quit it with Cmd+Q, then press Return...")

    def check_version(self) -> None:
        version = rekordbox.app_version() or "unknown version"
        if version in self.state.accepted_versions:
            return
        self.say(f"\nSet Cues hasn't been tried with this rekordbox yet ({version}).")
        self.say("Your library is backed up before every change. Start with one or two tracks.")
        if self.question("Type y to go ahead, or press Return to stop: ") not in ("y", "yes"):
            raise Cancelled
        self.state.accepted_versions.add(version)
        self.state.save()

    def prepare(self, library: Library, playlist: str, redo: bool) -> Batch:
        names = self.settings.playlists
        ids = library.playlist_ids(playlist)
        if ids is None:
            raise LibraryError(f'There is no playlist called "{playlist}". Create it in rekordbox and add tracks.')
        done = set() if redo else set(library.playlist_ids(names.done) or ())
        in_check = library.playlist_ids(names.check_grid)
        # Without the playlist there is nothing to show that anyone looked at the grids.
        approved = self.state.flagged(library.folder) - set(in_check) if in_check is not None else set()
        batch = Batch()
        for content_id in ids:
            if content_id in done:
                batch.done_before += 1
                continue
            entry = library.read(content_id)
            if entry.track is None:
                batch.problems.append(entry)
            elif content_id in (in_check or ()):
                batch.waiting.append(entry)
            elif content_id not in approved and (problem := grid_problem(entry.track)):
                batch.suspect.append((entry, problem))
            else:
                plan = plan_cues(entry.track, self.settings.layout)
                if plan.cues:
                    batch.ready.append((entry, plan))
                else:
                    batch.problems.append(Entry(entry.id, entry.title, problem=plan.notes[0]))
        return batch

    def preview(self, batch: Batch, playlist: str) -> None:
        names = self.settings.playlists
        total = len(batch.ready) + len(batch.suspect) + len(batch.waiting) + len(batch.problems)
        self.say(f'\n=== {_count(total, "track")} to look at in "{playlist}" ===')
        if batch.done_before:
            self.say(f'{_count(batch.done_before, "track")} already in "{names.done}" left alone (--redo includes them).')
        if batch.ready:
            pads = "".join(f"{pad:<7}" for pad in "ABCDEFGH")
            self.say(f"\n  {'Track':<{TITLE_WIDTH}} {pads}{'Memory':<8}Has now")
        for entry, plan in batch.ready:
            times = "".join(f"{_clock(plan.pad(p).ms) if plan.pad(p) else '-':<7}" for p in "ABCDEFGH")
            self.say(f"  {_fit(entry.title)} {times}{len(plan.memory):<8}{_has_now(entry)}")
            if plan.notes:
                self.say(f"      note: {'; '.join(plan.notes)}")
        for entry, problem in batch.suspect:
            self.say(f'  {_fit(entry.title)} CHECK GRID: {problem}')
        for entry in batch.waiting:
            self.say(f'  {_fit(entry.title)} WAITING: still in "{names.check_grid}"')
        for entry in batch.problems:
            self.say(f"  {_fit(entry.title)} SKIPPED: {entry.problem}")

    def choose(self, batch: Batch) -> list[tuple[Entry, Plan]]:
        """Which tracks to write. Tracks that already have cues are only included on an explicit yes."""
        fresh = [item for item in batch.ready if not item[0].track.has_cues]
        cued = [item for item in batch.ready if item[0].track.has_cues]
        if not cued:
            if fresh or batch.suspect:
                self.question(f"\nPress Return to {self._intent(fresh, batch)}, or Ctrl+C to cancel...")
            return fresh
        self.say(f"\n{_count(len(cued), 'track')} already {'has' if len(cued) == 1 else 'have'} cues. Replace them?")
        self.say("  [s] skip (default)   [r] replace all   [t] ask me track by track")
        while (answer := self.question("Your choice: ")) not in ("", "s", "r", "t"):
            self.say("Please type s, r or t.")
        replace = []
        if answer == "r":
            replace = cued
        elif answer == "t":
            for item in cued:
                if self.question(f"  Replace {_has_now(item[0])} on {item[0].title}? [y/N] ") in ("y", "yes"):
                    replace.append(item)
        keep = {entry.id for entry, _ in fresh + replace}
        chosen = [item for item in batch.ready if item[0].id in keep]
        if chosen or batch.suspect:
            self.question(f"Press Return to {self._intent(chosen, batch)}, or Ctrl+C to cancel...")
        return chosen

    def _intent(self, chosen: list, batch: Batch) -> str:
        if chosen:
            return f"write cues to {_count(len(chosen), 'track')}"
        return f'add {_count(len(batch.suspect), "track")} to "{self.settings.playlists.check_grid}"'

    # The run itself

    def run(self, playlist: str, *, redo: bool = False, preview_only: bool = False) -> int:
        self.say("Set Cues\n--------")
        if not preview_only:
            self.wait_for_rekordbox_to_quit()
            self.check_version()
        library = self.open_library()
        try:
            batch = self.prepare(library, playlist, redo)
            self.preview(batch, playlist)
            if preview_only:
                self.say("\nThis was a preview. Nothing was changed.")
                return 0
            chosen = self.choose(batch)
            if not chosen and not batch.suspect:
                self.say("\nNothing to write. Your library was not changed.")
                return 0
            self.check_unchanged(library, batch, chosen)
            with uninterrupted():
                self.write(library, batch, chosen)
            return 0
        finally:
            library.close()

    def check_unchanged(self, library: Library, batch: Batch, chosen: list[tuple[Entry, Plan]]) -> None:
        library.rollback()
        for entry in [e for e, _ in chosen] + [e for e, _ in batch.suspect]:
            if library.read(entry.id) != entry:
                raise LibraryError(
                    f"{entry.title} changed while the question was open. Nothing was changed. Run Set Cues again."
                )

    def write(self, library: Library, batch: Batch, chosen: list[tuple[Entry, Plan]]) -> None:
        names = self.settings.playlists
        backup = self.state.back_up(library.folder)
        self.say(f"\nLibrary backed up to {backup}")
        changes = Changes(flagged=[entry.id for entry, _ in batch.suspect])
        record = None
        try:
            if chosen:
                self.say("\n=== applying cues ===")
            for number, (entry, plan) in enumerate(chosen, start=1):
                self.say(
                    f"[{number}/{len(chosen)}] {entry.title}: writing {_count(len(plan.hot), 'hot cue')}, "
                    f"{_count(len(plan.memory), 'memory cue')}"
                )
                changes.tracks.append(library.replace_cues(entry.id, plan))
            changes.playlist_rows |= library.add_to_playlist(names.done, [e.id for e, _ in chosen])
            changes.playlist_rows |= library.add_to_playlist(names.check_grid, [e.id for e, _ in batch.suspect])
            record = self.state.save_undo(library.folder, changes)
        except Exception as err:
            library.rollback()
            raise LibraryError(f"Something went wrong, so nothing was changed: {err}") from err
        self._commit(library, backup, record)
        self.state.set_flagged(library.folder, self.state.flagged(library.folder) | set(changes.flagged))

        self.say("\n=== Summary ===")
        self.say(f"Processed {_count(len(chosen), 'track')} this run.")
        if chosen:
            self.say(f'Added to playlist: "{names.done}"')
        kept = len(batch.ready) - len(chosen)
        if kept:
            self.say(f"Kept the existing cues on {_count(kept, 'track')}.")
        checking = len(batch.suspect) + len(batch.waiting)
        if checking:
            self.say(
                f'{_count(checking, "track")} in "{names.check_grid}". Check their beat grids in rekordbox, remove '
                "the ones that are fine (or fix them first), then run again."
            )
        if batch.problems:
            self.say(f"Skipped {_count(len(batch.problems), 'track')}. The reasons are in the list above.")
        self.say('Open rekordbox and check a few tracks. To go back, quit rekordbox and double-click "Undo Last Run".')

    def _commit(self, library: Library, backup: Path, record: Path | None = None) -> None:
        try:
            library.commit()
        except LibraryError:
            library.rollback()
            if record:
                record.unlink(missing_ok=True)
            raise
        except Exception as err:
            library.rollback()
            raise LibraryError(
                f"Saving failed partway: {err}\nCheck the tracks in rekordbox. Your library from before this run is "
                f"in {backup}"
            ) from err

    def undo(self) -> int:
        self.say("Set Cues: undo the last run\n---------------------------")
        self.wait_for_rekordbox_to_quit()
        library = self.open_library()
        try:
            found = self.state.last_undo(library.folder)
            if found is None:
                self.say("\nThere is no run to undo.")
                return 0
            record, changes = found
            edited = [t for t in changes.tracks if library.changed_since(t)]
            restore = [t for t in changes.tracks if t not in edited]
            self.say(f"\nThe last run was on {record.stem[:10]} and changed {_count(len(changes.tracks), 'track')}.")
            for track in edited:
                self.say(f"  {_fit(track.title)} LEFT ALONE: it was changed or removed since")
            self.question(f"Press Return to put back {_count(len(restore), 'track')}, or Ctrl+C to cancel...")
            library.rollback()
            for track in restore:
                if library.changed_since(track):
                    raise LibraryError(f"{track.title} changed while the question was open. Nothing was changed.")
            with uninterrupted():
                self._undo(library, record, changes, restore, {t.content_id for t in edited})
            return 0
        finally:
            library.close()

    def _undo(
        self, library: Library, record: Path, changes: Changes, restore: list[TrackUndo], left_alone: set[str]
    ) -> None:
        backup = self.state.back_up(library.folder)
        self.say(f"\nLibrary backed up to {backup}")
        try:
            for track in restore:
                library.restore_cues(track)
            library.remove_playlist_rows([row for row, track in changes.playlist_rows.items() if track not in left_alone])
        except Exception as err:
            library.rollback()
            raise LibraryError(f"Something went wrong, so nothing was changed: {err}") from err
        self._commit(library, backup)
        self.state.undone(record)
        self.state.set_flagged(library.folder, self.state.flagged(library.folder) - set(changes.flagged))
        self.say(f"Put back the old cues on {_count(len(restore), 'track')}.")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _clock(ms: float) -> str:
    seconds = int(ms // 1000)
    return f"{seconds // 60}:{seconds % 60:02}"


def _fit(title: str) -> str:
    return (title if len(title) <= TITLE_WIDTH else title[: TITLE_WIDTH - 3] + "...").ljust(TITLE_WIDTH)


def _has_now(entry: Entry) -> str:
    track = entry.track
    return f"{track.hot_cues} hot, {track.memory_cues} memory" if track.has_cues else "no cues"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="set-cues", description="Set hot cues and memory cues on every track in a rekordbox playlist."
    )
    parser.add_argument("command", nargs="?", choices=["run", "undo"], default="run", help="run (default) or undo the last run")
    parser.add_argument("--playlist", help='use this playlist instead of "Need Cues"')
    parser.add_argument("--preview", action="store_true", help="show what would happen and stop; changes nothing")
    parser.add_argument("--redo", action="store_true", help='include tracks that are already in "Cues Done"')
    parser.add_argument("--settings", type=Path, help="settings file to use")
    parser.add_argument("--library", type=Path, help="folder that holds master.db, to work on a copy of a library")
    return parser


def main(argv: list[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    logging.disable(logging.WARNING)  # pyrekordbox's own warnings; ours are printed
    try:
        settings = load_settings(options.settings)
        app = App(settings, State(default_folder()), lambda: Library(options.library))
        if options.command == "undo":
            return app.undo()
        playlist = options.playlist or settings.playlists.todo
        return app.run(playlist, redo=options.redo, preview_only=options.preview)
    except (Cancelled, KeyboardInterrupt):
        print("\nStopped. Nothing was changed.")
        return 1
    except (LibraryError, SettingsError) as err:
        print(f"\nStopped: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
