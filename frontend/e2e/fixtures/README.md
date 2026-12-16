# Test fixtures

`open-string-study.gp` is a small GP7 file generated from alphaTex with alphaTab's
`Gp7Exporter`. It is self-created for the tab-player test, not a copied tab.

```tex
\title "Open String Study"
\artist "Songbook"
\tempo 100
.
\track "Guitar"
\staff {score tabs}
\tuning e5 b4 g4 d4 a3 e3
:4 0.6 2.5 2.4 0.3 | :4 3.6 2.5 0.4 1.3 |
```

`two-track-study.gp` uses the same exporter with a guitar and a bass track.

```tex
\title "Two Track Study"
\artist "Songbook"
\tempo 100
\track "Guitar"
\staff {score tabs}
\tuning e5 b4 g4 d4 a3 e3
:4 0.6 2.5 2.4 0.3 | :4 3.6 2.5 0.4 1.3 |
\track "Bass"
\staff {tabs}
\tuning e3 b2 g2 d2 a1 e1
:4 0.6 2.5 3.4 1.3 | :4 0.5 2.4 3.3 1.2 |
```

`lyrics-chords-study.gp` uses the same exporter. Lyrics sit on a voice track and chord
names on a guitar track, so the ChordPro draft test checks that they line up.

```tex
\title "Lyrics and Chords Study"
\artist "Songbook"
\tempo 96
\track "Voice"
\staff {score}
\lyrics "Sun-ny morn-ing on the hill, wake up and sing a-long with me"
\ks G
\section "Intro" :1 r | r |
\section "Verse 1" :4 7.3 7.3 r 7.3 | 7.3 7.3 7.3 7.3 | :2 7.3 7.3 |
\section "Chorus" :4 7.3 7.3 7.3 7.3 | :2 7.3 7.3 | :1 r |
\track "Guitar"
\staff {tabs}
\chord ("G" 3 0 0 0 2 3)
\chord ("C" 0 1 0 2 3 x)
\chord ("D" 2 3 2 0 x x)
\chord ("Em" 0 0 0 2 2 0)
:1 3.6{ch "G"} | 0.4{ch "D"} |
:4 3.6{ch "G"} 3.6 3.6{ch "C"} 3.6 | 3.6{ch "G"} 3.6 3.6{ch "D"} 3.6 | 0.6{ch "Em"} 0.6 0.6 0.6 |
:4 3.5{ch "C"} 0.4{ch "D"} 0.4 0.4 | 3.6{ch "G"} 3.6 0.4{ch "D"} 0.4 | :1 3.6{ch "G"} |
```

`rests-only-study.gp` uses the same exporter. It has no lyrics, chord names or notes,
so the draft test checks that it is refused.

```tex
\title "Rests Only Study"
\artist "Songbook"
\tempo 100
.
\track "Guitar"
\staff {score tabs}
:1 r | r |
```

`musicxml-study.musicxml` is a hand-written two-bar MusicXML 4.0 score for the
MusicXML upload and player tests.

`musicxml-study.mxl` is the same score packed as compressed MusicXML: a zip with
a `mimetype` member, `META-INF/container.xml` and the score.

`not-musicxml.xml` is a plain SVG document: valid XML that is not a score.

`midi-study.mid` is a synthetic two-track MIDI file (a 3/4 melody at 100 BPM and a
held bass note) built by `two_track_midi()` in `backend/app/tests/midi_files.py`.
`midi-study.musicxml` is the backend's conversion of it, titled "MIDI Study", so
the player test loads real converter output.

`cover.png` is a plain blue 160×100 image for the songbook cover test.
