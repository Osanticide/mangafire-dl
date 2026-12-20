from pathlib import Path
from unittest.mock import Mock

import pytest

from mangafire.models import Volume
from mangafire.models import Chapter

from mangafire import cli as main
from mangafire.download_service import NoResourcesFoundError
from mangafire.downloader import (
    GalleryDLDownloadError,
    GalleryDLNotFoundError,
)
from mangafire.parser import InvalidMangaFireURLError
from mangafire.version import __version__


def test_version(capsys):
    parser = main.build_parser()

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["--version"])

    assert exc_info.value.code == 0

    captured = capsys.readouterr()

    assert captured.out == f"mangafire-dl {__version__}\n"


def test_help(capsys):
    parser = main.build_parser()

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["--help"])

    assert exc_info.value.code == 0

    captured = capsys.readouterr()

    assert "Download manga volumes and chapters from MangaFire" in captured.out
    assert "--version" in captured.out
    assert "--volumes" in captured.out
    assert "--chapters" in captured.out
    assert "--output" in captured.out
    assert "Examples:" in captured.out


def test_main_downloads_successfully(monkeypatch):
    service = Mock()

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "72-73",
        ],
    )

    result = main.main()

    assert result == 0
    service.download.assert_called_once()

    assert service.download.call_args.kwargs["output_directory"] is None


def test_main_accepts_output_directory(monkeypatch):
    service = Mock()

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "73",
            "--output",
            "D:/Mangas",
        ],
    )

    result = main.main()

    assert result == 0

    assert service.download.call_args.kwargs["output_directory"] == Path("D:/Mangas")


def test_main_handles_invalid_selection(monkeypatch, capsys):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "10-1",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "Selection error:" in captured.err
    assert "Invalid selection: 10-1" in captured.err


def test_main_handles_invalid_url(monkeypatch, capsys):
    service = Mock()

    service.download.side_effect = InvalidMangaFireURLError(
        "A URL não pertence ao MangaFire."
    )

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://example.com/title/027",
            "--lang",
            "pt-br",
            "--volumes",
            "1",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "URL error:" in captured.err
    assert "The provided URL is not a valid MangaFire URL." in captured.err


def test_main_handles_no_resources(monkeypatch, capsys):
    service = Mock()

    service.download.side_effect = NoResourcesFoundError(
        mode="volumes",
        language="pt-br",
        selections=((999, 999),),
    )

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "999",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "Error:" in captured.err
    assert "No resources were found for the requested selection." in captured.err


def test_main_handles_gallery_dl_not_found(monkeypatch, capsys):
    service = Mock()

    service.download.side_effect = GalleryDLNotFoundError(
        executable="gallery-dl",
    )

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "1",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "gallery-dl" in captured.err
    assert "PATH" in captured.err


def test_main_handles_gallery_dl_download_error(monkeypatch, capsys):
    service = Mock()

    service.download.side_effect = GalleryDLDownloadError(
        url="https://mangafire.to/title/027-bleach/volume/144857",
        returncode=1,
    )

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "73",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "Download error:" in captured.err
    assert "gallery-dl exited with code 1" in captured.err


def test_main_handles_unexpected_error(monkeypatch, capsys):
    service = Mock()

    service.download.side_effect = RuntimeError("erro inesperado")

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "https://mangafire.to/title/027-bleach",
            "--lang",
            "pt-br",
            "--volumes",
            "1",
        ],
    )

    result = main.main()

    assert result == 1

    captured = capsys.readouterr()

    assert "Unexpected error:" in captured.err
    assert "An unexpected error occurred." in captured.err


def test_main_accepts_manga_id(monkeypatch):
    service = Mock()

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )

    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--lang",
            "pt-br",
            "--volumes",
            "1",
        ],
    )

    result = main.main()

    assert result == 0
    service.download.assert_called_once()

    request = service.download.call_args.args[0]

    assert request.manga_url == "https://mangafire.to/title/v92q7"
    assert request.language == "pt-br"
    assert request.mode == "volumes"
    assert request.selections == ((1, 1),)


