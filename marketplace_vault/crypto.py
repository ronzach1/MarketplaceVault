import hmac
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import ConfigurationError


class VaultCrypto:
    def __init__(self, master_key: bytes):
        if len(master_key) != 32:
            raise ConfigurationError("The master key must contain 32 bytes")
        material = HKDF(
            algorithm=hashes.SHA256(), length=64, salt=None, info=b"marketplace-vault/storage/v1"
        ).derive(master_key)
        self._cipher = AESGCM(material[:32])
        self._fingerprint_key = material[32:]

    def key_check(self) -> bytes:
        return hmac.digest(self._fingerprint_key, b"marketplace-vault/key-check/v1", "sha256")

    def fingerprint(self, value: str) -> bytes:
        return hmac.digest(self._fingerprint_key, b"key\0" + value.casefold().encode(), "sha256")

    def encrypt(self, value: str, associated_data: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._cipher.encrypt(nonce, value.encode(), associated_data)

    def decrypt(self, ciphertext: bytes, associated_data: bytes) -> str:
        return self._cipher.decrypt(ciphertext[:12], ciphertext[12:], associated_data).decode()


def inventory_context(item_id: str, product_id: int) -> bytes:
    return f"inventory:{item_id}:{product_id}".encode()
