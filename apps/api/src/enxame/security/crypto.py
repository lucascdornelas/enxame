"""Cryptographic envelope module for enxame using AES-256-GCM.

Provides secure key derivation, string/dict encryption, decryption, and masking
for secrets stored in the database (channel credentials, tool configs).
"""

from __future__ import annotations

import base64
import hashlib
import os
from typing import Any

import structlog
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = structlog.get_logger(__name__)

ENCRYPTION_PREFIX = "enc:v1:"
NONCE_LENGTH_BYTES = 12
TAG_LENGTH_BYTES = 16
MIN_PAYLOAD_BYTES = NONCE_LENGTH_BYTES + TAG_LENGTH_BYTES

DEFAULT_SENSITIVE_KEYS = {
    "access_token",
    "api_token",
    "app_secret",
    "bot_token",
    "client_secret",
    "secret_token",
    "webhook_signing_secret",
    "verify_token",
    "token",
    "secret",
    "password",
    "api_key",
    "header_value",
    "auth_header",
    "Authorization",
    "authorization",
}

# Fallback development key if ENCRYPTION_MASTER_KEY is not configured
_FALLBACK_DEV_KEY = b"enxame_dev_master_key_default_32b!"[:32]
_HAS_LOGGED_KEY_WARNING = False


class CryptoError(Exception):
    """Base exception for cryptographic operations."""


class DecryptionError(CryptoError):
    """Raised when decryption fails due to invalid key, corruption, or tampering."""


def derive_key(secret: str | bytes | None = None) -> bytes:
    """Derive a 32-byte AES-256 key from a passphrase, hex string, bytes, or environment."""
    global _HAS_LOGGED_KEY_WARNING

    if secret is None:
        env_key = os.environ.get("ENCRYPTION_MASTER_KEY")
        if env_key:
            secret = env_key
        else:
            if not _HAS_LOGGED_KEY_WARNING:
                logger.warning(
                    "ENCRYPTION_MASTER_KEY not set. Using ephemeral/dev fallback key. "
                    "Set ENCRYPTION_MASTER_KEY in production."
                )
                _HAS_LOGGED_KEY_WARNING = True
            secret = _FALLBACK_DEV_KEY

    if isinstance(secret, str):
        # If it's a 64-char hex string, decode directly
        if len(secret) == 64:
            try:
                return bytes.fromhex(secret)
            except ValueError:
                pass
        return hashlib.sha256(secret.encode("utf-8")).digest()
    elif isinstance(secret, bytes):
        if len(secret) == 32:
            return secret
        return hashlib.sha256(secret).digest()
    else:
        return hashlib.sha256(str(secret).encode("utf-8")).digest()


def is_encrypted(value: Any) -> bool:
    """Check if a value is an encrypted string."""
    return isinstance(value, str) and value.startswith(ENCRYPTION_PREFIX)


def encrypt_string(plaintext: str, key: bytes | str | None = None) -> str:
    """Encrypt a plaintext string using AES-256-GCM.

    Returns a prefixed base64url-encoded string: ``enc:v1:<base64url(nonce + ciphertext + tag)>``.
    """
    derived_key = derive_key(key)
    aesgcm = AESGCM(derived_key)
    nonce = os.urandom(NONCE_LENGTH_BYTES)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    payload = nonce + ciphertext
    b64 = base64.urlsafe_b64encode(payload).decode("ascii")
    return f"{ENCRYPTION_PREFIX}{b64}"


def decrypt_string(ciphertext_str: str, key: bytes | str | None = None) -> str:
    """Decrypt a ciphertext string created by ``encrypt_string``.

    If the input is not a string or doesn't start with ``enc:v1:``, it returns the input
    unchanged to support legacy or unencrypted data transparently.
    """
    if not isinstance(ciphertext_str, str) or not ciphertext_str.startswith(ENCRYPTION_PREFIX):
        return ciphertext_str

    derived_key = derive_key(key)
    aesgcm = AESGCM(derived_key)
    b64_part = ciphertext_str[len(ENCRYPTION_PREFIX) :]

    try:
        raw = base64.urlsafe_b64decode(b64_part.encode("ascii"))
    except Exception as exc:
        raise DecryptionError(f"Invalid base64 payload in ciphertext: {exc}") from exc

    if len(raw) < MIN_PAYLOAD_BYTES:
        raise DecryptionError("Ciphertext payload is too short to contain nonce and auth tag")

    nonce = raw[:NONCE_LENGTH_BYTES]
    ciphertext_with_tag = raw[NONCE_LENGTH_BYTES:]

    try:
        decrypted_bytes = aesgcm.decrypt(nonce, ciphertext_with_tag, None)
        return decrypted_bytes.decode("utf-8")
    except InvalidTag as exc:
        raise DecryptionError(
            "Failed to decrypt ciphertext: integrity check failed or invalid key"
        ) from exc
    except Exception as exc:
        raise DecryptionError(f"Decryption failed: {exc}") from exc


def encrypt_dict(
    data: dict[str, Any],
    keys: list[str] | set[str] | None = None,
    key: bytes | str | None = None,
) -> dict[str, Any]:
    """Recursively encrypt values in a dictionary.

    If ``keys`` is specified, only values matching those keys (at any nesting level) are encrypted.
    If ``keys`` is None, all non-encrypted string values in dictionary fields are encrypted.
    List elements that are dicts are recursively processed; primitive list items are kept intact.
    """
    result: dict[str, Any] = {}
    keys_set = set(keys) if keys is not None else None

    for k, v in data.items():
        if isinstance(v, dict):
            result[k] = encrypt_dict(v, keys=keys, key=key)
        elif isinstance(v, list):
            result[k] = [
                encrypt_dict(item, keys=keys, key=key) if isinstance(item, dict) else item
                for item in v
            ]
        elif isinstance(v, str):
            should_encrypt = (keys_set is None or k in keys_set) and not is_encrypted(v)
            result[k] = encrypt_string(v, key=key) if should_encrypt else v
        else:
            result[k] = v

    return result


def decrypt_dict(data: dict[str, Any], key: bytes | str | None = None) -> dict[str, Any]:
    """Recursively decrypt any encrypted string values in a dictionary."""
    result: dict[str, Any] = {}

    for k, v in data.items():
        if isinstance(v, dict):
            result[k] = decrypt_dict(v, key=key)
        elif isinstance(v, list):
            result[k] = [
                decrypt_dict(item, key=key)
                if isinstance(item, dict)
                else (decrypt_string(item, key=key) if isinstance(item, str) else item)
                for item in v
            ]
        elif isinstance(v, str) and is_encrypted(v):
            result[k] = decrypt_string(v, key=key)
        else:
            result[k] = v

    return result


def mask_sensitive_dict(
    data: dict[str, Any],
    sensitive_keys: list[str] | set[str] | None = None,
    mask_value: str = "********",
) -> dict[str, Any]:
    """Recursively mask sensitive keys in a dictionary for API output."""
    target_keys = set(sensitive_keys) if sensitive_keys is not None else DEFAULT_SENSITIVE_KEYS
    result: dict[str, Any] = {}

    for k, v in data.items():
        if isinstance(v, dict):
            result[k] = mask_sensitive_dict(v, sensitive_keys=target_keys, mask_value=mask_value)
        elif isinstance(v, list):
            result[k] = [
                mask_sensitive_dict(item, sensitive_keys=target_keys, mask_value=mask_value)
                if isinstance(item, dict)
                else item
                for item in v
            ]
        elif k in target_keys and v:
            result[k] = mask_value
        else:
            result[k] = v

    return result
