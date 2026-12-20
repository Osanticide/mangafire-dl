import pytest

from mangafire.parser import (
    InvalidMangaFireURLError,
    parse_manga_id,
    parse_manga_title,
)


def test_parse_manga_id_from_id_only_url():
    assert parse_manga_id("https://mangafire.to/title/027") == "027"


def test_parse_manga_id_from_slug_url():
    assert parse_manga_id("https://mangafire.to/title/027-bleach") == "027"


def test_parse_manga_id_from_volume_url():
    assert parse_manga_id("https://mangafire.to/title/027/volume/616") == "027"


def test_parse_manga_id_from_chapter_url():
    assert parse_manga_id("https://mangafire.to/title/027/chapter/6056551") == "027"


def test_parse_manga_id_with_slug_and_volume():
    assert (
        parse_manga_id("https://mangafire.to/title/027-bleach/volume/144770") == "027"
    )


def test_parse_manga_id_rejects_wrong_domain():
    with pytest.raises(InvalidMangaFireURLError):
        parse_manga_id("https://example.com/title/027")


def test_parse_manga_id_rejects_wrong_path():
    with pytest.raises(InvalidMangaFireURLError):
        parse_manga_id("https://mangafire.to/manga/027")


def test_parse_manga_id_rejects_invalid_scheme():
    with pytest.raises(InvalidMangaFireURLError):
        parse_manga_id("ftp://mangafire.to/title/027")


def test_parse_manga_title_from_slug_url():
    assert parse_manga_title("https://mangafire.to/title/027-bleach") == "Bleach"


def test_parse_manga_title_from_multiword_slug():
    assert parse_manga_title("https://mangafire.to/title/abc-blue-box") == "Blue Box"


def test_parse_manga_title_without_slug():
    assert parse_manga_title("https://mangafire.to/title/027") == "027"


import pytest as _pytest

from mangafire.parser import normalize_manga_url, parse_direct_resource_url


@_pytest.mark.parametrize(
    "value, expected",
    [
        ("v92q7", "https://mangafire.to/title/v92q7"),
        (
            "https://www.mangafire.to/title/60vx9-ubel-blatt/",
            "https://mangafire.to/title/60vx9-ubel-blatt",
        ),
        (
            "http://mangafire.to/title/60vx9-ubel-blatt?ref=home#top",
            "https://mangafire.to/title/60vx9-ubel-blatt",
        ),
        (
            "  https://mangafire.to/title/027-bleach/volume/144857  ",
            "https://mangafire.to/title/027-bleach/volume/144857",
        ),
        ("https://example.com/title/027", "https://example.com/title/027"),
    ],
)
def test_normalize_manga_url(value, expected):
    assert normalize_manga_url(value) == expected


def test_direct_url_from_www_host_uses_canonical_manga_url():
    resource = parse_direct_resource_url(
        "https://www.mangafire.to/title/027-bleach/chapter/9"
    )

    assert resource.manga_url == "https://mangafire.to/title/027-bleach"
    assert resource.resource_type == "chapter"
    assert resource.resource_id == "9"