def test_main_accepts_list_chapters_arguments(monkeypatch):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            "chapters",
            "--lang",
            "pt-br",
        ],
    )

    parser = main.build_parser()
    args = parser.parse_args()

    assert args.url == "v92q7"
    assert args.list == "chapters"
    assert args.lang == "pt-br"


def test_main_accepts_list_volumes_arguments(monkeypatch):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            "volumes",
            "--lang",
            "pt-br",
        ],
    )

    parser = main.build_parser()
    args = parser.parse_args()

    assert args.url == "v92q7"
    assert args.list == "volumes"
    assert args.lang == "pt-br"


import pytest


@pytest.mark.parametrize(
    "list_type, download_option, selection",
    [
        ("chapters", "--chapters", "1-10"),
        ("volumes", "--volumes", "1-5"),
        ("chapters", "--volumes", "1-5"),
        ("volumes", "--chapters", "1-10"),
    ],
)
def test_list_cannot_be_combined_with_download_selection(
    monkeypatch,
    list_type,
    download_option,
    selection,
):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            list_type,
            "--lang",
            "pt-br",
            download_option,
            selection,
        ],
    )

    parser = main.build_parser()

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args()

    assert exc_info.value.code == 2


@pytest.mark.parametrize("list_type", ["chapters", "volumes"])
def test_list_requires_language(monkeypatch, list_type):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            list_type,
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        main.main()

    assert exc_info.value.code == 2


@pytest.mark.parametrize(
    "list_type",
    ["chapters", "volumes"],
)
def test_list_with_language_does_not_require_download_selection(
    monkeypatch,
    list_type,
):
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            list_type,
            "--lang",
            "pt-br",
        ],
    )

    parser = main.build_parser()
    args = parser.parse_args()

    assert args.list == list_type
    assert args.lang == "pt-br"
    assert args.chapters is None
    assert args.volumes is None


def test_main_lists_volumes(monkeypatch, capsys):
    service = Mock()
    service.list_volumes.return_value = [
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
    ]

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            "volumes",
            "--lang",
            "pt-br",
        ],
    )

    result = main.main()

    assert result == 0
    service.list_volumes.assert_called_once_with(
        manga_url="https://mangafire.to/title/v92q7",
        language="pt-br",
    )
    service.download.assert_not_called()
    service.download_direct.assert_not_called()


def test_main_formats_volume_listing(monkeypatch, capsys):
    service = Mock()
    service.list_volumes.return_value = [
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
    ]

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            "volumes",
            "--lang",
            "pt-br",
        ],
    )

    result = main.main()
    output = capsys.readouterr().out

    assert result == 0
    assert "Available volumes (pt-br)" in output
    assert "Volume 1" in output
    assert "10 chapters" in output
    assert "Volume 2" in output
    assert "9 chapters" in output
    assert "Total: 2 volumes" in output

    service.list_volumes.assert_called_once_with(
        manga_url="https://mangafire.to/title/v92q7",
        language="pt-br",
    )
    service.download.assert_not_called()
    service.download_direct.assert_not_called()


def test_main_formats_chapter_listing(monkeypatch, capsys):
    service = Mock()
    service.list_chapters.return_value = [
        Chapter(
            id=201,
            number=1,
            name="Chapter 1",
            language="pt-br",
            type="official",
        ),
        Chapter(
            id=202,
            number=2,
            name="Chapter 2",
            language="pt-br",
            type="unofficial",
        ),
        Chapter(
            id=203,
            number=636.5,
            name="Special Chapter",
            language="pt-br",
            type="official",
        ),
    ]

    monkeypatch.setattr(
        main,
        "MangaFireDownloadService",
        lambda **_: service,
    )
    monkeypatch.setattr(
        main.sys,
        "argv",
        [
            "mangafire-dl",
            "v92q7",
            "--list",
            "chapters",
            "--lang",
            "pt-br",
        ],
    )

    result = main.main()
    output = capsys.readouterr().out

    assert result == 0
    assert "Available chapters (pt-br)" in output
    assert "1 [official]" in output
    assert "2 [unofficial]" in output
    assert "636.5 [official]" in output
    assert "Total: 3 chapters" in output

    service.list_chapters.assert_called_once_with(
        manga_url="https://mangafire.to/title/v92q7",
        language="pt-br",
        prefer="official",
    )
    service.download.assert_not_called()
    service.download_direct.assert_not_called()


