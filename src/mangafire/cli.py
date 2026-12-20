from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

import requests

from mangafire.api import DEFAULT_RETRIES, DEFAULT_TIMEOUT, MangaFireAPI
from mangafire.download_service import (
    DownloadProgress,
    DownloadSummary,
    MangaFireDownloadService,
    NoResourcesFoundError,
)
from mangafire.downloader import (
    GalleryDLArchiveNameError,
    GalleryDLArchiveNotFoundError,
    GalleryDLDownloadError,
    GalleryDLDownloader,
    GalleryDLNotFoundError,
)
from mangafire.errors import APIError, ExitCode, MangaFireError
from mangafire.models import Chapter, Volume
from mangafire.native_downloader import (
    DEFAULT_CONCURRENCY,
    OUTPUT_FORMATS,
    MangaFireDownloader,
)
from mangafire.parser import (
    InvalidMangaFireURLError,
    parse_direct_resource_url,
    normalize_manga_url,
)
from mangafire.requests import (
    DownloadRequest,
    InvalidSelectionError,
    parse_selections,
)
from mangafire.version import __version__


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {value!r}")

    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")

    return number


def _positive_int(value: str) -> int:
    number = _non_negative_int(value)

    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or greater")

    return number


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a number of seconds, got {value!r}")

    if not number > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")

    return number


def build_parser() -> argparse.ArgumentParser:
    """Creates the command-line argument parser."""

    parser = argparse.ArgumentParser(
        prog="mangafire-dl",
        description="Download manga volumes and chapters from MangaFire as CBZ archives.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  mangafire-dl URL --lang pt-br --volumes 1-5\n"
            "  mangafire-dl URL --lang pt-br --volumes 1, 6, 12\n"
            "  mangafire-dl URL --lang en --chapters 1-20\n"
            "  mangafire-dl URL --lang en --chapters 1-5, 10, 12-15\n"
            "  mangafire-dl URL --lang pt-br --volumes 1-5 "
            '--output "D:\\Mangas"\n'
            "  mangafire-dl URL --lang en --chapters 1-50 --dry-run\n"
            "  mangafire-dl URL --lang en --chapters 1-50 --retries 6 --timeout 60\n"
            "  mangafire-dl URL --lang pt-br --list volumes\n"
            "  mangafire-dl URL --lang pt-br --list chapters\n"
            "  mangafire-dl URL --list languages\n"
            "  mangafire-dl URL --lang en --volumes 1-4 --format folder\n"
            "  mangafire-dl VOLUME_URL\n"
            "  mangafire-dl CHAPTER_URL\n"
            "\n"
            "Files that already exist are skipped, so re-running the same\n"
            "command resumes an interrupted download. Use --overwrite to\n"
            "download them again.\n"
            "\n"
            "Exit codes: 0 success, 1 error, 2 invalid arguments, 3 network\n"
            "error, 4 MangaFire changed its site, 5 rate limited, 6 some\n"
            "downloads failed, 130 interrupted."
        ),
    )

    parser.add_argument(
        "url",
        help="MangaFire manga, volume, or chapter URL, or a manga ID.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    parser.add_argument(
        "--lang",
        metavar="LANGUAGE",
        help=("Language of the volumes or chapters. Required when using a manga URL."),
    )

    parser.add_argument(
        "--output",
        type=Path,
        metavar="PATH",
        help=(
            "Output directory. Defaults to the operating system Downloads directory."
        ),
    )

    mode_group = parser.add_mutually_exclusive_group()

    mode_group.add_argument(
        "--list",
        choices=("chapters", "volumes", "languages"),
        metavar="TYPE",
        help=(
            "List available chapters, volumes, or languages without "
            "downloading. Chapters and volumes need --lang."
        ),
    )

    mode_group.add_argument(
        "--volumes",
        metavar="SELECTION",
        help=(
            "Volumes to download. "
            "Accepts numbers, ranges, and lists. "
            "E.g.: 1-5, 8, 12-15."
        ),
    )

    mode_group.add_argument(
        "--chapters",
        metavar="SELECTION",
        help=(
            "Chapters to download. "
            "Accepts numbers, ranges, and lists. "
            "E.g.: 1-5, 8, 12-15."
        ),
    )

    selection_group = parser.add_argument_group("download behavior")

    selection_group.add_argument(
        "--prefer",
        choices=("official", "unofficial"),
        default="official",
        help=(
            "Chapter version to pick when a chapter number has both an "
            "official and an unofficial release (default: official)."
        ),
    )

    selection_group.add_argument(
        "--format",
        dest="output_format",
        choices=OUTPUT_FORMATS,
        default="cbz",
        help="Save each volume/chapter as a CBZ (default), a ZIP, or a folder of images.",
    )

    selection_group.add_argument(
        "--overwrite",
        action="store_true",
        help="Download files again even if they already exist.",
    )

    selection_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be downloaded, and where, without downloading.",
    )

    selection_group.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop at the first failed volume or chapter instead of continuing.",
    )

    network_group = parser.add_argument_group("network")

    network_group.add_argument(
        "--retries",
        type=_non_negative_int,
        default=DEFAULT_RETRIES,
        metavar="N",
        help=(
            "Retries for failed or throttled requests, with increasing "
            f"delays (default: {DEFAULT_RETRIES})."
        ),
    )

    network_group.add_argument(
        "--concurrency",
        type=_positive_int,
        default=DEFAULT_CONCURRENCY,
        metavar="N",
        help=(
            "Page images downloaded in parallel for each volume or chapter "
            f"(default: {DEFAULT_CONCURRENCY}). Use 1 on very poor connections."
        ),
    )

    network_group.add_argument(
        "--backend",
        choices=("native", "gallery-dl"),
        default="native",
        help=(
            "Downloader to use: the built-in one (default) or gallery-dl, "
            "which only supports --format cbz."
        ),
    )

    network_group.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=f"Timeout for each request (default: {DEFAULT_TIMEOUT:g}).",
    )

    output_group = parser.add_argument_group("output")

    output_group.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Only print errors and the final summary.",
    )

    output_group.add_argument(
        "--debug",
        action="store_true",
        help="Print full tracebacks when something goes wrong.",
    )

    return parser


