import zipfile
from unittest.mock import Mock

import pytest
import requests

from mangafire.models import Page, ReaderContent
from mangafire.native_downloader import (
    EmptyResourceError,
    MangaFireDownloader,
    PageDownloadError,
    build_comic_info,
)


URL = "https://mangafire.to/title/60vx9-ubel-blatt/chapter/nx6y5y2"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-data"
PNG = b"\x89PNG\r\n\x1a\n" + b"png-data"


def content(pages):
    return ReaderContent(
        kind="chapter",
        id="nx6y5y2",
        number=1,
        name="Säbeltanz & <Saber Dance>",
        language="en",
        manga_title="Übel Blatt II",
        pages=tuple(Page(url) for url in pages),
    )


def image_response(body, content_type="image/jpeg", status=200):
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.headers["Content-Type"] = content_type
    return response


def make_downloader(pages, bodies, **kwargs):
    api = Mock()
    api.timeout = 30
    api.get_reader.return_value = content(pages)
    responses = dict(zip(pages, bodies))
    api.session.get.side_effect = lambda url, timeout: responses[url]
    return MangaFireDownloader(api=api, **kwargs), api


def test_downloads_pages_in_order_into_cbz(tmp_path):
    pages = [f"https://img/{n}" for n in range(1, 4)]
    downloader, api = make_downloader(
        pages,
        [image_response(JPEG), image_response(PNG, "image/png"), image_response(JPEG)],
        concurrency=3,
    )
    progress = []
    downloader.page_progress = lambda done, total: progress.append((done, total))
    destination = tmp_path / "out" / "Chapter 001.cbz"

    assert downloader.download(URL, destination) == destination

    api.get_reader.assert_called_once_with("chapter", "nx6y5y2")
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ["001.jpg", "002.png", "003.jpg", "ComicInfo.xml"]
        assert archive.read("002.png") == PNG
        assert archive.getinfo("001.jpg").compress_type == zipfile.ZIP_STORED
        assert "<Series>Übel Blatt II</Series>" in archive.read("ComicInfo.xml").decode()

    assert progress == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert not (tmp_path / "out" / "Chapter 001.cbz.part").exists()


def test_failed_page_leaves_nothing_behind(tmp_path):
    pages = ["https://img/1", "https://img/2"]
    downloader, _ = make_downloader(
        pages, [image_response(JPEG), image_response(b"", status=404)]
    )
    destination = tmp_path / "Chapter 001.cbz"

    with pytest.raises(PageDownloadError) as exc_info:
        downloader.download(URL, destination)

    assert exc_info.value.index == 2
    assert "HTTP 404" in exc_info.value.message
    assert list(tmp_path.iterdir()) == []


def test_html_instead_of_image_is_an_error(tmp_path):
    downloader, _ = make_downloader(
        ["https://img/1"], [image_response(b"<html>", "text/html")]
    )

    with pytest.raises(PageDownloadError, match="expected an image"):
        downloader.download(URL, tmp_path / "c.cbz")


def test_page_network_error_is_wrapped(tmp_path):
    api = Mock()
    api.timeout = 30
    api.get_reader.return_value = content(["https://img/1"])
    api.session.get.side_effect = requests.ConnectionError("offline")

    with pytest.raises(PageDownloadError, match="connection failed"):
        MangaFireDownloader(api=api).download(URL, tmp_path / "c.cbz")


def test_empty_resource(tmp_path):
    downloader, _ = make_downloader([], [])

    with pytest.raises(EmptyResourceError):
        downloader.download(URL, tmp_path / "c.cbz")


def test_folder_format(tmp_path):
    downloader, _ = make_downloader(
        ["https://img/1", "https://img/2"],
        [image_response(JPEG), image_response(JPEG)],
        output_format="folder",
    )
    destination = tmp_path / "Chapter 001"

    downloader.download(URL, destination)

    assert sorted(p.name for p in destination.iterdir()) == [
        "001.jpg",
        "002.jpg",
        "ComicInfo.xml",
    ]


def test_rejects_unknown_format():
    with pytest.raises(ValueError):
        MangaFireDownloader(api=Mock(), output_format="pdf")


def test_comic_info_escapes_text():
    xml = build_comic_info(content(["https://img/1"]), URL)

    assert "<Title>Säbeltanz &amp; &lt;Saber Dance&gt;</Title>" in xml
    assert "<PageCount>1</PageCount>" in xml
    assert "<Volume>" not in xml
