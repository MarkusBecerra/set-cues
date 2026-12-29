# The cue system

The default layout follows the system of the DJ whose videos this project started from (engineermegs on Instagram). One
video shows the written rules of their own tool on screen, and these are those rules. "Bars" are 4 beats.

```
 A            B          C                                        D            H
 |            |          |                                        |           (loop)
 | intro/beat | quiet    | DROP          | quiet    | DROP        |   | outro        |
 m            m          m               m          m           m
 first beat   breakdown  drop            breakdown2 drop 2      ending soon        (m = memory cue)
```

## Pads

- **A, first beat.** Purple.
- **B, first breakdown.** Blue. A quiet stretch of 8 bars or more.
- **C, first drop.** Red. Where the full energy returns after B. The beat coming in after the intro doesn't count.
  Without a clear breakdown or drop, B and C go on the next changes in the track and are labelled `(check)`.
- **D, the way out.** Purple. For when the floor is losing energy: jump here and mix out. It's the start of the last drop
  if that is 32 bars or shorter, otherwise the phrase 16 bars before the outro. It is at least 16 bars before H. With only
  one drop it moves to the last phrase at least 8 bars before H, and on a short edit it shares the spot with C.
- **E, F, G, vocal loops.** Green, 4 bars. For layering over other songs.
- **H, outro loop.** Orange, 4 bars, active: it starts looping by itself, so the track can't run out mid-mix. It sits at the
  start of the outro, or 8 bars later when the outro is 16 bars or longer. It never starts on the first bar of a phrase,
  where the crash still rings, and never crosses into another phrase. If 4 bars don't fit, it is 2.

## Memory cues

They are countdown markers. rekordbox can show the beats left until the next one, so they only go where something really
changes, and at least 8 bars apart: the first beat, every breakdown, every drop, the beat coming in after a quiet intro, and
one "ending soon" cue on a phrase about 45 to 65 seconds before the end (never under 30). Tracks over 10 minutes get none at
breakdowns.

## Where this program differs

- Vocal loops aren't labelled with the lyrics, and the rule for picking them isn't in the video. Ours takes one loop from each
  vocal, then more from the long ones, at least 8 bars apart.
- The creator's tool also listens for crashes and fills around the outro loop. Ours only goes by the phrases.
- The creator's tool listens for a steady kick to find the beat coming in. Ours goes by loudness.
- "Ending soon" is left out when no phrase starts 30 to 90 seconds before the end.
- H is never more than 24 bars before the end, so that its loop can't trap a track early. In an outro of a bar or two, H goes
  just before it.
- D never lands inside a breakdown. Where a phrase is very long, D may sit in the middle of it, 16 bars ahead of the next quiet part.
- The names of the memory cue labels are ours. The full label on pad D is cut off in the videos ("auto: outro ju…").
