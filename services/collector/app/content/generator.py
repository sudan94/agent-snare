"""The snare/v1 byte stream and its helpers (docs/decoy-content-spec.md).

Mirror of packages/laravel-snare/src/Content/Generator.php. Change both or neither.
Never use the random module here: every value must come from the stream.
"""

from __future__ import annotations

import base64 as _b64
import hashlib
import hmac
import struct
from collections.abc import Iterator, Sequence
from typing import TypeVar

VERSION = "snare/v1"

T = TypeVar("T")


class MissingSecretError(ValueError):
    pass


class Generator:
    def __init__(self, secret: str) -> None:
        if secret == "":
            raise MissingSecretError("SNARE_SECRET is not set: decoy content can not be generated.")
        # Raw UTF-8 bytes, no trimming or decoding (spec: Inputs).
        self._key = secret.encode("utf-8")

    def _blocks(self, path: str, label: str) -> Iterator[bytes]:
        """block_i = HMAC-SHA256(secret, VERSION 0x00 path 0x00 label 0x00 uint32_be(i))"""
        if "\0" in path or "\0" in label:
            raise ValueError("Path and label must not contain NUL bytes.")
        prefix = f"{VERSION}\0{path}\0{label}\0".encode("utf-8")
        i = 0
        while True:
            # ">I": 4 bytes, big-endian, like PHP's pack('N', $i). The counter is
            # never near 2^32 in practice; struct would raise rather than wrap.
            yield hmac.new(self._key, prefix + struct.pack(">I", i), hashlib.sha256).digest()
            i += 1

    def bytes(self, path: str, label: str, length: int) -> bytes:
        _non_negative(length)
        out = bytearray()
        for block in self._blocks(path, label):
            if len(out) >= length:
                break
            out += block
        return bytes(out[:length])

    def hex(self, path: str, label: str, length: int) -> str:
        _non_negative(length)
        return self.bytes(path, label, (length + 1) // 2).hex()[:length]

    def base64(self, path: str, label: str, byte_length: int) -> str:
        return _b64.b64encode(self.bytes(path, label, byte_length)).decode("ascii")

    def int(self, path: str, label: str, minimum: int, maximum: int) -> int:
        """Uniform integer in [minimum, maximum]: big-endian uint32 words, rejection sampling."""
        span = maximum - minimum + 1
        if not 1 <= span <= 2**32:
            raise ValueError("Range must be 1 to 2^32 values.")
        limit = (2**32 // span) * span
        for block in self._blocks(path, label):
            for (word,) in struct.iter_unpack(">I", block):  # 8 words per block, like unpack('N8')
                if word < limit:
                    return minimum + word % span
        raise AssertionError("unreachable: the stream is endless")

    def pick(self, path: str, label: str, items: Sequence[T]) -> T:
        if len(items) == 0:
            raise ValueError("pick() needs a non-empty list.")
        return items[self.int(path, label, 0, len(items) - 1)]

    def string(self, path: str, label: str, length: int, alphabet: str) -> str:
        """length characters from alphabet (1-256 ASCII characters), one stream byte per try."""
        _non_negative(length)
        size = len(alphabet)
        if not 1 <= size <= 256 or not alphabet.isascii():
            raise ValueError("Alphabet must be 1 to 256 ASCII characters.")
        limit = (256 // size) * size
        out: list[str] = []
        if length == 0:
            return ""
        for block in self._blocks(path, label):
            for byte in block:
                if byte < limit:
                    out.append(alphabet[byte % size])
                    if len(out) == length:
                        return "".join(out)
        raise AssertionError("unreachable: the stream is endless")


def _non_negative(length: int) -> None:
    if length < 0:
        raise ValueError("Length must not be negative.")
