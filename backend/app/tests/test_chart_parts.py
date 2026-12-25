import pytest

from app.services.chart_parts import (
    ChartPart,
    Clef,
    Family,
    PartKind,
    identify_part,
    identify_parts,
    normalise_name,
)


def labels(parts: list[ChartPart]) -> list[str]:
    return [part.label for part in parts]


class TestBigBandSet:
    # File names as a typical set ships them, in the shuffled order a zip
    # listing or a file picker gives.
    NAMES = (
        "Night Train - Drums.pdf",
        "Night Train - Trumpet 2.pdf",
        "Night Train - Alto Sax 1.pdf",
        "Night Train - Bass Trombone.pdf",
        "Night Train - Full Score.pdf",
        "Night Train - Tenor Sax 2.pdf",
        "Night Train - Bari Sax.pdf",
        "Night Train - Trumpet 1.pdf",
        "Night Train - Trombone 1.pdf",
        "Night Train - Alto Sax 2.pdf",
        "Night Train - Guitar.pdf",
        "Night Train - Tenor Sax 1.pdf",
        "Night Train - Piano.pdf",
        "Night Train - Bass.pdf",
        "Night Train - Lead Vocal.pdf",
        "Night Train - Backing Vocals.pdf",
        "Night Train - Strings.pdf",
        "Night Train - Synth.pdf",
    )

    def test_parts_come_back_in_score_order(self):
        assert labels(identify_parts(self.NAMES)) == [
            "Score",
            "Alto Sax 1",
            "Alto Sax 2",
            "Tenor Sax 1",
            "Tenor Sax 2",
            "Baritone Sax",
            "Trumpet 1",
            "Trumpet 2",
            "Trombone 1",
            "Bass Trombone",
            "Piano",
            "Synth",
            "Guitar",
            "Bass",
            "Drums",
            "Lead Vocal",
            "Backing Vocals",
            "Strings",
        ]

    def test_each_part_keeps_its_source_name(self):
        parts = identify_parts(self.NAMES)

        assert sorted(part.source for part in parts) == sorted(self.NAMES)

    def test_transposition_and_clef_follow_the_instrument(self):
        parts = {part.label: part for part in identify_parts(self.NAMES)}

        expected = {
            "Alto Sax 1": ("Eb", -9, Clef.treble, Family.saxes),
            "Tenor Sax 2": ("Bb", -14, Clef.treble, Family.saxes),
            "Baritone Sax": ("Eb", -21, Clef.treble, Family.saxes),
            "Trumpet 1": ("Bb", -2, Clef.treble, Family.trumpets),
            "Bass Trombone": ("C", 0, Clef.bass, Family.trombones),
            "Guitar": ("C", -12, Clef.treble, Family.rhythm),
            "Bass": ("C", -12, Clef.bass, Family.rhythm),
            "Piano": ("C", 0, Clef.grand, Family.rhythm),
            "Drums": ("C", 0, Clef.percussion, Family.rhythm),
            "Lead Vocal": ("C", 0, Clef.treble, Family.vocals),
        }
        for label, (transposition, offset, clef, family) in expected.items():
            part = parts[label]
            assert (
                part.transposition,
                part.concert_offset,
                part.clef,
                part.family,
            ) == (transposition, offset, clef, family), label

    def test_score_has_no_instrument(self):
        score = identify_parts(self.NAMES)[0]

        assert score == ChartPart(
            source="Night Train - Full Score.pdf", kind=PartKind.score
        )


