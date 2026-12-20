"""Request signing and response decoding for MangaFire's v2 API.

Since the December 2026 redesign, every request to ``/api/v2`` carries a
``vrf`` query parameter of the form ``<key id>.<time step>.<mac>``:

* the time step is ``floor(unix time / 600)`` written in base 36;
* the MAC is the first 12 bytes of HMAC-SHA256 over
  ``"<time step>\\n<path and query>"``, encoded as unpadded base64url.

Responses flagged with the ``X-Enc: 1`` header are AES-256-GCM encrypted
(12-byte IV, then ciphertext and tag) and the plaintext is raw-deflated JSON.

The keys below ship with the site's JavaScript. When MangaFire rotates
them, the API answers ``403 invalid_token`` and this module needs updating;
mangafire-dl reports that case as a TokenError instead of failing silently.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


KEY_ID = "uqe"
HMAC_KEY = bytes.fromhex(
    "ea2b4091575ef4e51b4af55fcc99ba8f583c16f7c313a01d5c7ba0cf5bb275f7"
)
AES_KEY = bytes.fromhex(
    "cab4f4d04091a475fd8f4dfdd92e0d9a042e7b709fddf48e4a05b600321152fb"
)

TIME_STEP_SECONDS = 600
MAC_LENGTH = 12
IV_LENGTH = 12
TOKEN_PARAMETER = "vrf"

_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


class ResponseDecodeError(ValueError):
    """An encrypted response could not be decrypted or decompressed."""


def to_base36(number: int) -> str:
    """Formats a non-negative integer in lowercase base 36."""

    if number < 0:
        raise ValueError("number must be non-negative")

    digits = ""

    while True:
        number, remainder = divmod(number, 36)
        digits = _BASE36[remainder] + digits

        if number == 0:
            return digits


def time_step(now: float | None = None) -> str:
    """Returns the current signing time step in base 36."""

    if now is None:
        now = time.time()

    return to_base36(int(now // TIME_STEP_SECONDS))


def generate_token(path_and_query: str, now: float | None = None) -> str:
    """Builds the ``vrf`` value for a request.

    ``path_and_query`` is the request path including ``/api/v2`` and the
    query string exactly as it will be sent (parameter order matters),
    e.g. ``/api/v2/titles/60vx9/chapters?language=en&page=1``.
    """

    step = time_step(now)
    message = f"{step}\n{path_and_query}".encode("utf-8")
    mac = hmac.new(HMAC_KEY, message, hashlib.sha256).digest()[:MAC_LENGTH]
    encoded = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")

    return f"{KEY_ID}.{step}.{encoded}"


def decode_response(body: bytes) -> bytes:
    """Decrypts and decompresses an ``X-Enc: 1`` response body."""

    if len(body) <= IV_LENGTH:
        raise ResponseDecodeError("encrypted response is too short")

    try:
        compressed = AESGCM(AES_KEY).decrypt(body[:IV_LENGTH], body[IV_LENGTH:], None)
    except InvalidTag as exc:
        raise ResponseDecodeError("response could not be decrypted") from exc

    try:
        return zlib.decompress(compressed, -zlib.MAX_WBITS)
    except zlib.error as exc:
        raise ResponseDecodeError("response could not be decompressed") from exc


def encode_response(plaintext: bytes, iv: bytes) -> bytes:
    """Inverse of decode_response. Used by the tests to build fixtures."""

    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    compressed = compressor.compress(plaintext) + compressor.flush()

    return iv + AESGCM(AES_KEY).encrypt(iv, compressed, None)
