from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import SplitResult, unquote, urlsplit

# Accept the canonical host and the common "www." form people copy.
MANGAFIRE_HOSTS = ("mangafire.to", "www.mangafire.to")


class InvalidMangaFireURLError(ValueError):
    """Indica que a URL fornecida não é uma URL válida do MangaFire."""


@dataclass(frozen=True)
class DirectResource:
    """Representa uma URL direta de volume ou capítulo."""

    url: str
    manga_url: str
    resource_type: str
    resource_id: str


def _split_title_url(url: str) -> tuple[SplitResult, list[str], str]:
    """Valida uma URL de título e retorna suas partes e o identificador."""

    parsed = urlsplit(url)

    if parsed.scheme not in ("http", "https"):
        raise InvalidMangaFireURLError("A URL deve usar http ou https.")

    if parsed.netloc not in MANGAFIRE_HOSTS:
        raise InvalidMangaFireURLError("A URL não pertence ao MangaFire.")

    parts = parsed.path.strip("/").split("/")

    if len(parts) < 2 or parts[0] != "title":
        raise InvalidMangaFireURLError("A URL não é uma URL de título do MangaFire.")

    identifier = unquote(parts[1])

    if not identifier:
        raise InvalidMangaFireURLError("Não foi possível identificar o mangá.")

    return parsed, parts, identifier


def _parse_title_identifier(url: str) -> str:
    """Extrai o identificador do título da URL."""

    return _split_title_url(url)[2]


def parse_manga_id(url: str) -> str:
    """Extrai o ID do mangá de uma URL do MangaFire."""

    identifier = _parse_title_identifier(url)

    manga_id = identifier.split("-", 1)[0]

    if not manga_id:
        raise InvalidMangaFireURLError("Não foi possível identificar o mangá.")

    return manga_id


def parse_manga_title(url: str) -> str:
    """Extrai o título legível do mangá a partir da URL."""

    identifier = _parse_title_identifier(url)

    parts = identifier.split("-", 1)

    if len(parts) == 1 or not parts[1]:
        return parts[0]

    slug = parts[1]

    words = [word for word in slug.split("-") if word]

    if not words:
        return parts[0]

    return " ".join(word.capitalize() for word in words)


def parse_direct_resource_url(
    url: str,
) -> DirectResource | None:
    """Identifica uma URL direta de volume ou capítulo.

    Retorna None quando a URL é apenas uma URL de título.
    """

    _, parts, identifier = _split_title_url(url)

    if len(parts) == 2:
        return None

    if len(parts) != 4 or parts[2] not in ("volume", "chapter"):
        raise InvalidMangaFireURLError(
            "A URL não é uma URL direta válida de volume ou capítulo."
        )

    resource_id = unquote(parts[3])

    if not resource_id:
        raise InvalidMangaFireURLError("Não foi possível identificar o recurso.")

    manga_url = f"https://mangafire.to/title/{identifier}"

    return DirectResource(
        url=url,
        manga_url=manga_url,
        resource_type=parts[2],
        resource_id=resource_id,
    )


def normalize_manga_url(value: str) -> str:
    """Convert a manga ID or a MangaFire URL into its canonical form.

    Bare IDs become title URLs. URLs on a MangaFire host are rewritten to
    https://mangafire.to without query string, fragment or trailing slash,
    so URLs built from them later stay valid. Other URLs are returned
    unchanged and rejected by the parser functions.
    """
    value = value.strip()

    if value.startswith(("http://", "https://")):
        parsed = urlsplit(value)

        if parsed.netloc not in MANGAFIRE_HOSTS:
            return value

        return f"https://mangafire.to/{parsed.path.strip('/')}"

    if value and value.isalnum():
        return f"https://mangafire.to/title/{value}"

    raise InvalidMangaFireURLError(
        "The provided value is neither a valid MangaFire URL nor a manga ID."
    )
