from unittest.mock import patch

from mangafire.api import MangaFireAPI
from mangafire.models import Manga, Page


def test_get_manga():
    api = MangaFireAPI()

    response = {
        "data": {
            "id": "v92q7",
            "slug": "kagurabachii",
            "url": "/title/v92q7-kagurabachii",
            "title": "Kagurabachi",
            "type": "manga",
            "languages": ["en", "pt-br"],
        }
    }

    with patch.object(api, "_get", return_value=response) as mock_get:
        manga = api.get_manga("v92q7")

    assert isinstance(manga, Manga)
    assert manga.id == "v92q7"
    assert manga.title == "Kagurabachi"
    assert manga.languages == ("en", "pt-br")

    mock_get.assert_called_once_with("titles/v92q7")


def test_get_reader_returns_pages_in_order():
    api = MangaFireAPI()

    response = {
        "data": {
            "id": "rnzyo",
            "number": 1,
            "name": None,
            "language": "en",
            "type": "volume",
            "title": {"id": "60vx9", "title": "Übel Blatt II"},
            "pages": {
                "items": [
                    {"url": "https://img/1.jpg", "width": 900, "height": 1291},
                    {"url": "", "width": 0},
                    {"url": "https://img/2.jpg"},
                ]
            },
            "chapters": [],
            "prev": None,
            "next": None,
        }
    }

    with patch.object(api, "_get", return_value=response) as mock_get:
        content = api.get_reader("volume", "rnzyo")

    mock_get.assert_called_once_with("volumes/rnzyo")
    assert content.kind == "volume"
    assert content.number == 1
    assert content.manga_title == "Übel Blatt II"
    assert content.pages == (
        Page("https://img/1.jpg", 900, 1291),
        Page("https://img/2.jpg", None, None),
    )