class TestNames:
    @pytest.mark.parametrize(
        ("name", "label"),
        [
            ("Alto 1.pdf", "Alto Sax 1"),
            ("TENOR_2.PDF", "Tenor Sax 2"),
            ("bari.pdf", "Baritone Sax"),
            ("Baritone.pdf", "Baritone Sax"),
            ("Tpt1.pdf", "Trumpet 1"),
            ("Tbn 3.pdf", "Trombone 3"),
            ("B-Tbn.pdf", "Bass Trombone"),
            ("Gtr.pdf", "Guitar"),
            ("1st Trumpet.pdf", "Trumpet 1"),
            ("Trumpet II.pdf", "Trumpet 2"),
            ("Flugelhorn.pdf", "Flugelhorn"),
            ("Horn in F.pdf", "Horn"),
            ("Soprano Sax.pdf", "Soprano Sax"),
            ("Electric Bass.pdf", "Bass"),
            ("Drum Set.pdf", "Drums"),
            ("Vox.pdf", "Lead Vocal"),
            ("BGV.pdf", "Backing Vocals"),
            ("Viola.pdf", "Viola"),
            ("charts/Song/Trombone 2.pdf", "Trombone 2"),
            (r"C:\charts\Song\Trombone 2.pdf", "Trombone 2"),
            ("Song — Alto Sax 2 (E♭).pdf", "Alto Sax 2"),
        ],
    )
    def test_english_names_and_abbreviations(self, name: str, label: str):
        assert identify_part(name).label == label

    @pytest.mark.parametrize(
        ("name", "label"),
        [
            ("Altsaxophon 1.pdf", "Alto Sax 1"),
            ("Tenorsaxophon 2.pdf", "Tenor Sax 2"),
            ("Baritonsaxophon.pdf", "Baritone Sax"),
            ("1. Trompete.pdf", "Trumpet 1"),
            ("Trompete 3 in B.pdf", "Trumpet 3"),
            ("Posaune 2.pdf", "Trombone 2"),
            ("Bassposaune.pdf", "Bass Trombone"),
            ("E-Gitarre.pdf", "Guitar"),
            ("Klavier.pdf", "Piano"),
            ("Kontrabass.pdf", "Bass"),
            ("Schlagzeug.pdf", "Drums"),
            ("Gesang.pdf", "Lead Vocal"),
            ("Chor.pdf", "Backing Vocals"),
            ("Flöte.pdf", "Flute"),
            ("Flügelhorn.pdf", "Flugelhorn"),
            ("Streicher.pdf", "Strings"),
        ],
    )
    def test_german_names(self, name: str, label: str):
        assert identify_part(name).label == label

    @pytest.mark.parametrize(
        "name",
        [
            "Partitur.pdf",
            "Score.pdf",
            "Conductor.pdf",
            "Song - Gesamtpartitur.pdf",
            # A full score keeps its kind even if the song title names an
            # instrument.
            "Trumpet Blues - Full Score.pdf",
        ],
    )
    def test_full_score_is_the_score(self, name: str):
        assert identify_part(name).kind is PartKind.score

    @pytest.mark.parametrize(
        "name",
        [
            "Trumpet Blues - Score.pdf",
            "Drum Boogie - Score.pdf",
            "Organ Grinder Swing - Conductor.pdf",
        ],
    )
    def test_score_word_after_the_song_title_is_the_score(self, name: str):
        assert identify_part(name).kind is PartKind.score

    @pytest.mark.parametrize(
        "name",
        [
            "Night Train - Piano Conductor.pdf",
            "Night Train - Piano-Conductor.pdf",
            "Night Train - Piano Direktion.pdf",
            "Night Train - Klavier Dirigent.pdf",
            "Night Train - Piano/Conductor",
            "Night Train - Piano/Direktion",
        ],
    )
    def test_conductor_word_right_after_an_instrument_is_its_part(self, name: str):
        assert identify_part(name).label == "Piano"

    def test_conductor_word_after_a_part_number_is_that_part(self):
        part = identify_part("Night Train - Trumpet 1 Conductor.pdf")

        assert part.label == "Trumpet 1"

    def test_score_word_right_after_an_instrument_is_the_score(self):
        assert identify_part("Blues for Piano - Score.pdf").kind is PartKind.score

    def test_instrument_after_a_score_word_is_a_part(self):
        assert identify_part("Score - Trumpet 1.pdf").label == "Trumpet 1"

    def test_part_name_wins_over_an_instrument_in_the_song_title(self):
        part = identify_part("Bass Line Boogie - Trumpet 1.pdf")

        assert part.label == "Trumpet 1"

    def test_bare_number_before_the_name_is_not_a_part_number(self):
        assert identify_part("Take 5 - Alto Sax.pdf").number is None

    @pytest.mark.parametrize(
        ("name", "label"), [("Drums v2.pdf", "Drums"), ("Trumpet v3.pdf", "Trumpet")]
    )
    def test_version_suffix_is_not_a_roman_part_number(self, name: str, label: str):
        assert identify_part(name).label == label


class TestUnknown:
    @pytest.mark.parametrize(
        "name",
        ["", "   ", "scan0001.pdf", "Night Train.pdf", "README.txt", "Каталог.pdf"],
    )
    def test_unrecognised_names_are_unknown(self, name: str):
        part = identify_part(name)

        assert part == ChartPart(source=name, kind=PartKind.unknown)
        assert part.label == "Unknown"

    def test_unknown_files_go_last_in_input_order(self):
        parts = identify_parts(["scan2.pdf", "Drums.pdf", "scan1.pdf", "Alto 1.pdf"])

        assert [part.source for part in parts] == [
            "Alto 1.pdf",
            "Drums.pdf",
            "scan2.pdf",
            "scan1.pdf",
        ]

    def test_empty_set_gives_no_parts(self):
        assert identify_parts([]) == []


class TestNormaliseName:
    def test_strips_folder_extension_accents_and_punctuation(self):
        assert normalise_name("Set/Flügelhorn_1 (B♭).PDF") == "flugelhorn 1 bb"

    def test_keeps_a_slash_in_a_title_without_an_extension(self):
        assert normalise_name("Night Train - Piano/Conductor") == (
            "night train piano conductor"
        )

    def test_strips_a_windows_folder(self):
        assert normalise_name(r"C:\Charts\Alto Sax 1.pdf") == "alto sax 1"

    def test_keeps_the_dot_of_a_german_ordinal(self):
        assert normalise_name("2. Posaune.pdf") == "2. posaune"
