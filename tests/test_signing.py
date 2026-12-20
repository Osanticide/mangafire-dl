import json
from email.utils import formatdate
from unittest.mock import patch

import pytest
import requests

from mangafire.api import MangaFireAPI
from mangafire.errors import TokenError
from mangafire.signing import (
    ResponseDecodeError,
    decode_response,
    encode_response,
    generate_token,
    time_step,
    to_base36,
)

# Captured from MangaFire's own signer on 2026-12-20 (time step 2996343).
NOW = 2996343 * 600 + 42


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/api/v2/titles/60vx9", "uqe.1s7zr.RqTMrdEi4aOUBwWi"),
        (
            "/api/v2/titles/60vx9/chapters?language=en&order=desc&page=1&limit=100&with_total=1",
            "uqe.1s7zr.mo87hKw2Uc1zI_xS",
        ),
        (
            "/api/v2/titles/60vx9/volumes?page=2&limit=50&language=en",
            "uqe.1s7zr.enlX2XYAk1VClxck",
        ),
    ],
)
def test_token_matches_site_signer(path, expected):
    assert generate_token(path, NOW) == expected


def test_time_step_is_ten_minutes_in_base36():
    assert time_step(NOW) == "1s7zr"
    assert time_step(NOW + 600) != time_step(NOW)
    assert to_base36(0) == "0"
    assert to_base36(35) == "z"
    assert to_base36(36) == "10"


def test_response_round_trip():
    body = encode_response(b'{"data": {"id": "60vx9"}}', iv=b"\x01" * 12)

    assert decode_response(body) == b'{"data": {"id": "60vx9"}}'


def test_tampered_response_is_rejected():
    body = bytearray(encode_response(b'{"ok": true}', iv=b"\x02" * 12))
    body[-1] ^= 0xFF

    with pytest.raises(ResponseDecodeError):
        decode_response(bytes(body))

    with pytest.raises(ResponseDecodeError):
        decode_response(b"short")


def _response(status, content, headers=None, url="https://mangafire.to/api/v2/x"):
    response = requests.Response()
    response.status_code = status
    response._content = content
    response.url = url
    response.headers.update(headers or {})
    return response


def test_get_signs_exact_url_and_decrypts():
    api = MangaFireAPI()
    payload = {"data": {"id": "60vx9", "title": "Übel Blatt II"}}
    encrypted = encode_response(json.dumps(payload).encode(), iv=b"\x03" * 12)

    with (
        patch("mangafire.api.time.time", return_value=NOW),
        patch.object(
            api.session,
            "get",
            return_value=_response(200, encrypted, {"X-Enc": "1"}),
        ) as mock_get,
    ):
        data = api._get("titles/60vx9")

    assert data == payload
    assert mock_get.call_args.args[0] == (
        "https://mangafire.to/api/v2/titles/60vx9?vrf=uqe.1s7zr.RqTMrdEi4aOUBwWi"
    )


def test_get_keeps_parameter_order_and_drops_none():
    api = MangaFireAPI()

    with (
        patch("mangafire.api.time.time", return_value=NOW),
        patch.object(api.session, "get", return_value=_response(200, b'{"data": []}')) as mock_get,
    ):
        api._get("titles/60vx9/volumes", {"page": 2, "limit": 50, "language": "en", "q": None})

    assert mock_get.call_args.args[0] == (
        "https://mangafire.to/api/v2/titles/60vx9/volumes"
        "?page=2&limit=50&language=en&vrf=uqe.1s7zr.enlX2XYAk1VClxck"
    )


def test_expired_token_resyncs_clock_and_retries_once():
    api = MangaFireAPI()
    server_now = NOW + 1800  # Local clock is 30 minutes behind.
    expired = _response(
        403,
        b'{"message": "Token expired.", "code": "token_expired"}',
        {"Date": formatdate(server_now, usegmt=True)},
    )
    ok = _response(200, b'{"data": {}}')

    with (
        patch("mangafire.api.time.time", return_value=NOW),
        patch.object(api.session, "get", side_effect=[expired, ok]) as mock_get,
    ):
        assert api._get("titles/60vx9") == {"data": {}}

    assert mock_get.call_count == 2
    assert api.clock_offset == pytest.approx(1800, abs=1)
    assert generate_token("/api/v2/titles/60vx9", server_now).split(".")[1] in (
        mock_get.call_args.args[0]
    )


def test_invalid_token_is_not_retried():
    api = MangaFireAPI()
    rejected = _response(403, b'{"message": "Invalid token.", "code": "invalid_token"}')

    with patch.object(api.session, "get", return_value=rejected) as mock_get:
        with pytest.raises(TokenError):
            api._get("titles/60vx9")

    assert mock_get.call_count == 1