from mangafire.download_service import (
    DownloadFailure,
    DownloadSummary,
    PlannedDownload,
)
from mangafire.errors import ExitCode, SiteChangedError


BLEACH = "https://mangafire.to/title/027-bleach"


def _volume(number):
    return Volume(
        id=100 + number,
        number=number,
        name=f"Volume {number}",
        language="en",
        chapter_count=1,
    )


def _planned(tmp_path, number):
    return PlannedDownload(
        resource=_volume(number),
        url=f"{BLEACH}/volume/{100 + number}",
        destination=tmp_path / f"Bleach - Volume {number:02d}.cbz",
    )


def _patch_service(monkeypatch, service):
    monkeypatch.setattr(main, "MangaFireDownloadService", lambda **_: service)


def test_main_forwards_new_download_options(monkeypatch):
    service = Mock()
    _patch_service(monkeypatch, service)

    result = main.main(
        [
            BLEACH,
            "--lang",
            "en",
            "--chapters",
            "1-3",
            "--prefer",
            "unofficial",
            "--overwrite",
            "--fail-fast",
        ]
    )

    assert result == ExitCode.OK
    kwargs = service.download.call_args.kwargs
    assert kwargs["skip_existing"] is False
    assert kwargs["fail_fast"] is True
    assert kwargs["dry_run"] is False
    assert service.download.call_args.args[0].prefer == "unofficial"


def test_build_service_applies_network_options(monkeypatch):
    created = {}
    monkeypatch.setattr(
        main, "MangaFireAPI", lambda **kwargs: created.setdefault("api", kwargs)
    )
    monkeypatch.setattr(
        main,
        "GalleryDLDownloader",
        lambda **kwargs: created.setdefault("downloader", kwargs),
    )
    monkeypatch.setattr(main, "MangaFireDownloadService", lambda **kwargs: kwargs)

    args = main.build_parser().parse_args(
        [BLEACH, "--retries", "7", "--timeout", "45", "--backend", "gallery-dl"]
    )
    main.build_service(args)

    assert created["api"] == {"timeout": 45.0, "retries": 7}
    assert created["downloader"] == {"retries": 7, "timeout": 45.0}


def test_build_service_uses_native_downloader_by_default(monkeypatch):
    created = {}
    monkeypatch.setattr(
        main,
        "MangaFireDownloader",
        lambda **kwargs: created.setdefault("downloader", kwargs),
    )
    monkeypatch.setattr(main, "MangaFireDownloadService", lambda **kwargs: kwargs)

    args = main.build_parser().parse_args(
        [BLEACH, "--concurrency", "2", "--format", "folder", "-q"]
    )
    service = main.build_service(args)

    assert created["downloader"]["concurrency"] == 2
    assert created["downloader"]["output_format"] == "folder"
    assert created["downloader"]["page_progress"] is None
    assert service["api"] is created["downloader"]["api"]


def test_gallery_dl_backend_rejects_other_formats():
    with pytest.raises(SystemExit) as exc_info:
        main.main([BLEACH, "--lang", "en", "--volumes", "1", "--backend", "gallery-dl", "--format", "zip"])

    assert exc_info.value.code == 2


def test_list_languages(monkeypatch, capsys):
    service = Mock()
    service.list_languages.return_value = ("en", "pt-br")
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--list", "languages"])

    out = capsys.readouterr().out
    assert result == ExitCode.OK
    assert "en\npt-br\n" in out
    assert "Total: 2 languages" in out


@pytest.mark.parametrize(
    "option, value",
    [("--retries", "-1"), ("--retries", "many"), ("--timeout", "0")],
)
def test_invalid_network_options_are_rejected(option, value):
    with pytest.raises(SystemExit) as exc_info:
        main.build_parser().parse_args([BLEACH, option, value])

    assert exc_info.value.code == 2


