from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .api import MangaFireAPI
from .downloader import GalleryDLDownloader, GalleryDLNotFoundError
from .native_downloader import MangaFireDownloader
from .errors import RateLimitedError, SiteChangedError
from .models import Chapter, Volume
from .output import (
    build_output_path,
    resolve_output_directory,
)
from .parser import (
    parse_direct_resource_url,
    parse_manga_id,
)
from .requests import DEFAULT_PREFERENCE, DownloadRequest
from .resolver import MangaFireResolver
from .urls import build_chapter_url, build_volume_url


Resource = Volume | Chapter

# Errors that would make every remaining item fail the same way. When one
# of these happens, the batch stops instead of retrying item after item.
FATAL_BATCH_ERRORS: tuple[type[BaseException], ...] = (
    SiteChangedError,  # Includes TokenError and UnexpectedResponseError.
    RateLimitedError,
    GalleryDLNotFoundError,
)


def apply_output_format(path: Path, output_format: str) -> Path:
    """Adjusts a ``.cbz`` destination for the chosen output format."""

    if output_format == "folder":
        return path.with_suffix("")

    return path.with_suffix(f".{output_format}")


class NoResourcesFoundError(RuntimeError):
    """Indica que nenhuma correspondência foi encontrada para a solicitação."""

    def __init__(
        self,
        mode: str,
        language: str,
        selections: tuple[tuple[float, float], ...],
    ) -> None:
        self.mode = mode
        self.language = language
        self.selections = selections

        super().__init__(
            "Nenhum recurso foi encontrado para a seleção informada "
            f"(modo: {mode}, idioma: {language})."
        )


@dataclass(frozen=True)
class DownloadProgress:
    """Representa o progresso de um recurso durante o download.

    A resource produces a start event (``completed=False``) followed by
    either a completion event (``completed=True``) or a failure event
    (``error`` set). Resources already on disk produce a single event with
    ``completed=True`` and ``skipped=True``.
    """

    index: int
    total: int
    resource: Resource | None
    url: str
    completed: bool
    skipped: bool = False
    error: BaseException | None = None


ProgressCallback = Callable[[DownloadProgress], None]


@dataclass(frozen=True)
class PlannedDownload:
    """A resource a download would fetch, and where it would be saved."""

    resource: Resource
    url: str
    destination: Path


@dataclass(frozen=True)
class DownloadFailure:
    """A resource that could not be downloaded, and why."""

    resource: Resource | None
    url: str
    error: BaseException


@dataclass
class DownloadSummary:
    """The outcome of a download run."""

    planned: list[PlannedDownload] = field(default_factory=list)
    downloaded: list[PlannedDownload] = field(default_factory=list)
    skipped: list[PlannedDownload] = field(default_factory=list)
    failed: list[DownloadFailure] = field(default_factory=list)
    dry_run: bool = False

    @property
    def ok(self) -> bool:
        return not self.failed


