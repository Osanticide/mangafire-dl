from unittest.mock import patch

from mangafire.api import MangaFireAPI
from mangafire.models import Volume


def make_volume_item(
    volume_id: str,
    number: int,
    language: str,
    chapter_count: int,
) -> dict:
    # Shape of /api/v2/titles/{id}/volumes items (December 2026).
    return {
        "id": volume_id,
        "number": number,
        "name": None,
        "language": language,
        "chapter_count": chapter_count,
        "poster_url": "https://s.mfcdn.nl/images/volume/x.webp",
    }


def page(items, page_number=1, last_page=1):
    return {
        "data": items,
        "meta": {"page": page_number, "last_page": last_page, "total": len(items)},
    }


def test_get_bleach_volumes():
    api = MangaFireAPI()

    items = [
        make_volume_item("qmmr1e", 73, "pt-br", 10),
        make_volume_item("r0656", 72, "pt-br", 9),
    ]

    with patch.object(api, "_get", return_value=page(items)) as mock_get:
        volumes = api.get_volumes("027", language="pt-br")

    assert len(volumes) == 2
    assert all(isinstance(volume, Volume) for volume in volumes)
    assert [volume.number for volume in volumes] == [73, 72]
    assert volumes[0].name == "Volume 73"

    mock_get.assert_called_once_with(
        "titles/027/volumes",
        {"language": "pt-br", "page": 1, "limit": 100},
    )


def test_find_bleach_volume_14_pt_br():
    api = MangaFireAPI()

    items = [
        make_volume_item("a1", 14, "pt-br", 8),
        make_volume_item("a2", 14, "en", 8),
        make_volume_item("a3", 15, "pt-br", 9),
    ]

    with patch.object(api, "_get", return_value=page(items)):
        volumes = api.get_volumes("027")

    volume_14 = next(
        volume
        for volume in volumes
        if volume.language == "pt-br" and volume.number == 14
    )

    assert volume_14.id == "a1"
    assert volume_14.number == 14
    assert volume_14.language == "pt-br"
    assert volume_14.chapter_count == 8


def test_volumes_follow_last_page():
    api = MangaFireAPI()
    pages = [
        page([make_volume_item("a", 1, "en", 5)], 1, 2),
        page([make_volume_item("b", 2, "en", 5)], 2, 2),
    ]

    with patch.object(api, "_get", side_effect=pages) as mock_get:
        volumes = api.get_volumes("027", language="en")

    assert [volume.id for volume in volumes] == ["a", "b"]
    assert mock_get.call_count == 2
