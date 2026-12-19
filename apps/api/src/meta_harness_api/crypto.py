"""Encryption for stored credentials (invariant 7: they stay in the control
plane). Keys are sealed before they reach the database and opened only at the
moment of a call."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

DEV_KEY_SEED = "development only - set SECRETS_KEY in any real deployment"


class Vault:
    def __init__(self, key: str | None) -> None:
        # A missing key falls back to a fixed development key, like the
        # development passwords in the Compose file.
        material = key or base64.urlsafe_b64encode(hashlib.sha256(DEV_KEY_SEED.encode()).digest())
        self._fernet = Fernet(material)

    def seal(self, secret: str) -> str:
        return self._fernet.encrypt(secret.encode()).decode()

    def open(self, sealed: str) -> str:
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken:
            raise ValueError("a stored credential cannot be opened with this SECRETS_KEY") from None
