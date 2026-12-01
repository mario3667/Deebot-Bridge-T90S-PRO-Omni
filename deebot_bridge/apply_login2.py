"""Spielt den login2-Fix (DeebotUniverse/client.py PR #1920) in deebot-client ein.

Der PR braucht ``rs.crypto.RsaPublicKey`` aus einer neueren deebot-client-Version.
Für 18.8.0 wird das durch eine Python-Variante auf Basis von ``cryptography`` ersetzt.
"""

import hashlib
import importlib
import inspect
import pathlib
import subprocess
import sys
import urllib.request

try:
    import cryptography  # noqa: F401
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", "cryptography==46.0.3"])

import deebot_client

COMMIT = "7b24e64f7889d81b470032c247ba572cd36f2502"
BASE = f"https://raw.githubusercontent.com/erwindouna/client.py/{COMMIT}/deebot_client/"
RS_IMPORT = "from .rs.crypto import RsaPublicKey"
# Git-Blob-Prüfsummen (SHA-1) der Dateien an diesem Commit
BLOB_SHA = {
    "authentication.py": "c3c857f704ee99f9cfadeecc892560f1c74445a1",
    "logging_filter.py": "8cd9c8a0729b0b089616081bd0a311b452d9ef41",
}


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324

RSA_COMPAT = '''"""Python-Ersatz für deebot_client.rs.crypto.RsaPublicKey (login2-Overlay)."""

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa


class RsaPublicKey:
    def __init__(self, key: rsa.RSAPublicKey) -> None:
        self._key = key

    @classmethod
    def from_der(cls, data: bytes) -> "RsaPublicKey":
        try:
            key = serialization.load_der_public_key(data)
        except Exception as ex:  # noqa: BLE001
            raise ValueError(str(ex)) from ex
        if not isinstance(key, rsa.RSAPublicKey):
            raise ValueError("Kein RSA-Schluessel")
        return cls(key)

    def encrypt_pkcs1v15(self, data: bytes) -> bytes:
        return self._key.encrypt(data, padding.PKCS1v15())
'''

target = pathlib.Path(deebot_client.__file__).parent

for name in ("authentication.py", "logging_filter.py"):
    raw = urllib.request.urlopen(BASE + name, timeout=30).read()
    assert git_blob_sha(raw) == BLOB_SHA[name], f"Prüfsumme von {name} stimmt nicht – Abbruch"
    data = raw.decode()
    if name == "authentication.py":
        assert RS_IMPORT in data, "Import von RsaPublicKey nicht gefunden"
        data = data.replace(RS_IMPORT, "from ._rsa_compat import RsaPublicKey")
    (target / name).write_text(data)
    print(f"login2-Overlay: {name} ({len(data)} Zeichen)")

(target / "_rsa_compat.py").write_text(RSA_COMPAT)
print("login2-Overlay: _rsa_compat.py")

auth = importlib.import_module("deebot_client.authentication")
params = inspect.signature(auth.Authenticator.__init__).parameters
assert "password" in params, "Overlay passt nicht: Authenticator kennt kein password="
assert hasattr(auth.Authenticator, "verify_device"), "Overlay passt nicht: verify_device fehlt"

# Selbsttest der Verschlüsselung mit einem frisch erzeugten Schlüssel
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from deebot_client._rsa_compat import RsaPublicKey

priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
der = priv.public_key().public_bytes(
    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
)
cipher = RsaPublicKey.from_der(der).encrypt_pkcs1v15(b"test")
assert priv.decrypt(cipher, padding.PKCS1v15()) == b"test"
print("login2 OK")
