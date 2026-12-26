import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.settings import settings

NONCE_LENGTH = 12

try:
    _cipher = AESGCM(bytes.fromhex(settings.ENCRYPTION_KEY.get_secret_value()))
except ValueError:
    raise ValueError("ENCRYPTION_KEY has to be 64 hexadecimal digits") from None


def encrypt(text: str, user_id: UUID) -> bytes:
    """Encrypt a text for the database. It only opens for the same user."""
    nonce = os.urandom(NONCE_LENGTH)
    return nonce + _cipher.encrypt(nonce, text.encode(), user_id.bytes)


def decrypt(data: bytes, user_id: UUID) -> str | None:
    """Return the text, or None if it needs another key or belongs to another user."""
    try:
        return _cipher.decrypt(data[:NONCE_LENGTH], data[NONCE_LENGTH:], user_id.bytes).decode()
    except InvalidTag:
        return None
