from __future__ import annotations

import json
import time
from email.utils import parsedate_to_datetime
from typing import Any, Callable, TypeVar
from urllib.parse import urlencode

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .errors import (
    APIError,
    NetworkError,
    NotFoundError,
    RateLimitedError,
    SiteChangedError,
    TokenError,
    UnexpectedResponseError,
)
from .models import Chapter, Manga, Page, ReaderContent, Volume
from .signing import (
    TOKEN_PARAMETER,
    ResponseDecodeError,
    decode_response,
    generate_token,
)


DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRIES = 3
DEFAULT_BACKOFF = 1.0

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)

# Statuses worth retrying: throttling and transient server/CDN failures.
RETRY_STATUSES = (429, 500, 502, 503, 504, 520, 521, 522, 524)

T = TypeVar("T")


def _server_message(response: requests.Response) -> tuple[str | None, str | None]:
    """Extracts the (message, code) pair from a JSON error body, if any."""

    try:
        body = response.json()
    except ValueError:
        return None, None

    if not isinstance(body, dict):
        return None, None

    message = body.get("message")
    code = body.get("code")

    return (
        message if isinstance(message, str) else None,
        code if isinstance(code, str) else None,
    )


def raise_for_response(response: requests.Response) -> None:
    """Translates an unsuccessful HTTP response into a MangaFireError."""

    if response.ok:
        return

    status = response.status_code
    url = response.url
    message, code = _server_message(response)

    if status == 404:
        # Laravel answers unknown routes with "The route ... could not be
        # found.". That means the API moved, not that the manga is missing.
        if message and "route" in message.lower():
            raise SiteChangedError(url, status, message)

        raise NotFoundError(url, status, message)

    if status == 403 and code in ("invalid_token", "token_expired"):
        raise TokenError(url, status, message)

    if status == 429:
        raise RateLimitedError(url, status, message)

    raise APIError(url, status, message)


