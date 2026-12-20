"""Unit tests for the encryption module (enxame.security.crypto).

Tests covering AES-256-GCM encryption, decryption, key derivation, tampering detection,
wrong key handling, and dictionary encryption/decryption with transparent fallback.
"""

from __future__ import annotations

import base64
import os

import pytest

from enxame.security.crypto import (
    DecryptionError,
    decrypt_dict,
    decrypt_string,
    derive_key,
    encrypt_dict,
    encrypt_string,
    is_encrypted,
    mask_sensitive_dict,
)


def test_derive_key_from_hex_string() -> None:
    # 32 bytes in hex = 64 characters
    raw_hex = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    key = derive_key(raw_hex)
    assert isinstance(key, bytes)
    assert len(key) == 32
    assert key == bytes.fromhex(raw_hex)


def test_derive_key_from_arbitrary_passphrase() -> None:
    passphrase = "my-secret-passphrase-for-enxame"
    key = derive_key(passphrase)
    assert isinstance(key, bytes)
    assert len(key) == 32
    # Derivation should be deterministic for same passphrase
    assert derive_key(passphrase) == key


def test_derive_key_fallback_when_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENCRYPTION_MASTER_KEY", raising=False)
    key = derive_key(None)
    assert isinstance(key, bytes)
    assert len(key) == 32


def test_encrypt_and_decrypt_string() -> None:
    plaintext = "super-secret-token-12345"
    key = os.urandom(32)

    ciphertext = encrypt_string(plaintext, key=key)
    assert ciphertext.startswith("enc:v1:")
    assert ciphertext != plaintext
    assert is_encrypted(ciphertext) is True

    decrypted = decrypt_string(ciphertext, key=key)
    assert decrypted == plaintext


def test_encryption_generates_unique_ciphertexts_due_to_random_nonce() -> None:
    plaintext = "same-plaintext"
    key = os.urandom(32)

    ct1 = encrypt_string(plaintext, key=key)
    ct2 = encrypt_string(plaintext, key=key)
    assert ct1 != ct2
    assert decrypt_string(ct1, key=key) == plaintext
    assert decrypt_string(ct2, key=key) == plaintext


def test_decrypt_with_wrong_key_raises_decryption_error() -> None:
    plaintext = "classified-data"
    key1 = os.urandom(32)
    key2 = os.urandom(32)

    ciphertext = encrypt_string(plaintext, key=key1)
    with pytest.raises(DecryptionError):
        decrypt_string(ciphertext, key=key2)


def test_decrypt_tampered_ciphertext_raises_decryption_error() -> None:
    plaintext = "sensitive-secret"
    key = os.urandom(32)

    ciphertext = encrypt_string(plaintext, key=key)
    # Tamper with the base64 payload
    payload_b64 = ciphertext.removeprefix("enc:v1:")
    raw = bytearray(base64.urlsafe_b64decode(payload_b64.encode("ascii")))
    # Flip one byte in the ciphertext/tag
    raw[-1] ^= 0xFF
    tampered_b64 = base64.urlsafe_b64encode(bytes(raw)).decode("ascii")
    tampered_ciphertext = f"enc:v1:{tampered_b64}"

    with pytest.raises(DecryptionError):
        decrypt_string(tampered_ciphertext, key=key)


def test_decrypt_invalid_format_raises_decryption_error() -> None:
    # Too short to contain nonce + tag
    short_b64 = base64.urlsafe_b64encode(b"short").decode("ascii")
    with pytest.raises(DecryptionError):
        decrypt_string(f"enc:v1:{short_b64}", key=os.urandom(32))


def test_decrypt_legacy_unencrypted_string_returns_original() -> None:
    # Graceful fallback: unencrypted strings are returned as-is
    plain = "not-encrypted-plaintext"
    assert is_encrypted(plain) is False
    assert decrypt_string(plain) == plain


def test_encrypt_and_decrypt_dict_nested() -> None:
    data = {
        "channel": "whatsapp",
        "active": True,
        "credentials": {
            "access_token": "EAAX...",
            "phone_number_id": "1002345",
        },
        "tags": ["prod", "support"],
    }
    key = os.urandom(32)

    # Encrypt all strings within the dict
    encrypted_data = encrypt_dict(data, key=key)
    assert encrypted_data["channel"].startswith("enc:v1:")
    assert encrypted_data["credentials"]["access_token"].startswith("enc:v1:")
    assert encrypted_data["credentials"]["phone_number_id"].startswith("enc:v1:")
    assert encrypted_data["active"] is True
    assert encrypted_data["tags"] == ["prod", "support"]

    decrypted_data = decrypt_dict(encrypted_data, key=key)
    assert decrypted_data == data


def test_encrypt_dict_with_specific_keys_only() -> None:
    data = {
        "name": "Production WhatsApp",
        "access_token": "secret-token",
        "phone_number_id": "123456",
        "nested": {
            "api_token": "another-secret",
            "info": "public",
        },
    }
    key = os.urandom(32)

    encrypted_data = encrypt_dict(data, keys=["access_token", "api_token"], key=key)
    assert encrypted_data["name"] == "Production WhatsApp"
    assert encrypted_data["phone_number_id"] == "123456"
    assert encrypted_data["access_token"].startswith("enc:v1:")
    assert encrypted_data["nested"]["api_token"].startswith("enc:v1:")
    assert encrypted_data["nested"]["info"] == "public"

    decrypted = decrypt_dict(encrypted_data, key=key)
    assert decrypted == data


def test_mask_sensitive_dict() -> None:
    data = {
        "name": "My Channel",
        "access_token": "super-secret-token",
        "bot_token": "123456:ABC-DEF",
        "webhook_url": "https://api.example.com",
        "nested": {
            "api_token": "secret-api-key",
            "public_key": "pub_12345",
        },
    }

    masked = mask_sensitive_dict(data)
    assert masked["name"] == "My Channel"
    assert masked["access_token"] == "********"
    assert masked["bot_token"] == "********"
    assert masked["webhook_url"] == "https://api.example.com"
    assert masked["nested"]["api_token"] == "********"
    assert masked["nested"]["public_key"] == "pub_12345"
