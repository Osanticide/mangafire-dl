from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

from gallery_dl import config, job


class GalleryDLNotFoundError(RuntimeError):
    """Indica que o módulo gallery-dl não está disponível."""

    def __init__(self, executable: str = "gallery-dl") -> None:
        self.executable = executable
        super().__init__(f"Could not find the gallery-dl dependency '{executable}'.")


# gallery-dl combines these bit flags in its exit status.
GALLERY_DL_STATUS_REASONS = (
    (4, "the page or API request failed (HTTP error or item not found)"),
    (8, "a Cloudflare/captcha challenge blocked the request"),
    (16, "authentication or authorization is required"),
    (32, "the input or a format option was invalid"),
    (64, "one or more images failed to download"),
)


def describe_gallery_dl_status(returncode: int) -> str | None:
    """Explains a gallery-dl exit status in words, when it is known."""

    reasons = [text for bit, text in GALLERY_DL_STATUS_REASONS if returncode & bit]

    return "; ".join(reasons) or None


class GalleryDLDownloadError(RuntimeError):
    """Indica que o gallery-dl terminou com erro."""

    def __init__(self, url: str, returncode: int) -> None:
        self.url = url
        self.returncode = returncode
        self.reason = describe_gallery_dl_status(returncode)

        super().__init__(f"gallery-dl exited with code {returncode} for URL: {url}")


class GalleryDLArchiveNotFoundError(RuntimeError):
    """Indica que não foi produzido exatamente um arquivo CBZ."""

    def __init__(self, url: str) -> None:
        self.url = url

        super().__init__(
            f"gallery-dl did not produce exactly one CBZ archive for URL: {url}"
        )


class GalleryDLArchiveNameError(RuntimeError):
    """Indica que o nome do CBZ não pôde ser interpretado."""

    def __init__(
        self,
        archive_name: str,
        resource_type: str,
    ) -> None:
        self.archive_name = archive_name
        self.resource_type = resource_type

        super().__init__(
            f"Could not determine the {resource_type} number "
            f"from gallery-dl archive name: {archive_name}"
        )


def _move_atomically(source: Path, destination: Path) -> None:
    """Moves a file so that ``destination`` is never left half-written.

    The file is first copied next to the destination as ``<name>.part`` and
    then renamed in one step, so an interrupted run leaves at most a
    ``.part`` file behind, never a truncated CBZ that looks complete.
    """

    partial = destination.with_name(destination.name + ".part")

    try:
        shutil.move(str(source), str(partial))
        os.replace(partial, destination)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


class GalleryDLDownloader:
    """Executa o gallery-dl como biblioteca Python."""

    def __init__(
        self,
        retries: int | None = None,
        timeout: float | None = None,
    ) -> None:
        self.retries = retries
        self.timeout = timeout

    def download(
        self,
        url: str,
        destination: str | Path,
    ) -> Path:
        """Baixa uma URL e move o CBZ para o caminho de destino."""

        destination = Path(destination)
        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with tempfile.TemporaryDirectory(
            prefix="mangafire-dl-",
        ) as temporary_directory:
            archive = self._download_archive(
                url,
                temporary_directory,
            )

            _move_atomically(archive, destination)

        return destination

    def download_to_directory(
        self,
        url: str,
        destination_directory: str | Path,
    ) -> Path:
        """Baixa uma URL e preserva o nome original do CBZ."""

        destination_directory = Path(destination_directory)
        destination_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        with tempfile.TemporaryDirectory(
            prefix="mangafire-dl-",
        ) as temporary_directory:
            archive = self._download_archive(
                url,
                temporary_directory,
            )

            destination = destination_directory / archive.name

            _move_atomically(archive, destination)

        return destination

    def _download_archive(
        self,
        url: str,
        temporary_directory: str | Path,
    ) -> Path:
        """Executa o download em um ambiente de configuração controlado."""

        # gallery-dl keeps its configuration in a process-wide global. Start
        # from a clean state so the user's personal gallery-dl config files
        # cannot change where or how files are written.
        config.clear()

        config.set(
            ("extractor",),
            "base-directory",
            str(temporary_directory),
        )

        config.set(
            ("extractor",),
            "postprocessors",
            [
                {
                    "name": "zip",
                    "extension": "cbz",
                }
            ],
        )

        if self.retries is not None:
            config.set(("extractor",), "retries", self.retries)

        if self.timeout is not None:
            config.set(("extractor",), "timeout", self.timeout)

        download_job = job.DownloadJob(url)
        returncode = download_job.run()

        if returncode != 0:
            raise GalleryDLDownloadError(
                url=url,
                returncode=returncode,
            )

        archives = sorted(
            Path(temporary_directory).rglob("*.cbz"),
        )

        if len(archives) != 1:
            raise GalleryDLArchiveNotFoundError(url)

        return archives[0]

    @staticmethod
    def parse_archive_number(
        archive_name: str,
        resource_type: str,
    ) -> float:
        """Extrai o número do recurso do nome produzido pelo gallery-dl."""

        if resource_type == "volume":
            pattern = r"^v(?P<number>\d+(?:\.\d+)?)\.cbz$"
        elif resource_type == "chapter":
            pattern = r"^c(?P<number>\d+(?:\.\d+)?)(?:_.*)?\.cbz$"
        else:
            raise ValueError(f"Unsupported resource type: {resource_type}")

        match = re.match(
            pattern,
            archive_name,
            re.IGNORECASE,
        )

        if match is None:
            raise GalleryDLArchiveNameError(
                archive_name=archive_name,
                resource_type=resource_type,
            )

        return float(match.group("number"))
