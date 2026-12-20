from unittest.mock import Mock

import pytest

from mangafire.download_service import (
    DownloadProgress,
    MangaFireDownloadService,
)

from mangafire.models import Chapter, Manga, Volume
from mangafire.downloader import GalleryDLDownloadError, GalleryDLNotFoundError
from mangafire.errors import SiteChangedError
from mangafire.requests import DownloadRequest


class FakeAPI:
    """Offline stand-in for MangaFireAPI: these tests must never hit the network."""

    def get_manga(self, manga_id):
        return Manga(id=manga_id, title="Bleach")


class FakeResolver:
    def resolve_request(self, request):
        return [
            Volume(
                id=101,
                number=1,
                name="Volume 1",
                language="pt-br",
                chapter_count=10,
            ),
            Volume(
                id=102,
                number=2,
                name="Volume 2",
                language="pt-br",
                chapter_count=9,
            ),
            Volume(
                id=103,
                number=3,
                name="Volume 3",
                language="pt-br",
                chapter_count=8,
            ),
        ]


class FakeChapterResolver:
    def resolve_request(self, request):
        return [
            Chapter(
                id=201,
                number=1,
                name="Chapter 1",
                language="pt-br",
                type="unofficial",
            ),
            Chapter(
                id=202,
                number=2,
                name="Chapter 2",
                language="pt-br",
                type="unofficial",
            ),
        ]


def test_downloads_resources_sequentially(tmp_path):
    resolver = FakeResolver()
    downloader = Mock()

    service = MangaFireDownloadService(
        resolver=resolver,
        downloader=downloader,
        api=FakeAPI(),
    )

    request = DownloadRequest(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
        mode="volumes",
        selections=((1, 3),),
    )

    service.download(
        request,
        output_directory=tmp_path,
    )

    assert downloader.download.call_count == 3

    assert [call.args[0] for call in downloader.download.call_args_list] == [
        "https://mangafire.to/title/027-bleach/volume/101",
        "https://mangafire.to/title/027-bleach/volume/102",
        "https://mangafire.to/title/027-bleach/volume/103",
    ]

    assert [call.args[1] for call in downloader.download.call_args_list] == [
        tmp_path / "Bleach/volumes/Bleach - Volume 01.cbz",
        tmp_path / "Bleach/volumes/Bleach - Volume 02.cbz",
        tmp_path / "Bleach/volumes/Bleach - Volume 03.cbz",
    ]


def test_downloads_chapters_sequentially(tmp_path):
    resolver = FakeChapterResolver()
    downloader = Mock()

    service = MangaFireDownloadService(
        resolver=resolver,
        downloader=downloader,
        api=FakeAPI(),
    )

    request = DownloadRequest(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
        mode="chapters",
        selections=((1, 2),),
    )

    service.download(
        request,
        output_directory=tmp_path,
    )

    assert downloader.download.call_count == 2

    assert [call.args[0] for call in downloader.download.call_args_list] == [
        "https://mangafire.to/title/027-bleach/chapter/201",
        "https://mangafire.to/title/027-bleach/chapter/202",
    ]

    assert [call.args[1] for call in downloader.download.call_args_list] == [
        tmp_path / "Bleach/chapters/Bleach - Chapter 001.cbz",
        tmp_path / "Bleach/chapters/Bleach - Chapter 002.cbz",
    ]


def test_download_stops_when_downloader_fails_with_fail_fast(tmp_path):
    resolver = FakeResolver()
    downloader = Mock()

    downloader.download.side_effect = [
        None,
        GalleryDLDownloadError(
            url="https://mangafire.to/title/027-bleach/volume/102",
            returncode=1,
        ),
    ]

    service = MangaFireDownloadService(
        resolver=resolver,
        downloader=downloader,
        api=FakeAPI(),
    )

    request = DownloadRequest(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
        mode="volumes",
        selections=((1, 3),),
    )

    with pytest.raises(GalleryDLDownloadError):
        service.download(
            request,
            output_directory=tmp_path,
            fail_fast=True,
        )

    assert downloader.download.call_count == 2


