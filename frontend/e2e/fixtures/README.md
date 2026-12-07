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

`musicxml-study.musicxml` is a hand-written two-bar MusicXML 4.0 score for the
MusicXML upload and player tests.

`musicxml-study.mxl` is the same score packed as compressed MusicXML: a zip with
a `mimetype` member, `META-INF/container.xml` and the score.

`not-musicxml.xml` is a plain SVG document: valid XML that is not a score.