def _resource_label(resource: Volume | Chapter | None) -> str:
    if isinstance(resource, Volume):
        return f"Volume {resource.number:g}"

    if isinstance(resource, Chapter):
        return f"Chapter {resource.number:g}"

    return "Resource"


def describe_error(exc: BaseException) -> str:
    """Returns a one-line explanation of an error, without the hint."""

    if isinstance(exc, GalleryDLDownloadError):
        message = f"gallery-dl exited with code {exc.returncode} for URL: {exc.url}"

        if exc.reason:
            message += f" ({exc.reason})"

        return message

    if isinstance(exc, MangaFireError):
        return exc.message

    return str(exc) or type(exc).__name__


def make_progress_printer(quiet: bool = False):
    """Builds the progress callback used for terminal output."""

    def show_progress(progress: DownloadProgress) -> None:
        position = f"[{progress.index}/{progress.total}]"

        if progress.error is not None:
            print(
                f"{position} ✗ {_resource_label(progress.resource)} failed: "
                f"{describe_error(progress.error)}",
                file=sys.stderr,
            )
            return

        if quiet:
            return

        resource = progress.resource

        if resource is None:
            if not progress.completed:
                print(f"{position} Downloading direct resource...")
            return

        label = _resource_label(resource)

        if progress.skipped:
            print(f"{position} • {label} already downloaded, skipping.")
        elif progress.completed:
            print(f"{position} ✓ {label} completed.")
        else:
            print(f"{position} Downloading {label.lower()}...")

    return show_progress


# Kept for backwards compatibility with code importing it.
show_progress = make_progress_printer()


def show_volume_listing(volumes: list[Volume], language: str) -> None:
    """Displays available volumes and their chapter counts."""

    print(f"Available volumes ({language})")
    print()

    for volume in volumes:
        chapter_label = "chapter" if volume.chapter_count == 1 else "chapters"
        print(f"Volume {volume.number:g} — {volume.chapter_count} {chapter_label}")

    print()
    volume_label = "volume" if len(volumes) == 1 else "volumes"
    print(f"Total: {len(volumes)} {volume_label}")


