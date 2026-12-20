from unittest.mock import patch

from mangafire.api import MangaFireAPI
from mangafire.models import Chapter


def make_chapter_item(number: int, language: str, type_: str = "official") -> dict:
    # Shape of /api/v2/titles/{id}/chapters items (December 2026).
    return {
        "id": f"c{number}",
        "number": number,
        "name": None,
        "volume": 1,
        "language": language,
        "type": type_,
        "created_at": 1757065323,
        "updated_at": 1757065323,
    }


def test_get_bleach_chapters_pt_br():
    api = MangaFireAPI()

    items = [
        make_chapter_item(1, "pt-br"),
        make_chapter_item(2, "pt-br", "unofficial"),
    ]

    with patch.object(api, "_get_paginated", return_value=items) as mock_paginated:
        chapters = api.get_chapters("027", language="pt-br")

    assert len(chapters) == 2
    assert all(isinstance(chapter, Chapter) for chapter in chapters)
    assert all(chapter.language == "pt-br" for chapter in chapters)
    assert [chapter.type for chapter in chapters] == ["official", "unofficial"]
    assert chapters[0].name == "Chapter 1"

    mock_paginated.assert_called_once_with(
        "titles/027/chapters",
        {"language": "pt-br", "order": "asc"},
    )


def test_bleach_chapters_are_paginated():
    api = MangaFireAPI()

    pages = [
        {
            "data": [make_chapter_item(number, "en") for number in range(1, 101)],
            "meta": {"page": 1, "last_page": 3, "has_more": True},
        },
        {
            "data": [make_chapter_item(number, "en") for number in range(101, 201)],
            "meta": {"page": 2, "last_page": 3, "has_more": True},
        },
        {
            "data": [make_chapter_item(number, "en") for number in range(201, 246)],
            "meta": {"page": 3, "last_page": 3, "has_more": False},
        },
    ]

    with patch.object(api, "_get", side_effect=pages) as mock_get:
        chapters = api.get_chapters("027", language="en")

    assert len(chapters) == 245
    assert all(chapter.language == "en" for chapter in chapters)

    calls = mock_get.call_args_list
    assert [call.args[1]["page"] for call in calls] == [1, 2, 3]
    assert all(call.args[1]["limit"] == 100 for call in calls)
    assert all(call.args[1]["language"] == "en" for call in calls)


def test_pagination_falls_back_to_has_more():
    api = MangaFireAPI()
    pages = [
        {"data": [make_chapter_item(1, "en")], "meta": {"has_more": True}},
        {"data": [make_chapter_item(2, "en")], "meta": {"has_more": False}},
    ]

    with patch.object(api, "_get", side_effect=pages) as mock_get:
        chapters = api.get_chapters("027", language="en")

    assert [chapter.number for chapter in chapters] == [1, 2]
    assert mock_get.call_count == 2