class MangaFireDownloadService:
    """Coordena a resolução e o download de recursos do MangaFire."""

    def __init__(
        self,
        resolver: MangaFireResolver | None = None,
        downloader: MangaFireDownloader | GalleryDLDownloader | None = None,
        api: MangaFireAPI | None = None,
    ) -> None:
        self.api = api or MangaFireAPI()
        # Share one API client (one HTTP session, one retry policy).
        self.resolver = resolver or MangaFireResolver(self.api)
        self.downloader = downloader or MangaFireDownloader(self.api)

    def list_languages(self, manga_url: str) -> tuple[str, ...]:
        """Lists the languages MangaFire has for a manga."""

        return self.api.get_manga(parse_manga_id(manga_url)).languages

    def list_volumes(
        self,
        manga_url: str,
        language: str,
    ) -> list[Volume]:
        """Lists all volumes available for a manga in the requested language."""

        manga_id = parse_manga_id(manga_url)

        return self.resolver.list_volumes(
            manga_id=manga_id,
            language=language,
        )

    def list_chapters(
        self,
        manga_url: str,
        language: str,
        prefer: str = DEFAULT_PREFERENCE,
    ) -> list[Chapter]:
        """Lists all chapters available for a manga in the requested language."""

        manga_id = parse_manga_id(manga_url)

        return self.resolver.list_chapters(
            manga_id=manga_id,
            language=language,
            prefer=prefer,
        )

    def plan(
        self,
        request: DownloadRequest,
        output_directory: str | Path | None = None,
        output_format: str = "cbz",
    ) -> list[PlannedDownload]:
        """Resolves a request into the list of files it would produce."""

        manga_id = parse_manga_id(request.manga_url)
        manga = self.api.get_manga(manga_id)

        resources = self.resolver.resolve_request(request)

        if not resources:
            raise NoResourcesFoundError(
                mode=request.mode,
                language=request.language,
                selections=request.selections,
            )

        output_root = resolve_output_directory(output_directory)

        return [
            PlannedDownload(
                resource=resource,
                url=self._build_url(request.manga_url, resource),
                destination=apply_output_format(
                    build_output_path(
                        output_directory=output_root,
                        manga_url=request.manga_url,
                        resource=resource,
                        manga_title=manga.title,
                    ),
                    output_format,
                ),
            )
            for resource in resources
        ]

    def download(
        self,
        request: DownloadRequest,
        progress_callback: ProgressCallback | None = None,
        output_directory: str | Path | None = None,
        *,
        skip_existing: bool = True,
        dry_run: bool = False,
        fail_fast: bool = False,
        output_format: str = "cbz",
    ) -> DownloadSummary:
        """Resolve e baixa todos os recursos da solicitação em sequência.

        Unless ``fail_fast`` is set, a resource that fails is recorded in the
        summary and the remaining resources are still downloaded. Errors in
        FATAL_BATCH_ERRORS always stop the run.
        """

        planned = self.plan(request, output_directory, output_format)
        summary = DownloadSummary(planned=planned, dry_run=dry_run)

        if dry_run:
            return summary

        notify = progress_callback or (lambda progress: None)
        total = len(planned)

        for index, item in enumerate(planned, start=1):
            if skip_existing and item.destination.exists():
                summary.skipped.append(item)
                notify(
                    DownloadProgress(
                        index=index,
                        total=total,
                        resource=item.resource,
                        url=item.url,
                        completed=True,
                        skipped=True,
                    )
                )
                continue

            notify(
                DownloadProgress(
                    index=index,
                    total=total,
                    resource=item.resource,
                    url=item.url,
                    completed=False,
                )
            )

            try:
                self.downloader.download(item.url, item.destination)
            except Exception as exc:
                notify(
                    DownloadProgress(
                        index=index,
                        total=total,
                        resource=item.resource,
                        url=item.url,
                        completed=False,
                        error=exc,
                    )
                )

                if fail_fast or isinstance(exc, FATAL_BATCH_ERRORS):
                    raise

                summary.failed.append(DownloadFailure(item.resource, item.url, exc))
                continue

            summary.downloaded.append(item)
            notify(
                DownloadProgress(
                    index=index,
                    total=total,
                    resource=item.resource,
                    url=item.url,
                    completed=True,
                )
            )

        return summary

    def download_direct(
        self,
        url: str,
        progress_callback: ProgressCallback | None = None,
        output_directory: str | Path | None = None,
        *,
        skip_existing: bool = True,
        output_format: str = "cbz",
    ) -> DownloadSummary:
        """Baixa diretamente uma URL de volume ou capítulo."""

        direct_resource = parse_direct_resource_url(url)

        if direct_resource is None:
            raise ValueError("The provided URL is not a direct volume or chapter URL.")

        # The reader endpoint tells us the number and title up front, so the
        # final file name is known before downloading anything.
        content = self.api.get_reader(
            direct_resource.resource_type,
            direct_resource.resource_id,
        )

        resource: Resource

        if direct_resource.resource_type == "volume":
            resource = Volume(
                id=content.id,
                number=content.number,
                name=content.name or f"Volume {content.number:g}",
                language=content.language,
                chapter_count=0,
            )
        else:
            resource = Chapter(
                id=content.id,
                number=content.number,
                name=content.name or f"Chapter {content.number:g}",
                language=content.language,
                type="",
            )

        destination = apply_output_format(
            build_output_path(
                output_directory=resolve_output_directory(output_directory),
                manga_url=direct_resource.manga_url,
                resource=resource,
                manga_title=content.manga_title or None,
            ),
            output_format,
        )
        item = PlannedDownload(resource=resource, url=url, destination=destination)
        notify = progress_callback or (lambda progress: None)

        if skip_existing and destination.exists():
            notify(DownloadProgress(1, 1, resource, url, completed=True, skipped=True))
            return DownloadSummary(planned=[item], skipped=[item])

        notify(DownloadProgress(1, 1, resource, url, completed=False))

        try:
            self.downloader.download(url, destination)
        except Exception as exc:
            notify(DownloadProgress(1, 1, resource, url, completed=False, error=exc))
            raise

        notify(DownloadProgress(1, 1, resource, url, completed=True))

        return DownloadSummary(planned=[item], downloaded=[item])

    @staticmethod
    def _build_url(
        manga_url: str,
        resource: Resource,
    ) -> str:
        """Constrói a URL correspondente ao recurso."""

        if isinstance(resource, Volume):
            return build_volume_url(
                manga_url,
                resource,
            )

        if isinstance(resource, Chapter):
            return build_chapter_url(
                manga_url,
                resource,
            )

        raise TypeError(f"Tipo de recurso não suportado: {type(resource).__name__}")
