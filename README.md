# Set Cues

Sets hot cues and memory cues on a whole rekordbox playlist at once, on a Mac.

> **First version.** It passes its tests on a made-up library but has never touched a real one. Start with one or two
> tracks ([first test](#first-test)). Every run makes a backup first.

## What you get

| Pad | Color | Where | Label |
| --- | --- | --- | --- |
| A | purple | first beat | `auto: first beat` |
| B | yellow | 16 bars in | `auto: 16 bars` |
| C | light blue | first breakdown | `auto: breakdown` |
| D | red | first drop | `auto: drop` |
| E | purple | emergency exit: the last drop, or 16 bars before the outro | `auto: exit` |
| F, G | green | up to two 4-bar vocal loops | `auto: vocal loop` |
| H | orange | outro loop that **starts looping by itself** | `auto: outro loop (4 bars)` |

Memory cues count you down to the next big moment: first beat, every breakdown, every drop, verses, the beat coming in after
a quiet intro, and `auto: ending soon` about a minute before the end. They are never closer than 8 bars. Verses are only
found where rekordbox labels them, which it doesn't do in energetic tracks.

If a track has no clear breakdown or drop, C and D are guesses and their labels say `(check)`. The full rules are in
[docs/cue-system.md](docs/cue-system.md).

## Set up once

1. Install Python 3.11 to 3.14 from [python.org](https://www.python.org/downloads/).
2. Get this folder: `git clone https://github.com/MarkusBecerra/set-cues.git`. If macOS blocks a downloaded ZIP
   instead, allow it in System Settings > Privacy & Security > Open Anyway.
3. In rekordbox, open Preferences > Analysis and turn on **Phrase** analysis, and **Vocal** if your version has it.
4. Turn off cue export in Mixed In Key, or it will put its cues back.
5. To see the countdown, open Preferences > View > Beat Count Display and pick **Count to the next MEMORY CUE (Beats)**.

## Use it

1. In rekordbox, make a playlist called **Need Cues** and drag tracks in. They must be analyzed, with phrases.
2. Quit rekordbox with **Cmd+Q**.
3. Double-click **Run Set Cues.command** and press Return. The first time also sets it up.
4. Read the table. Nothing has changed yet.

   ```
   === 2 tracks to look at in "Need Cues" ===

     Track                              A      B      C      D      E      F      G      H      Memory  Has now
     Club Track                         0:00   0:32   1:36   2:08   3:12   0:48   2:10   4:00   4       no cues
     Older Track                        0:00   0:32   1:36   2:08   3:12   -      -      4:00   4       8 hot, 8 memory
   ```

5. If some tracks already have cues, choose:
   - `s` or Return: leave them alone
   - `r`: replace all of them, including hot cues and memory cues you set yourself
   - `t`: ask about each track
6. Press Return to write, or Ctrl+C to stop.
7. Open rekordbox and check a few tracks. Finished tracks are in **Cues Done** and are skipped next time.

**Undo:** quit rekordbox and double-click **Undo Last Run.command**. It puts back the cues from before the last run. Run it
again to go back one more. Tracks whose cues you changed since then are left alone.

**Check Grid:** a track lands in this playlist when its beat grid looks wrong, and gets no cues. Fix the grid in rekordbox,
or decide that it's fine, then remove the track from Check Grid and run again.

## First test

1. In rekordbox, use File > Library > Backup Library. This is your own backup, separate from ours.
2. If Cloud Library Sync is on, pause it.
3. Put one track without cues in **Need Cues**, one you know well. MP3s are fine, except the
   variable bitrate kind (see [MP3s](#mp3s)).
4. Run it and compare the table with where you would put the cues.
5. In rekordbox, check that:
   - [ ] all pads show up, on the beat, with their labels
   - [ ] pads have the colors from the table above
   - [ ] vocal loops loop for 4 bars
   - [ ] pad H shows as an active loop, and the track starts looping there by itself
   - [ ] memory cues show up with labels
   - [ ] moving and deleting one of the cues works
   - [ ] the cues are still there after you restart rekordbox
   - [ ] a USB export shows them on a player
6. Run **Undo Last Run** and check that the cues are gone.
7. Repeat with a track that has Mixed In Key cues, and choose `r`.

## Skipped tracks

| Message | What to do |
| --- | --- |
| it has no phrase analysis | Analyze it again with Phrase turned on |
| rekordbox hasn't analyzed it | Analyze it |
| it is a variable bitrate MP3 | Not supported yet; cues could land in the wrong place |
| its audio file can't be opened | Plug in the drive it is on, or relocate it |

## MP3s

Constant bitrate MP3s, such as normal 320 kbps files, work like any other format. For variable bitrate MP3s rekordbox also
stores where in the file each cue sits. Set Cues can't work that out yet, so it skips them. To see which of your tracks that
affects, put them in **Need Cues** and run the preview below. It changes nothing.

## More options

Change labels, playlist names and distances in `settings.toml`. For example, `outro_loop_active = false` stops pad H from
looping by itself, and `second_cue_bars = 0` leaves pad B empty. From a terminal:

```
"./Run Set Cues.command" --preview              # show the table and stop
"./Run Set Cues.command" --playlist "Friday"    # use another playlist
"./Run Set Cues.command" --redo                 # include tracks in Cues Done
```

Backups and undo records are in `~/Library/Application Support/set-cues`. Backups are never deleted, so clear out old ones
now and then. To restore one by hand, quit rekordbox and copy its files over the ones in `~/Library/Pioneer/rekordbox`,
after deleting `master.db-wal` and `master.db-shm` there.

## Not in this version

- Labels with the sung words, as in the video. Vocal loops are all called `auto: vocal loop`.
- Variable bitrate MP3s.

## Working on the code

`pip install -e '.[dev]'`, then `pytest`. [docs/rekordbox-format.md](docs/rekordbox-format.md) explains what is written to
the library.
