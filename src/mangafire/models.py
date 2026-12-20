from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Manga:
    """Representa um mangá no MangaFire."""

    id: str
    title: str
    languages: tuple[str, ...] = ()


@dataclass(frozen=True)
class Volume:
    """Representa um volume de um mangá."""

    id: str
    number: float
    name: str
    language: str
    chapter_count: int


@dataclass(frozen=True)
class Chapter:
    """Representa um capítulo de um mangá."""

    id: str
    number: float
    name: str
    language: str
    type: str


@dataclass(frozen=True)
class Page:
    """One image of a chapter or volume, in reading order."""

    url: str
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True)
class ReaderContent:
    """What the reader endpoint returns for one chapter or volume."""

    kind: str  # "chapter" or "volume"
    id: str
    number: float
    name: str | None
    language: str
    manga_title: str
    pages: tuple[Page, ...] = field(default_factory=tuple)