def show_chapter_listing(chapters: list[Chapter], language: str) -> None:
    """Displays available chapters in four columns."""

    print(f"Available chapters ({language})")
    print()

    columns = 4
    items = [f"{chapter.number:g} [{chapter.type}]" for chapter in chapters]

    column_width = (
        max(
            (len(item) for item in items),
            default=0,
        )
        + 2
    )

    for index in range(0, len(items), columns):
        row = items[index : index + columns]
        print("".join(item.ljust(column_width) for item in row).rstrip())

    print()
    chapter_label = "chapter" if len(chapters) == 1 else "chapters"
    print(f"Total: {len(chapters)} {chapter_label}")


def show_summary(summary: DownloadSummary, skip_existing: bool) -> int:
    """Prints the end-of-run summary and returns the exit code."""

    if summary.dry_run:
        count = len(summary.planned)
        print(f"Dry run: {count} file{'s' if count != 1 else ''} selected.")
        print()

        for item in summary.planned:
            exists = item.destination.exists()
            note = ""

            if exists:
                note = " (exists, would skip)" if skip_existing else " (exists, would overwrite)"

            print(f"  {_resource_label(item.resource)} -> {item.destination}{note}")

        return ExitCode.OK

    print()

    if summary.ok:
        print("All downloads completed successfully.")

        if summary.skipped:
            print(
                f"Downloaded {len(summary.downloaded)}, "
                f"skipped {len(summary.skipped)} already on disk."
            )

        return ExitCode.OK

    print(
        f"Finished with errors: {len(summary.downloaded)} downloaded, "
        f"{len(summary.skipped)} skipped, {len(summary.failed)} failed.",
        file=sys.stderr,
    )

    for failure in summary.failed:
        print(
            f"  ✗ {_resource_label(failure.resource)}: {describe_error(failure.error)}",
            file=sys.stderr,
        )

    print(
        "Run the same command again to retry only the failed items.",
        file=sys.stderr,
    )

    return ExitCode.PARTIAL


def report_error(exc: BaseException, args: argparse.Namespace | None) -> int:
    """Prints an error for the user and returns the exit code to use."""

    debug = bool(args is not None and getattr(args, "debug", False))

    def emit(message: str, hint: str | None = None) -> None:
        print(message, file=sys.stderr)

        if hint:
            print(f"Hint: {hint}", file=sys.stderr)

        if debug:
            traceback.print_exception(exc, file=sys.stderr)

    if isinstance(exc, InvalidSelectionError):
        selection_text = None

        if args is not None:
            selection_text = args.volumes if args.volumes is not None else args.chapters

        emit(
            f"Selection error: Invalid selection: {selection_text}",
            "Use numbers, ranges and lists, such as 1-5, 8, 12-15 (start <= end).",
        )
        return ExitCode.ERROR

    if isinstance(exc, InvalidMangaFireURLError):
        emit(
            "URL error: The provided URL is not a valid MangaFire URL.",
            "Use a URL like https://mangafire.to/title/<id>-<name> or a manga ID.",
        )
        return ExitCode.ERROR

    if isinstance(exc, NoResourcesFoundError):
        language = getattr(exc, "language", None)
        emit(
            "Error: No resources were found for the requested selection.",
            (
                f"Run with --list {exc.mode} --lang {language} to see what is available."
                if language
                else None
            ),
        )
        return ExitCode.ERROR

    if isinstance(exc, GalleryDLNotFoundError):
        emit(
            "Error: Could not find the gallery-dl executable "
            f"'{exc.executable}'. Make sure gallery-dl is installed "
            "and available in PATH."
        )
        return ExitCode.ERROR

    if isinstance(exc, GalleryDLArchiveNotFoundError):
        emit(
            "Download error: gallery-dl completed successfully, "
            "but no CBZ archive was produced."
        )
        return ExitCode.ERROR

    if isinstance(exc, GalleryDLArchiveNameError):
        emit(
            "Download error: Could not determine the resource number "
            "from the CBZ archive produced by gallery-dl."
        )
        return ExitCode.ERROR

    if isinstance(exc, GalleryDLDownloadError):
        emit(f"Download error: {describe_error(exc)}")
        return ExitCode.ERROR

    if isinstance(exc, MangaFireError):
        prefix = "MangaFire error" if isinstance(exc, APIError) else "Error"
        emit(f"{prefix}: {exc.message}", exc.hint)
        return exc.exit_code

    if isinstance(exc, requests.RequestException):
        emit(
            "MangaFire communication error: "
            f"The request to MangaFire could not be completed ({exc})."
        )
        return ExitCode.NETWORK

    emit(
        "Unexpected error: An unexpected error occurred. "
        f"({type(exc).__name__}: {exc})",
        None if debug else "Run again with --debug and include the output in a bug report.",
    )
    return ExitCode.ERROR


