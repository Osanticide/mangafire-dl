"""Exception hierarchy shared by the API client, the service and the CLI.

Every error raised on purpose by mangafire-dl derives from MangaFireError,
carries a human-readable message, an optional hint telling the user what
to do next, and the process exit code the CLI should use.
"""

from __future__ import annotations


class ExitCode:
    """Process exit codes used by the command-line interface."""

    OK = 0
    ERROR = 1
    USAGE = 2  # argparse uses 2 for invalid arguments.
    NETWORK = 3
    SITE_CHANGED = 4
    RATE_LIMITED = 5
    PARTIAL = 6
    INTERRUPTED = 130


class MangaFireError(Exception):
    """Base class for all expected mangafire-dl errors."""

    exit_code = ExitCode.ERROR
    hint: str | None = None

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message

        if hint is not None:
            self.hint = hint


class NetworkError(MangaFireError):
    """MangaFire could not be reached (DNS, connection, timeout)."""

    exit_code = ExitCode.NETWORK
    hint = (
        "Check your internet connection. On slow or unstable networks, "
        "try a larger --timeout or more --retries."
    )

    def __init__(self, url: str, reason: str) -> None:
        self.url = url
        self.reason = reason

        super().__init__(f"Could not reach MangaFire ({reason}) for URL: {url}")


class APIError(MangaFireError):
    """MangaFire answered with an unexpected HTTP status."""

    def __init__(
        self,
        url: str,
        status: int | None,
        server_message: str | None = None,
        *,
        message: str | None = None,
        hint: str | None = None,
    ) -> None:
        self.url = url
        self.status = status
        self.server_message = server_message

        if message is None:
            message = f"MangaFire returned HTTP {status} for URL: {url}"

            if server_message:
                message += f" ({server_message})"

        super().__init__(message, hint=hint)


class SiteChangedError(APIError):
    """The site's API no longer looks the way this version expects."""

    exit_code = ExitCode.SITE_CHANGED
    hint = (
        "MangaFire appears to have changed its website or API. "
        "Update mangafire-dl (pipx upgrade mangafire-dl) or check the "
        "project's issue tracker for a fix."
    )


class TokenError(APIError):
    """MangaFire rejected the request token (the VRF signature)."""

    exit_code = ExitCode.SITE_CHANGED
    hint = (
        "MangaFire rejected the request signature. This usually means the "
        "site changed how requests are signed and mangafire-dl needs an update."
    )


class NotFoundError(APIError):
    """The requested manga, volume or chapter does not exist."""

    hint = "Check that the URL or manga ID is correct and opens in a browser."


class RateLimitedError(APIError):
    """MangaFire is throttling requests."""

    exit_code = ExitCode.RATE_LIMITED
    hint = "MangaFire is limiting requests. Wait a few minutes and try again."


class UnexpectedResponseError(SiteChangedError):
    """The response body could not be understood (not JSON, missing fields)."""