def test_download_reports_progress(tmp_path):
    resolver = FakeResolver()
    downloader = Mock()
    progress_callback = Mock()

    service = MangaFireDownloadService(
        resolver=resolver,
        downloader=downloader,
        api=FakeAPI(),
    )

    request = DownloadRequest(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
        mode="volumes",
        selections=((1, 3),),
    )

    service.download(
        request,
        progress_callback=progress_callback,
        output_directory=tmp_path,
    )

    assert progress_callback.call_count == 6

    progress = [call.args[0] for call in progress_callback.call_args_list]

    assert all(isinstance(item, DownloadProgress) for item in progress)

    assert [(item.index, item.total, item.completed) for item in progress] == [
        (1, 3, False),
        (1, 3, True),
        (2, 3, False),
        (2, 3, True),
        (3, 3, False),
        (3, 3, True),
    ]

    assert [item.resource.number for item in progress] == [
        1,
        1,
        2,
        2,
        3,
        3,
    ]


def test_download_uses_api_title_for_output_path(tmp_path):
    resolver = FakeResolver()
    downloader = Mock()
    api = Mock()

    api.get_manga.return_value = Manga(
        id="v92q7",
        title="Kagurabachi",
    )

    service = MangaFireDownloadService(
        resolver=resolver,
        downloader=downloader,
        api=api,
    )

    request = DownloadRequest(
        manga_url="https://mangafire.to/title/v92q7-kagurabachii",
        language="pt-br",
        mode="volumes",
        selections=((1, 1),),
    )

    service.download(
        request,
        output_directory=tmp_path,
    )

    assert downloader.download.call_args_list[0].args[1] == (
        tmp_path / "Kagurabachi" / "volumes" / "Kagurabachi - Volume 01.cbz"
    )

    api.get_manga.assert_called_once_with("v92q7")


def test_list_volumes_delegates_to_resolver():
    resolver = Mock()
    expected_volumes = [
        Volume(
            id=101,
            number=1,
            name="Volume 1",
            language="pt-br",
            chapter_count=10,
        ),
    ]
    resolver.list_volumes.return_value = expected_volumes

    service = MangaFireDownloadService(resolver=resolver)

    volumes = service.list_volumes(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
    )

    assert volumes == expected_volumes
    resolver.list_volumes.assert_called_once_with(
        manga_id="027",
        language="pt-br",
    )


def test_list_chapters_delegates_to_resolver():
    resolver = Mock()
    expected_chapters = [
        Chapter(
            id=201,
            number=1,
            name="Chapter 1",
            language="en",
            type="official",
        ),
    ]
    resolver.list_chapters.return_value = expected_chapters

    service = MangaFireDownloadService(resolver=resolver)

    chapters = service.list_chapters(
        manga_url="https://mangafire.to/title/027-bleach",
        language="en",
    )

    assert chapters == expected_chapters
    resolver.list_chapters.assert_called_once_with(
        manga_id="027",
        language="en",
        prefer="official",
    )


def _volume_request():
    return DownloadRequest(
        manga_url="https://mangafire.to/title/027-bleach",
        language="pt-br",
        mode="volumes",
        selections=((1, 3),),
    )


def _service(downloader):
    return MangaFireDownloadService(
        resolver=FakeResolver(),
        downloader=downloader,
        api=FakeAPI(),
    )


def test_download_continues_after_a_failure_and_reports_it(tmp_path):
    downloader = Mock()
    error = GalleryDLDownloadError(
        url="https://mangafire.to/title/027-bleach/volume/102",
        returncode=4,
    )
    downloader.download.side_effect = [None, error, None]
    progress_callback = Mock()

    summary = _service(downloader).download(
        _volume_request(),
        progress_callback=progress_callback,
        output_directory=tmp_path,
    )

    assert downloader.download.call_count == 3
    assert not summary.ok
    assert [item.resource.number for item in summary.downloaded] == [1, 3]
    assert len(summary.failed) == 1
    assert summary.failed[0].resource.number == 2
    assert summary.failed[0].error is error

    events = [call.args[0] for call in progress_callback.call_args_list]
    assert [event.error for event in events if event.error is not None] == [error]


@pytest.mark.parametrize(
    "error",
    [
        SiteChangedError("https://mangafire.to/api/x", 404, "route missing"),
        GalleryDLNotFoundError(),
    ],
)
def test_download_stops_on_errors_that_would_affect_every_item(tmp_path, error):
    downloader = Mock()
    downloader.download.side_effect = error

    with pytest.raises(type(error)):
        _service(downloader).download(_volume_request(), output_directory=tmp_path)

    assert downloader.download.call_count == 1


