# How Set Cues writes to rekordbox

rekordbox has no official way to add cues from outside. These values come from public reverse engineering
([pyrekordbox](https://pyrekordbox.readthedocs.io/) and the
[Deep Symmetry analysis](https://djl-analysis.deepsymmetry.org/rekordbox-export-analysis/anlz.html)) and from what other
people reported about rekordbox 7. **None of them has been checked against a real library with this program yet.**

## Reading

| What | File and tag | Used for |
| --- | --- | --- |
| Beat grid | `.DAT` `PQTZ` | every cue position |
| Phrases | `.EXT` `PSSI` | intro, chorus and outro; beats count from 1 |
| Detail waveform | `.EXT` `PWV3`, 150 values a second | loudness of each bar, to find breakdowns |
| Vocals | `.2EX` `PVDI`, scores 0 to 4 | vocal loops; 3 and 4 count as voice |

## Writing

One row per cue in `djmdCue`:

| Field | Hot cue | Memory cue |
| --- | --- | --- |
| `Kind` | A, B, C = 1, 2, 3 and D to H = 5 to 9 | 0 |
| `Color` | -1 | 255 (no colour) |
| `ColorTableIndex` | purple 56, yellow 32, light blue 5, red 42, green 22, orange 38 | 0 |
| `ActiveLoop` | 1 on pad H, otherwise 0 | 0 |
| `InMsec` / `InFrame` | milliseconds / milliseconds × 150 ÷ 1000 | same |
| `OutMsec` | -1, or the loop end | -1 |
| `BeatLoopSize` | empty, or beats × 65536 + 1 for a loop | empty |
| `Comment` | the label | the label |

Two more places change in the same save: `contentCue` holds a JSON copy of the track's cues, and
`djmdContent.CueUpdated` counts changes. The analysis files are never written.

The colour numbers were [measured by someone else](https://github.com/fantuz/rekordbox-migration-helper/issues/231) in
rekordbox 7.2.20.

## Not known yet

- Whether `ActiveLoop = 1` is all an active hot cue loop needs. [Another project](https://github.com/chrisle/rbxport/pull/590)
  found that rekordbox uses this column for hot cues, by reading the program, but nobody we found has published the value.
- Variable bitrate MP3s need `InMpegFrame` and `InMpegAbs`, which we can't work out, so those tracks are skipped. They are
  recognised by the `Xing` or `VBRI` mark in the first frame, or by frames with different bitrates. For constant bitrate
  MP3s rekordbox leaves these fields at 0, and so do we.
- Whether recent rekordbox 7 versions want the seek fields (`InPointSeekInfo`) filled in.
- How Cloud Library Sync treats the new rows.
