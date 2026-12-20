import json
from unittest.mock import patch

import pytest
import requests

from mangafire.api import MangaFireAPI, raise_for_response
from mangafire.errors import (
    APIError,
    ExitCode,
    NetworkError,
    NotFoundError,
    RateLimitedError,
    SiteChangedError,
    TokenError,
    UnexpectedResponseError,
)


URL = "https://mangafire.to/api/titles/60vx9/volumes?vrf=abc"


def make_response(status, body=None, content_type="application/json"):
    response = requests.Response()
    response.status_code = status
    response.url = URL
    response.headers["Content-Type"] = content_type

    if body is None:
        response._content = b""
    elif isinstance(body, bytes):
        response._content = body
    else:
        response._content = json.dumps(body).encode()

    return response


def test_ok_response_does_not_raise():
    raise_for_response(make_response(200, {"items": []}))


def test_missing_route_means_the_site_changed():
    # This is exactly what MangaFire answered after its December 2026 redesign.
    response = make_response(
        404, {"message": "The route api/titles/60vx9/volumes could not be found."}
    )

    with pytest.raises(SiteChangedError) as exc_info:
        raise_for_response(response)

    error = exc_info.value
    assert error.status == 404
    assert error.url == URL
    assert "could not be found" in error.message
    assert error.exit_code == ExitCode.SITE_CHANGED
    assert "update" in error.hint.lower()


def test_plain_404_is_not_found():
    with pytest.raises(NotFoundError) as exc_info:
        raise_for_response(make_response(404, {"message": "Title not found."}))

    assert not isinstance(exc_info.value, SiteChangedError)


@pytest.mark.parametrize("code", ["invalid_token", "token_expired"])
def test_rejected_token(code):
    with pytest.raises(TokenError) as exc_info:
        raise_for_response(make_response(403, {"message": "Invalid token.", "code": code}))

    assert exc_info.value.exit_code == ExitCode.SITE_CHANGED


def test_other_403_is_a_generic_api_error():
    with pytest.raises(APIError) as exc_info:
        raise_for_response(make_response(403, b"<html>blocked</html>", "text/html"))

    assert type(exc_info.value) is APIError
    assert "HTTP 403" in exc_info.value.message


def test_rate_limited():
    with pytest.raises(RateLimitedError) as exc_info:
        raise_for_response(make_response(429))

    assert exc_info.value.exit_code == ExitCode.RATE_LIMITED


def test_get_reports_non_json_body():
    api = MangaFireAPI()
    response = make_response(200, b"\x00\x01binary", "application/octet-stream")

    with patch.object(api.session, "get", return_value=response):
        with pytest.raises(UnexpectedResponseError) as exc_info:
            api._get("titles/60vx9")

    assert "application/octet-stream" in exc_info.value.message


@pytest.mark.parametrize(
    "exception, reason",
    [
        (requests.Timeout("slow"), "timed out after 5s"),
        (requests.ConnectionError("offline"), "connection failed"),
    ],
)
def test_get_wraps_network_failures(exception, reason):
    api = MangaFireAPI(timeout=5)

    with patch.object(api.session, "get", side_effect=exception):
        with pytest.raises(NetworkError) as exc_info:
            api._get("titles/60vx9")

    assert exc_info.value.reason == reason
    assert exc_info.value.exit_code == ExitCode.NETWORK


def test_get_uses_configured_timeout():
    api = MangaFireAPI(timeout=12.5)

    with patch.object(
        api.session, "get", return_value=make_response(200, {"data": {}})
    ) as mock_get:
        api._get("titles/60vx9")

    assert mock_get.call_args.kwargs["timeout"] == 12.5


def test_session_retries_transient_failures():
    api = MangaFireAPI(retries=4, backoff=0.5)
    retry = api.session.get_adapter("https://mangafire.to").max_retries

    assert retry.total == 4
    assert retry.backoff_factor == 0.5
    assert 429 in retry.status_forcelist
    assert 503 in retry.status_forcelist


def test_unexpected_payload_shape_is_reported_as_site_change():
    api = MangaFireAPI()

    with patch.object(api, "_get", return_value={"data": [{"id": 1}], "meta": {}}):
        with pytest.raises(UnexpectedResponseError) as exc_info:
            api.get_volumes("60vx9")

    assert "titles/60vx9/volumes" in exc_info.value.message
    assert "missing field 'number'" in exc_info.value.message


def test_pagination_stops_on_empty_page():
    api = MangaFireAPI()
    pages = [
        {"data": [{"id": 1}], "meta": {"has_more": True}},
        {"data": [], "meta": {"has_more": True}},
    ]

    with patch.object(api, "_get", side_effect=pages) as mock_get:
        items = api._get_paginated("titles/x/chapters")

    assert items == [{"id": 1}]
    assert mock_get.call_count == 2
