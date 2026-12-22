"""Built-in print layouts a songbook can start from."""

from app.schemas.songbook import SongbookPrintPreset, SongbookPrintSettings

# Every option is set, so a preset gives the same result whatever the global
# settings are. Picking a preset copies these values into the songbook; the
# user can then change any of them.
PRINT_PRESETS: tuple[SongbookPrintPreset, ...] = (
    SongbookPrintPreset(
        id="compact-a4",
        name="Compact A4",
        settings=SongbookPrintSettings(
            paper_size="A4",
            orientation="portrait",
            margin_mm=10,
            font_size=9,
            chord_weight="bold",
            chord_color="#2c5282",
            page_numbers=True,
            cover_page=True,
            table_of_contents=True,
            page_breaks="keep_together",
            section_labels="plain",
            default_columns=2,
            booklet=False,
            long_songs_start_left=False,
        ),
    ),
    SongbookPrintPreset(
        id="campfire-a5",
        name="Campfire A5",
        settings=SongbookPrintSettings(
            paper_size="A5",
            orientation="portrait",
            margin_mm=10,
            font_size=10,
            chord_weight="bold",
            chord_color="#2c5282",
            page_numbers=True,
            cover_page=True,
            table_of_contents=True,
            page_breaks="new_page",
            section_labels="underlined",
            default_columns=1,
            booklet=False,
            long_songs_start_left=False,
        ),
    ),
    SongbookPrintPreset(
        id="large-print",
        name="Large print",
        settings=SongbookPrintSettings(
            paper_size="A4",
            orientation="portrait",
            margin_mm=15,
            font_size=16,
            chord_weight="bold",
            chord_color="#000000",
            page_numbers=True,
            cover_page=True,
            table_of_contents=True,
            page_breaks="new_page",
            section_labels="underlined",
            default_columns=1,
            booklet=False,
            long_songs_start_left=False,
        ),
    ),
)