def test_download_skips_files_that_already_exist(tmp_path):
    existing = tmp_path / "Bleach/volumes/Bleach - Volume 02.cbz"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"already here")
    downloader = Mock()
    progress_callback = Mock()

    summary = _service(downloader).download(
        _volume_request(),
        progress_callback=progress_callback,
        output_directory=tmp_path,
    )

    assert [call.args[1] for call in downloader.download.call_args_list] == [
        tmp_path / "Bleach/volumes/Bleach - Volume 01.cbz",
        tmp_path / "Bleach/volumes/Bleach - Volume 03.cbz",
    ]
    assert [item.destination for item in summary.skipped] == [existing]
    assert summary.ok

    skipped_events = [
        call.args[0]
        for call in progress_callback.call_args_list
        if call.args[0].skipped
    ]
    assert [(event.index, event.completed) for event in skipped_events] == [(2, True)]


def test_download_overwrites_existing_files_when_asked(tmp_path):
    existing = tmp_path / "Bleach/volumes/Bleach - Volume 02.cbz"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"old")
    downloader = Mock()

    summary = _service(downloader).download(
        _volume_request(),
        output_directory=tmp_path,
        skip_existing=False,
    )

    assert downloader.download.call_count == 3
    assert summary.skipped == []


def test_dry_run_plans_without_downloading(tmp_path):
    downloader = Mock()

    summary = _service(downloader).download(
        _volume_request(),
        output_directory=tmp_path,
        dry_run=True,
    )

    downloader.download.assert_not_called()
    assert summary.dry_run
    assert [item.url for item in summary.planned] == [
        "https://mangafire.to/title/027-bleach/volume/101",
        "https://mangafire.to/title/027-bleach/volume/102",
        "https://mangafire.to/title/027-bleach/volume/103",
    ]
    assert summary.planned[0].destination == (
        tmp_path / "Bleach/volumes/Bleach - Volume 01.cbz"
    )


from mangafire.models import Page, ReaderContent


def _reader(kind="chapter", number=2.5):
    return ReaderContent(
        kind=kind,
        id="k3ek51e",
        number=number,
        name="Abfahrt",
        language="en",
        manga_title="Übel Blatt II",
        pages=(Page("https://img/1"),),
    )


def test_download_direct_uses_reader_metadata_for_the_file_name(tmp_path):
    api = Mock()
    api.get_reader.return_value = _reader()
    downloader = Mock()
    service = MangaFireDownloadService(resolver=Mock(), downloader=downloader, api=api)
    url = "https://mangafire.to/title/60vx9-ubel-blatt/chapter/k3ek51e"

    summary = service.download_direct(url, output_directory=tmp_path)

    api.get_reader.assert_called_once_with("chapter", "k3ek51e")
    expected = tmp_path / "Übel Blatt II/chapters/Übel Blatt II - Chapter 2.5.cbz"
    downloader.download.assert_called_once_with(url, expected)
    assert [item.destination for item in summary.downloaded] == [expected]


def test_download_direct_skips_existing_file(tmp_path):
    api = Mock()
    api.get_reader.return_value = _reader("volume", 1)
    downloader = Mock()
    service = MangaFireDownloadService(resolver=Mock(), downloader=downloader, api=api)
    existing = tmp_path / "Übel Blatt II/volumes/Übel Blatt II - Volume 01.cbz"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"x")

    summary = service.download_direct(
        "https://mangafire.to/title/60vx9/volume/rnzyo", output_directory=tmp_path
    )

    downloader.download.assert_not_called()
    assert [item.destination for item in summary.skipped] == [existing]


@pytest.mark.parametrize(
    "output_format, name",
    [("zip", "Bleach - Volume 01.zip"), ("folder", "Bleach - Volume 01")],
)
def test_plan_applies_output_format(tmp_path, output_format, name):
    summary = _service(Mock()).download(
        _volume_request(),
        output_directory=tmp_path,
        dry_run=True,
        output_format=output_format,
    )

    assert summary.planned[0].destination == tmp_path / "Bleach/volumes" / name


def test_list_languages():
    api = Mock()
    api.get_manga.return_value = Manga(id="60vx9", title="x", languages=("en",))
    service = MangaFireDownloadService(resolver=Mock(), downloader=Mock(), api=api)

    assert service.list_languages("https://mangafire.to/title/60vx9-x") == ("en",)
    api.get_manga.assert_called_once_with("60vx9")
