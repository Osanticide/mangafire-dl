"""Downloads chapters and volumes directly from MangaFire's v2 API.

This replaces gallery-dl for MangaFire: it asks the reader endpoint for the
page list, fetches the images and packs them itself. Nothing is written to
the final path until every page has arrived, so an interrupted run never
leaves an incomplete archive that looks finished.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import requests

from .api import MangaFireAPI
from .errors import MangaFireError
from .models import Page, ReaderContent
from .parser import parse_direct_resource_url


OUTPUT_FORMATS = ("cbz", "zip", "folder")
DEFAULT_CONCURRENCY = 4

PageProgress = Callable[[int, int], None]

_IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}

_MAGIC = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF8", ".gif"),
)


class EmptyResourceError(MangaFireError):
    """MangaFire returned no pages for a chapter or volume."""

    hint = "The chapter or volume may have been removed. Try another version."

    def __init__(self, url: str) -> None:
        self.url = url
        super().__init__(f"MangaFire returned no pages for URL: {url}")


class PageDownloadError(MangaFireError):
    """One page image could not be downloaded."""

    hint = "Run the same command again to retry; finished files are kept."

    def __init__(self, index: int, total: int, url: str, reason: str) -> None:
        self.index = index
        self.total = total
        self.url = url
        self.reason = reason
        super().__init__(f"Page {index} of {total} failed ({reason}): {url}")


def _image_extension(content: bytes, content_type: str | None, url: str) -> str:
    for signature, extension in _MAGIC:
        if content.startswith(signature):
            return extension

    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"

    if content_type:
        extension = _IMAGE_EXTENSIONS.get(content_type.split(";")[0].strip().lower())

        if extension:
            return extension

    suffix = PurePosixPath(urlsplit(url).path).suffix.lower()

    return suffix if suffix in _IMAGE_EXTENSIONS.values() else ".jpg"


def build_comic_info(content: ReaderContent, source_url: str) -> str:
    """Builds a ComicInfo.xml document for comic readers."""

    fields = [
        ("Series", content.manga_title),
        ("Number", f"{content.number:g}"),
        ("Title", content.name or ""),
        ("LanguageISO", content.language),
        ("PageCount", str(len(content.pages))),
        ("Web", source_url),
    ]

    if content.kind == "volume":
        fields.insert(2, ("Volume", f"{content.number:g}"))

    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<ComicInfo>"]
    lines += [f"  <{tag}>{escape(value)}</{tag}>" for tag, value in fields if value]
    lines.append("</ComicInfo>")

    return "\n".join(lines) + "\n"


class MangaFireDownloader:
    """Downloads a chapter or volume URL into a CBZ, ZIP or folder."""

    def __init__(
        self,
        api: MangaFireAPI | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        output_format: str = "cbz",
        page_progress: PageProgress | None = None,
    ) -> None:
        if output_format not in OUTPUT_FORMATS:
            raise ValueError(f"Unsupported output format: {output_format}")

        self.api = api or MangaFireAPI()
        self.concurrency = max(1, concurrency)
        self.output_format = output_format
        self.page_progress = page_progress

    def download(self, url: str, destination: str | Path) -> Path:
        """Downloads ``url`` and saves it at ``destination``."""

        resource = parse_direct_resource_url(url)

        if resource is None:
            raise ValueError(f"Not a chapter or volume URL: {url}")

        content = self.api.get_reader(resource.resource_type, resource.resource_id)

        if not content.pages:
            raise EmptyResourceError(url)

        images = self._fetch_pages(content.pages)
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)

        if self.output_format == "folder":
            self._write_folder(destination, images, content, url)
        else:
            self._write_archive(destination, images, content, url)

        return destination

    def _fetch_page(self, index: int, total: int, page: Page) -> tuple[bytes, str]:
        try:
            response = self.api.session.get(page.url, timeout=self.api.timeout)
        except requests.Timeout as exc:
            raise PageDownloadError(index, total, page.url, "timed out") from exc
        except requests.RequestException as exc:
            raise PageDownloadError(index, total, page.url, "connection failed") from exc

        if not response.ok:
            raise PageDownloadError(index, total, page.url, f"HTTP {response.status_code}")

        body = response.content
        content_type = response.headers.get("Content-Type")

        if not body:
            raise PageDownloadError(index, total, page.url, "empty response")

        if content_type and content_type.lower().startswith(("text/", "application/json")):
            raise PageDownloadError(
                index, total, page.url, f"expected an image, got {content_type}"
            )

        return body, _image_extension(body, content_type, page.url)

    def _fetch_pages(self, pages: tuple[Page, ...]) -> list[tuple[bytes, str]]:
        total = len(pages)
        results: list[tuple[bytes, str] | None] = [None] * total
        done = 0

        if self.page_progress:
            self.page_progress(0, total)

        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            futures = {
                pool.submit(self._fetch_page, index, total, page): index - 1
                for index, page in enumerate(pages, start=1)
            }

            try:
                for future in futures:
                    results[futures[future]] = future.result()
                    done += 1

                    if self.page_progress:
                        self.page_progress(done, total)
            except BaseException:
                for future in futures:
                    future.cancel()
                raise

        return [item for item in results if item is not None]

    @staticmethod
    def _entries(images: list[tuple[bytes, str]]):
        width = max(3, len(str(len(images))))

        for number, (body, extension) in enumerate(images, start=1):
            yield f"{number:0{width}d}{extension}", body

    def _write_archive(
        self,
        destination: Path,
        images: list[tuple[bytes, str]],
        content: ReaderContent,
        url: str,
    ) -> None:
        partial = destination.with_name(destination.name + ".part")

        try:
            # Images are already compressed: store them as-is.
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED) as archive:
                for name, body in self._entries(images):
                    archive.writestr(name, body)

                archive.writestr(
                    "ComicInfo.xml",
                    build_comic_info(content, url),
                    compress_type=zipfile.ZIP_DEFLATED,
                )

            os.replace(partial, destination)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    def _write_folder(
        self,
        destination: Path,
        images: list[tuple[bytes, str]],
        content: ReaderContent,
        url: str,
    ) -> None:
        partial = destination.with_name(destination.name + ".part")
        shutil.rmtree(partial, ignore_errors=True)

        try:
            partial.mkdir(parents=True)

            for name, body in self._entries(images):
                (partial / name).write_bytes(body)

            (partial / "ComicInfo.xml").write_text(
                build_comic_info(content, url), encoding="utf-8"
            )

            if destination.exists():
                shutil.rmtree(destination)

            os.replace(partial, destination)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            raise


__all__ = [
    "DEFAULT_CONCURRENCY",
    "EmptyResourceError",
    "MangaFireDownloader",
    "OUTPUT_FORMATS",
    "PageDownloadError",
    "build_comic_info",
]
