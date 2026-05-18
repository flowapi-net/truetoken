import base64
import hashlib

from cryptography.fernet import Fernet
from truetoken.settings import settings


def _key_material():
    configured = settings.TRUETOKEN_FERNET_KEY
    if configured:
        return configured.encode("utf-8")
    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_api_key(api_key):
    return Fernet(_key_material()).encrypt(api_key.encode("utf-8")).decode("utf-8")


def decrypt_api_key(encrypted_api_key):
    return Fernet(_key_material()).decrypt(encrypted_api_key.encode("utf-8")).decode("utf-8")
