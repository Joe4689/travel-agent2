"""Password hashing with scrypt from the standard library."""

import base64
import hashlib
import secrets
import unicodedata

# OWASP's advice for scrypt: 32 MB and about a third of a second for every guess
N, R, P = 2**15, 8, 3
SALT_BYTES = 16


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # the same letters can be typed in different ways, depending on the keyboard
    text = unicodedata.normalize("NFKC", password).encode("utf-8", "surrogatepass")
    return hashlib.scrypt(text, salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(password: str) -> str:
    """The settings are saved with each hash, so they can be raised later."""
    salt = secrets.token_bytes(SALT_BYTES)
    parts = [base64.b64encode(part).decode() for part in (salt, _scrypt(password, salt, N, R, P))]
    return "$".join(["scrypt", str(N), str(R), str(P), *parts])


def verify_password(password: str, saved: str) -> bool:
    _, n, r, p, salt, expected = saved.split("$")
    given = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return secrets.compare_digest(given, base64.b64decode(expected))
