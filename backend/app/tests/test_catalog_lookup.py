"""Song metadata catalog: finding a song by its title and artist (#345)."""

import pytest
from app.services.catalog import catalog_key, lookup_keys


@pytest.mark.parametrize(
    ("value", "key"),
    [
        ("Hey, Jude!", "hey jude"),
        ("  Café   del  Mar ", "cafe del mar"),
        ("STRASSE", "strasse"),
        ("Straße", "strasse"),
        ("Žluťoučký kůň", "zlutoucky kun"),
        ("Катюша", "катюша"),
        ("사랑해요", "사랑해요"),
        ("ﬁne_day", "fine day"),
        ("!!! ...", ""),
        ("", ""),
    ],
)
def test_the_key_ignores_case_accents_and_punctuation(value, key):
    assert catalog_key(value) == key


def test_a_long_title_gives_a_key_within_the_column_limit():
    # "ﬃ" unpacks to three letters; the key must still fit the index.
    assert len(catalog_key("ﬃ" * 500)) == 500
    assert catalog_key("a" * 499 + " b") == "a" * 499


def test_the_artist_keys_hold_each_performer_and_the_whole_list():
    assert lookup_keys("Amazing Grace", "Judy Collins; Joan Baez; ") == {
        "title_key": "amazing grace",
        "artist_keys": ["judy collins", "joan baez", "judy collins joan baez"],
    }
    assert lookup_keys("X", "Abba")["artist_keys"] == ["abba"]
    assert lookup_keys("X", None)["artist_keys"] == []