def test_partial_failure_lists_failed_items_and_exits_6(monkeypatch, tmp_path, capsys):
    service = Mock()
    service.download.return_value = DownloadSummary(
        planned=[_planned(tmp_path, 1), _planned(tmp_path, 2)],
        downloaded=[_planned(tmp_path, 1)],
        failed=[
            DownloadFailure(
                resource=_volume(2),
                url=f"{BLEACH}/volume/102",
                error=GalleryDLDownloadError(url=f"{BLEACH}/volume/102", returncode=4),
            )
        ],
    )
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--lang", "en", "--volumes", "1-2"])

    err = capsys.readouterr().err
    assert result == ExitCode.PARTIAL
    assert "1 downloaded, 0 skipped, 1 failed" in err
    assert "Volume 2: gallery-dl exited with code 4" in err
    assert "HTTP error" in err
    assert "run the same command again" in err.lower()


def test_dry_run_prints_plan(monkeypatch, tmp_path, capsys):
    existing = _planned(tmp_path, 2)
    existing.destination.write_bytes(b"x")
    service = Mock()
    service.download.return_value = DownloadSummary(
        planned=[_planned(tmp_path, 1), existing],
        dry_run=True,
    )
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--lang", "en", "--volumes", "1-2", "--dry-run"])

    out = capsys.readouterr().out
    assert result == ExitCode.OK
    assert service.download.call_args.kwargs["dry_run"] is True
    assert "Dry run: 2 files selected." in out
    assert "Volume 1 -> " in out
    assert "(exists, would skip)" in out


def test_successful_run_mentions_skipped_files(monkeypatch, tmp_path, capsys):
    service = Mock()
    service.download.return_value = DownloadSummary(
        planned=[_planned(tmp_path, 1), _planned(tmp_path, 2)],
        downloaded=[_planned(tmp_path, 1)],
        skipped=[_planned(tmp_path, 2)],
    )
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--lang", "en", "--volumes", "1-2"])

    out = capsys.readouterr().out
    assert result == ExitCode.OK
    assert "All downloads completed successfully." in out
    assert "Downloaded 1, skipped 1 already on disk." in out


def test_site_change_shows_cause_hint_and_exit_code(monkeypatch, capsys):
    service = Mock()
    service.list_volumes.side_effect = SiteChangedError(
        "https://mangafire.to/api/titles/60vx9/volumes",
        404,
        "The route api/titles/60vx9/volumes could not be found.",
    )
    _patch_service(monkeypatch, service)

    result = main.main(
        [
            "https://mangafire.to/title/60vx9-ubel-blatt-ii-shiseru-ou-no-kishidan",
            "--lang",
            "en",
            "--list",
            "volumes",
        ]
    )

    err = capsys.readouterr().err
    assert result == ExitCode.SITE_CHANGED
    assert "HTTP 404" in err
    assert "could not be found" in err
    assert "Hint:" in err and "changed" in err
    assert "Traceback" not in err


def test_debug_prints_traceback(monkeypatch, capsys):
    service = Mock()
    service.download.side_effect = RuntimeError("boom")
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--lang", "en", "--volumes", "1", "--debug"])

    err = capsys.readouterr().err
    assert result == ExitCode.ERROR
    assert "Traceback" in err
    assert "RuntimeError: boom" in err


def test_keyboard_interrupt_exits_cleanly(monkeypatch, capsys):
    service = Mock()
    service.download.side_effect = KeyboardInterrupt
    _patch_service(monkeypatch, service)

    result = main.main([BLEACH, "--lang", "en", "--volumes", "1"])

    assert result == ExitCode.INTERRUPTED
    assert "Interrupted" in capsys.readouterr().err


def test_quiet_hides_progress_but_not_failures(capsys):
    from mangafire.download_service import DownloadProgress

    show = main.make_progress_printer(quiet=True)
    show(DownloadProgress(1, 2, _volume(1), "u", completed=False))
    show(DownloadProgress(1, 2, _volume(1), "u", completed=True))
    show(DownloadProgress(2, 2, _volume(2), "u", completed=False, error=OSError("disk full")))

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Volume 2 failed: disk full" in captured.err


def test_dry_run_rejected_for_direct_urls():
    with pytest.raises(SystemExit) as exc_info:
        main.main([f"{BLEACH}/volume/144857", "--dry-run"])

    assert exc_info.value.code == 2
