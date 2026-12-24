"""Reading a list of song references: lines, CSV/TSV, URLs, bookmarks (#153)."""

import pytest
from app.main import app
from app.services import reference_list
from app.services.auth import create_access_token
from app.services.reference_list import (
    BOOKMARKS,
    LINES,
    MAX_INPUT_BYTES,
    TABLE,
    ReferenceListError,
    parse_reference_list,
)
from fastapi.testclient import TestClient

BOOKMARKS_HTML = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>Bookmarks</TITLE>
<H1>Bookmarks</H1>
<DL><p>
    <DT><H3>Chords</H3>
    <DL><p>
        <DT><A HREF="https://tabs.ultimate-guitar.com/tab/oasis/\
wonderwall-chords-27596">Wonderwall Chords by Oasis &amp; friends</A>
        <DT><A HREF="javascript:alert(1)">Bookmarklet</A>
    </DL><p>
    <DT><A HREF="place:sort=8&maxResults=10">Recent tags</A>
    <DT><A HREF="https://example.com/news">Some news site</A>
</DL><p>
"""


def _rows(text: str, filename: str | None = None):
    return parse_reference_list(text, filename).rows


def test_artist_title_lines_become_rows():
    result = parse_reference_list(
        "Oasis - Wonderwall\n\n  Old Crow Medicine Show – Wagon Wheel  \n"
        "Simon & Garfunkel — The Boxer - Live\n"
    )

    assert result.format == LINES
    assert [(row.artist, row.title) for row in result.rows] == [
        ("Oasis", "Wonderwall"),
        ("Old Crow Medicine Show", "Wagon Wheel"),
        ("Simon & Garfunkel", "The Boxer - Live"),
    ]
    assert [row.line for row in result.rows] == [1, 3, 4]
    assert [row.index for row in result.rows] == [0, 1, 2]
    assert all(row.error is None for row in result.rows)


def test_a_line_without_artist_and_title_is_reported_not_dropped():
    rows = _rows("Wonderwall\nOasis - Wonderwall\n - Nameless")

    assert [row.error for row in rows] == [
        "Expected 'Artist - Title' or a URL.",
        None,
        "Expected 'Artist - Title' or a URL.",
    ]


def test_a_url_list_keeps_the_urls_and_reports_bad_ones():
    rows = _rows(
        "https://tabs.ultimate-guitar.com/tab/1\n"
        "ftp://example.com/song.txt\n"
        "http://exa mple.com/\n"
        "https://example.com:99999/\n"
    )

    assert rows[0].url == "https://tabs.ultimate-guitar.com/tab/1"
    assert rows[0].error is None
    assert rows[1].error == "Only http and https links can be imported."
    assert rows[2].error == "Not a valid URL."
    assert rows[3].error == "Not a valid URL."
    assert [row.url for row in rows[1:]] == [None, None, None]


def test_an_overlong_url_is_refused():
    [row] = _rows("https://example.com/" + "a" * 3000)

    assert row.url is None
    assert "too long" in (row.error or "")


def test_csv_reads_named_columns_in_any_order():
    result = parse_reference_list(
        "Artist,Title,Album,ISRC,Key,Duration,URL\n"
        'Oasis,Wonderwall,"(What\'s the Story) Morning Glory?",GB-AHT-95-00049,'
        "F#m,4:18,\n"
        "Old Crow Medicine Show,Wagon Wheel,,,,,https://example.com/wagon\n",
        "list.csv",
    )

    assert result.format == TABLE
    first, second = result.rows
    assert (first.artist, first.title) == ("Oasis", "Wonderwall")
    assert first.album == "(What's the Story) Morning Glory?"
    assert first.isrc == "GBAHT9500049"
    assert first.key == "F#m"
    assert first.duration_seconds == 258
    assert first.url is None
    assert second.url == "https://example.com/wagon"
    assert [row.line for row in result.rows] == [1, 2]


def test_an_exportify_csv_is_a_table_with_title_and_artist():
    rows = _rows(
        "\ufeffTrack URI,Track Name,Artist Name(s),Album Name,"
        "Track Duration (ms),ISRC\n"
        "spotify:track:1,Wonderwall,Oasis,Morning Glory,258773,GBAHT9500049\n",
        "liked.csv",
    )

    assert (rows[0].title, rows[0].artist, rows[0].album) == (
        "Wonderwall",
        "Oasis",
        "Morning Glory",
    )
    assert rows[0].duration_seconds == 259


def test_pasted_tsv_with_a_header_is_a_table():
    result = parse_reference_list("title\tartist\nWonderwall\tOasis\n")

    assert result.format == TABLE
    assert (result.rows[0].title, result.rows[0].artist) == ("Wonderwall", "Oasis")


def test_a_pasted_line_with_a_comma_stays_a_line():
    result = parse_reference_list("Crosby, Stills & Nash - Helplessly Hoping")

    assert result.format == LINES
    assert result.rows[0].artist == "Crosby, Stills & Nash"


def test_a_csv_file_without_a_title_or_url_column_is_refused():
    with pytest.raises(ReferenceListError, match="'title' or 'url' column"):
        parse_reference_list("band,piece\nOasis,Wonderwall\n", "list.csv")


def test_bad_table_cells_are_reported_per_row():
    rows = _rows(
        "title,artist,isrc,duration,url\n"
        "Wonderwall,Oasis,nope,,\n"
        "Wagon Wheel,,,9:99,\n"
        ",Nobody,,,\n"
        ",,,,javascript:alert(1)\n"
        "The Boxer,Simon & Garfunkel,,1:02:03,\n",
        "list.csv",
    )

    assert [row.error for row in rows] == [
        "Not a valid ISRC: nope.",
        "The duration must be seconds, m:ss or h:mm:ss.",
        "The row has neither a title nor a URL.",
        "Only http and https links can be imported.",
        None,
    ]
    assert rows[1].artist is None
    assert rows[4].duration_seconds == 3723


def test_a_short_table_row_leaves_missing_cells_empty():
    [row] = _rows("title,artist,album\nWonderwall\n", "list.csv")

    assert (row.title, row.artist, row.album, row.error) == (
        "Wonderwall",
        None,
        None,
        None,
    )


def test_bookmarks_keep_web_links_and_report_the_others():
    result = parse_reference_list(BOOKMARKS_HTML, "bookmarks.html")

    assert result.format == BOOKMARKS
    rows = result.rows
    assert [row.label for row in rows] == [
        "Wonderwall Chords by Oasis & friends",
        "Bookmarklet",
        "Recent tags",
        "Some news site",
    ]
    assert rows[0].url == (
        "https://tabs.ultimate-guitar.com/tab/oasis/wonderwall-chords-27596"
    )
    assert rows[0].error is None
    assert rows[1].error == "Only http and https links can be imported."
    assert rows[2].error == "Only http and https links can be imported."
    # A page that is not a song is still a readable link; matching decides.
    assert rows[3].url == "https://example.com/news"
    assert rows[3].error is None
    assert all(row.title is None for row in rows)
    assert rows[0].line == 8


def test_pasted_bookmarks_html_is_recognised_without_a_filename():
    assert parse_reference_list(BOOKMARKS_HTML).format == BOOKMARKS


def test_bookmarks_without_links_are_refused():
    with pytest.raises(ReferenceListError, match="No song references"):
        parse_reference_list("<html><body>Nothing</body></html>", "b.html")


def test_text_fields_lose_control_characters_and_are_capped():
    [row] = _rows("Oasis\x07 - " + "W" * 600)

    assert row.artist == "Oasis"
    assert row.title == "W" * 512


@pytest.mark.parametrize("text", ["", "  \n\n "])
def test_an_empty_list_is_refused(text):
    with pytest.raises(ReferenceListError, match="empty"):
        parse_reference_list(text)


def test_too_many_rows_are_refused(monkeypatch):
    monkeypatch.setattr(reference_list, "MAX_ROWS", 3)

    with pytest.raises(ReferenceListError, match="too many rows"):
        parse_reference_list("\n".join(f"A - Song {n}" for n in range(4)))
    with pytest.raises(ReferenceListError, match="too many rows"):
        parse_reference_list(
            "title\n" + "\n".join(f"Song {n}" for n in range(4)), "list.csv"
        )
    assert len(_rows("\n".join(f"A - Song {n}" for n in range(3)))) == 3


def test_a_too_large_list_is_refused(monkeypatch):
    monkeypatch.setattr(reference_list, "MAX_INPUT_BYTES", 10)

    with pytest.raises(ReferenceListError, match="too large"):
        parse_reference_list("Oasis - Wonderwall")


def test_fifty_rows_are_read_in_order():
    rows = _rows("\n".join(f"Artist {n} - Song {n}" for n in range(50)))

    assert len(rows) == 50
    assert rows[49].title == "Song 49"


def _post(**kwargs):
    return TestClient(app).post(
        "/api/songs/import/references",
        headers={"Authorization": f"Bearer {create_access_token()}"},
        **kwargs,
    )


def test_the_endpoint_reads_pasted_text():
    response = _post(data={"text": "Oasis - Wonderwall\nnonsense"})

    assert response.status_code == 200
    data = response.json()
    assert data["format"] == LINES
    assert data["rows"][0]["title"] == "Wonderwall"
    assert data["rows"][1]["error"] == "Expected 'Artist - Title' or a URL."


def test_the_endpoint_reads_an_uploaded_windows_1250_csv():
    csv_bytes = "title,artist\nPísnička,Žlutý pes\n".encode("cp1250")

    response = _post(files={"file": ("list.csv", csv_bytes, "text/csv")})

    assert response.status_code == 200
    row = response.json()["rows"][0]
    assert (row["title"], row["artist"]) == ("Písnička", "Žlutý pes")


def test_the_endpoint_refuses_a_binary_file():
    response = _post(files={"file": ("list.txt", b"\x00\x01", "text/plain")})

    assert response.status_code == 400
    assert response.json()["detail"] == "This is not a text file."


def test_the_endpoint_refuses_a_file_over_the_limit(monkeypatch):
    monkeypatch.setattr("app.api.song_import.MAX_INPUT_BYTES", 8)

    response = _post(files={"file": ("list.txt", b"Oasis - Wonderwall", "text/plain")})

    assert response.status_code == 400
    assert "too large" in response.json()["detail"]


def test_the_endpoint_reads_pasted_text_over_one_megabyte():
    line = "Oasis - Wonderwall " + "x" * 2000 + "\n"
    text = line * (MAX_INPUT_BYTES * 3 // 4 // len(line))

    # A browser sends FormData as multipart, where Starlette limits each part.
    response = _post(files={"text": (None, text)})

    assert response.status_code == 200
    assert response.json()["format"] == LINES


def test_the_endpoint_refuses_pasted_text_over_the_limit():
    response = _post(files={"text": (None, "x" * (MAX_INPUT_BYTES + 1))})

    assert response.status_code == 400


def test_the_endpoint_needs_exactly_one_input():
    neither = _post(data={})
    both = _post(
        data={"text": "Oasis - Wonderwall"},
        files={"file": ("list.txt", b"Oasis - Wonderwall", "text/plain")},
    )

    assert neither.status_code == 400
    assert both.status_code == 400


def test_the_endpoint_reports_an_unreadable_list():
    response = _post(data={"text": "  "})

    assert response.status_code == 400
    assert response.json()["detail"] == "The list is empty."


def test_the_endpoint_requires_login():
    response = TestClient(app).post(
        "/api/songs/import/references", data={"text": "Oasis - Wonderwall"}
    )

    assert response.status_code == 401


def test_a_bad_duration_in_milliseconds_is_reported():
    [row] = _rows("title,duration (ms)\nWonderwall,-5\n", "list.csv")

    assert row.duration_seconds is None
    assert row.error == "The duration must be seconds, m:ss or h:mm:ss."


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("duration (ms)", "9" * 5000),
        ("duration", "9" * 5000),
        ("duration", "9" * 5000 + ":04:18"),
    ],
)
def test_a_very_long_duration_is_a_row_error(column: str, value: str):
    rows = _rows(f"title,{column}\nWonderwall,{value}\nSupersonic,258\n", "list.csv")

    assert rows[0].duration_seconds is None
    assert rows[0].error == "The duration must be seconds, m:ss or h:mm:ss."
    assert rows[1].error is None


def test_an_isrc_with_non_ascii_digits_is_refused():
    [row] = _rows(
        "title,isrc\nWonderwall,GBAHT\u0669\u0665\u0660\u0660\u0660\u0664\u0669\n",
        "list.csv",
    )

    assert row.isrc is None
    assert row.error is not None
    assert row.error.startswith("Not a valid ISRC")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("duration", "\u0662\u0665\u0668"),
        ("duration", "4:\u0661\u0668"),
        ("duration (ms)", "\u0662\u0665\u0668\u0660\u0660\u0660"),
    ],
)
def test_a_duration_with_non_ascii_digits_is_a_row_error(column: str, value: str):
    [row] = _rows(f"title,{column}\nWonderwall,{value}\n", "list.csv")

    assert row.duration_seconds is None
    assert row.error == "The duration must be seconds, m:ss or h:mm:ss."
