import base64
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from app.config import settings

def _get_key() -> bytes:
    key_hex = settings.ENCRYPTION_KEY
    if not key_hex or len(key_hex) != 64:
        raise ValueError("ENCRYPTION_KEY must be a 64-character hex string (32 bytes). Generate with: openssl rand -hex 32")
    return bytes.fromhex(key_hex)

def encrypt(plaintext: str) -> str:
    """
    Encrypt a string using AES-256-GCM.
    Returns a colon-separated base64 string: iv:authTag:ciphertext
    Matches the format of the original Node.js crypto.ts implementation.
    """
    key = _get_key()
    iv = os.urandom(12)
    aesgcm = AESGCM(key)
    # AESGCM.encrypt returns ciphertext + 16-byte auth tag appended
    ct_with_tag = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)
    # Split ciphertext and auth tag (last 16 bytes)
    ciphertext = ct_with_tag[:-16]
    auth_tag = ct_with_tag[-16:]

    iv_b64 = base64.b64encode(iv).decode()
    tag_b64 = base64.b64encode(auth_tag).decode()
    ct_b64 = base64.b64encode(ciphertext).decode()
    return f"{iv_b64}:{tag_b64}:{ct_b64}"

def decrypt(encrypted_string: str) -> str:
    """
    Decrypt an AES-256-GCM encrypted string produced by encrypt().
    Accepts format: iv:authTag:ciphertext (base64 encoded parts)
    """
    key = _get_key()
    parts = encrypted_string.split(":")
    if len(parts) != 3:
        raise ValueError("Invalid encrypted string format — expected iv:authTag:ciphertext")
    iv_b64, tag_b64, ct_b64 = parts
    iv = base64.b64decode(iv_b64)
    auth_tag = base64.b64decode(tag_b64)
    ciphertext = base64.b64decode(ct_b64)
    # AESGCM.decrypt expects ciphertext + auth_tag concatenated
    aesgcm = AESGCM(key)
    plaintext = aesgcm.decrypt(iv, ciphertext + auth_tag, None)
    return plaintext.decode("utf-8")