def make_page_printer(enabled: bool):
    """Shows "page x/y" on one terminal line while a resource downloads."""

    if not enabled:
        return None

    def show(done: int, total: int) -> None:
        end = "\n" if done == total else ""
        print(f"\r      pages {done}/{total}", end=end, flush=True)

    return show


def build_service(args: argparse.Namespace) -> MangaFireDownloadService:
    """Creates the download service configured from the command line."""

    api = MangaFireAPI(timeout=args.timeout, retries=args.retries)

    if getattr(args, "backend", "native") == "gallery-dl":
        downloader = GalleryDLDownloader(retries=args.retries, timeout=args.timeout)
    else:
        downloader = MangaFireDownloader(
            api=api,
            concurrency=getattr(args, "concurrency", DEFAULT_CONCURRENCY),
            output_format=getattr(args, "output_format", "cbz"),
            page_progress=make_page_printer(
                sys.stdout.isatty() and not getattr(args, "quiet", False)
            ),
        )

    return MangaFireDownloadService(api=api, downloader=downloader)


def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Executes the parsed command."""

    args.url = normalize_manga_url(args.url)
    direct_resource = parse_direct_resource_url(args.url)
    progress = make_progress_printer(quiet=args.quiet)

    if args.backend == "gallery-dl" and args.output_format != "cbz":
        parser.error("--backend gallery-dl only supports --format cbz.")

    if args.list == "languages":
        service = build_service(args)
        languages = service.list_languages(args.url)
        print("Available languages")
        print()

        for language in languages:
            print(language)

        print()
        print(f"Total: {len(languages)} language{'s' if len(languages) != 1 else ''}")
        return ExitCode.OK

    if args.list is not None:
        if args.lang is None:
            parser.error("--lang is required when using --list.")

        service = build_service(args)

        if args.list == "volumes":
            show_volume_listing(
                service.list_volumes(manga_url=args.url, language=args.lang),
                args.lang,
            )
        else:
            show_chapter_listing(
                service.list_chapters(
                    manga_url=args.url,
                    language=args.lang,
                    prefer=args.prefer,
                ),
                args.lang,
            )

        return ExitCode.OK

    if direct_resource is not None:
        if args.lang is not None or args.volumes is not None or args.chapters is not None:
            parser.error(
                "Direct volume/chapter URLs cannot be used with "
                "--lang, --volumes, or --chapters."
            )

        if args.dry_run:
            parser.error("--dry-run is not supported for direct volume/chapter URLs.")

        service = build_service(args)
        summary = service.download_direct(
            args.url,
            progress_callback=progress,
            output_directory=args.output,
            skip_existing=not args.overwrite,
            output_format=args.output_format,
        )

    else:
        if args.lang is None:
            parser.error("--lang is required when using a manga URL.")

        if args.volumes is None and args.chapters is None:
            parser.error(
                "Either --volumes or --chapters is required when using a manga URL."
            )

        mode = "volumes" if args.volumes is not None else "chapters"
        selection_text = args.volumes if args.volumes is not None else args.chapters

        request = DownloadRequest(
            manga_url=args.url,
            language=args.lang,
            mode=mode,
            selections=parse_selections(selection_text),
            prefer=args.prefer,
        )

        service = build_service(args)
        summary = service.download(
            request,
            progress_callback=progress,
            output_directory=args.output,
            skip_existing=not args.overwrite,
            dry_run=args.dry_run,
            fail_fast=args.fail_fast,
            output_format=args.output_format,
        )

    if isinstance(summary, DownloadSummary):
        return show_summary(summary, skip_existing=not args.overwrite)

    print()
    print("All downloads completed successfully.")
    return ExitCode.OK


def main(argv: list[str] | None = None) -> int:
    """Runs the application."""

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return run(args, parser)

    except KeyboardInterrupt:
        print(
            "\nInterrupted. Finished files were kept; run the same command "
            "again to resume.",
            file=sys.stderr,
        )
        return ExitCode.INTERRUPTED

    except Exception as exc:
        return report_error(exc, args)


if __name__ == "__main__":
    raise SystemExit(main())