class MangaFireAPI:
    """Cliente HTTP para a API v2 do MangaFire."""

    BASE_URL = "https://mangafire.to"
    API_PATH = "/api/v2"
    API_URL = f"{BASE_URL}{API_PATH}"

    PAGE_LIMIT = 100

    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT,
        retries: int = DEFAULT_RETRIES,
        backoff: float = DEFAULT_BACKOFF,
    ) -> None:
        self.timeout = timeout
        # Seconds to add to the local clock so tokens match the server's.
        self.clock_offset = 0.0
        self.session = requests.Session()

        retry = Retry(
            total=retries,
            connect=retries,
            read=retries,
            status=retries,
            backoff_factor=backoff,
            status_forcelist=RETRY_STATUSES,
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
                "Referer": f"{self.BASE_URL}/",
            }
        )

    def _signed_url(self, endpoint: str, params: dict[str, Any] | None) -> tuple[str, str]:
        """Returns (full URL, unsigned URL) for an endpoint.

        The token covers the query string exactly as sent, so the URL is
        built here and passed to requests unchanged.
        """

        path = f"{self.API_PATH}/{endpoint.lstrip('/')}"
        query = urlencode(
            {key: value for key, value in (params or {}).items() if value is not None}
        )
        path_and_query = f"{path}?{query}" if query else path
        token = generate_token(path_and_query, time.time() + self.clock_offset)
        separator = "&" if query else "?"

        return (
            f"{self.BASE_URL}{path_and_query}{separator}{TOKEN_PARAMETER}={token}",
            f"{self.BASE_URL}{path_and_query}",
        )

    def _sync_clock(self, response: requests.Response) -> bool:
        """Adopts the server clock from the Date header. True if it changed."""

        header = response.headers.get("Date")

        if not header:
            return False

        try:
            server_time = parsedate_to_datetime(header).timestamp()
        except (TypeError, ValueError):
            return False

        offset = server_time - time.time()

        if abs(offset - self.clock_offset) < 1:
            return False

        self.clock_offset = offset
        return True

    def _request(self, endpoint: str, params: dict[str, Any] | None) -> requests.Response:
        for attempt in range(2):
            url, display_url = self._signed_url(endpoint, params)

            try:
                response = self.session.get(url, timeout=self.timeout)
            except requests.Timeout as exc:
                raise NetworkError(
                    display_url, f"timed out after {self.timeout:g}s"
                ) from exc
            except requests.exceptions.RetryError as exc:
                raise NetworkError(display_url, "gave up after repeated failures") from exc
            except requests.ConnectionError as exc:
                raise NetworkError(display_url, "connection failed") from exc

            try:
                raise_for_response(response)
            except TokenError:
                # An expired token with a skewed local clock: sync and retry once.
                if attempt == 0 and self._sync_clock(response):
                    continue
                raise

            return response

        raise AssertionError("unreachable")

    def _get(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Faz uma requisição GET assinada à API do MangaFire."""

        response = self._request(endpoint, params)
        body = response.content

        try:
            if response.headers.get("X-Enc") == "1":
                body = decode_response(body)

            data = json.loads(body)
        except (ResponseDecodeError, ValueError) as exc:
            content_type = response.headers.get("Content-Type", "unknown")
            raise UnexpectedResponseError(
                response.url,
                response.status_code,
                message=(
                    "MangaFire returned a response that could not be read "
                    f"({exc}; Content-Type: {content_type}) for '{endpoint}'."
                ),
            ) from exc

        if not isinstance(data, dict):
            raise UnexpectedResponseError(
                response.url,
                response.status_code,
                message=f"MangaFire returned an unexpected JSON value for '{endpoint}'.",
            )

        return data

    @staticmethod
    def _parse(endpoint: str, parse: Callable[[], T]) -> T:
        """Runs a parser and reports missing or malformed fields clearly."""

        try:
            return parse()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            detail = f"missing field {exc}" if isinstance(exc, KeyError) else str(exc)
            raise UnexpectedResponseError(
                endpoint,
                None,
                message=(
                    f"MangaFire's response for '{endpoint}' has an unexpected "
                    f"format ({detail})."
                ),
            ) from exc

    def _get_paginated(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Obtém todos os itens de um endpoint paginado."""

        limit = limit or self.PAGE_LIMIT
        all_items: list[dict[str, Any]] = []
        page = 1

        while True:
            page_params = dict(params or {})
            page_params.update({"page": page, "limit": limit})

            data = self._get(endpoint, page_params)
            items = data.get("data")

            if not isinstance(items, list):
                raise UnexpectedResponseError(
                    endpoint,
                    None,
                    message=f"MangaFire's response for '{endpoint}' has no item list.",
                )

            all_items.extend(items)

            meta = data.get("meta") or {}
            last_page = meta.get("last_page")
            has_more = meta.get("has_more")

            if not items:
                break

            if isinstance(last_page, int):
                if page >= last_page:
                    break
            elif not has_more:
                break

            page += 1

        return all_items

    def get_manga(self, manga_id: str) -> Manga:
        """Obtém os dados básicos de um mangá pelo seu identificador."""

        endpoint = f"titles/{manga_id}"
        data = self._get(endpoint)

        return self._parse(
            endpoint,
            lambda: Manga(
                id=str(data["data"]["id"]),
                title=data["data"]["title"],
                languages=tuple(data["data"].get("languages") or ()),
            ),
        )

    def get_volumes(self, manga_id: str, language: str | None = None) -> list[Volume]:
        """Obtém os volumes de um mangá."""

        endpoint = f"titles/{manga_id}/volumes"
        items = self._get_paginated(endpoint, {"language": language})

        return self._parse(
            endpoint,
            lambda: [
                Volume(
                    id=str(item["id"]),
                    number=float(item["number"]),
                    name=item.get("name") or f"Volume {float(item['number']):g}",
                    language=item["language"],
                    chapter_count=int(item.get("chapter_count") or 0),
                )
                for item in items
            ],
        )

    def get_chapters(
        self,
        manga_id: str,
        language: str | None = None,
    ) -> list[Chapter]:
        """Obtém todos os capítulos de um mangá."""

        endpoint = f"titles/{manga_id}/chapters"
        items = self._get_paginated(
            endpoint,
            {"language": language, "order": "asc"},
        )

        return self._parse(
            endpoint,
            lambda: [
                Chapter(
                    id=str(item["id"]),
                    number=float(item["number"]),
                    name=item.get("name") or f"Chapter {float(item['number']):g}",
                    language=item["language"],
                    type="official" if item.get("type") == "official" else "unofficial",
                )
                for item in items
            ],
        )

    def get_reader(self, kind: str, resource_id: str) -> ReaderContent:
        """Gets the pages of a chapter or volume, in reading order."""

        if kind not in ("chapter", "volume"):
            raise ValueError(f"Unsupported resource type: {kind}")

        endpoint = f"{kind}s/{resource_id}"
        data = self._get(endpoint)

        def parse() -> ReaderContent:
            item = data["data"]
            pages = tuple(
                Page(
                    url=page["url"],
                    width=page.get("width") or None,
                    height=page.get("height") or None,
                )
                for page in item["pages"]["items"]
                if isinstance(page.get("url"), str) and page["url"]
            )

            return ReaderContent(
                kind=kind,
                id=str(item["id"]),
                number=float(item["number"]),
                name=item.get("name") or None,
                language=item.get("language") or "",
                manga_title=(item.get("title") or {}).get("title") or "",
                pages=pages,
            )

        return self._parse(endpoint, parse)
