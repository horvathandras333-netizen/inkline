"""Who this PC is, and which phones it knows.

The certificate is made on the first start and stays. A phone pins its
fingerprint, so a lost certificate means pairing again. Of a phone's token only
the SHA-256 is kept.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import socket
import ssl
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from inkline.protocol import MAX_TEXT_BYTES

CERTIFICATE, KEY, PHONES = "inkline-cert.pem", "inkline-key.pem", "paired-phones.json"
# A virus scanner or a backup can hold a file for a moment.
TRIES, WAIT_S = 10, 0.2
LIFETIME = datetime.timedelta(days=365 * 30)


class Identity:
    """The certificate of this PC, in `folder`. Made if there is none that works. If another
    program holds one of the two files, that is an `OSError`, and both stay as they are."""

    replaced = False
    """Whether there was one before, or a part of it. No paired phone knows the new one."""

    def __init__(self, folder: Path) -> None:
        self._files = folder / CERTIFICATE, folder / KEY
        folder.mkdir(parents=True, exist_ok=True)
        try:
            certificate = self._load_patiently()
        except (FileNotFoundError, ValueError):
            self.replaced = any(file.exists() for file in self._files)
            certificate = _make(*self._files)
        self.fingerprint = certificate.fingerprint(hashes.SHA256()).hex()

    def _load_patiently(self) -> x509.Certificate:
        for _ in range(TRIES - 1):
            try:
                return self._load()
            except FileNotFoundError:
                raise
            except OSError:
                time.sleep(WAIT_S)
        return self._load()

    def _load(self) -> x509.Certificate:
        """The certificate, or an error if one of the two files is no use."""
        certificate = x509.load_pem_x509_certificate(self._files[0].read_bytes())
        key = serialization.load_pem_private_key(self._files[1].read_bytes(), None)
        if key.public_key() != certificate.public_key():
            raise ValueError("the key does not belong to the certificate")
        return certificate

    def tls(self) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(*self._files)
        return context


def _make(certificate_file: Path, key_file: Path) -> x509.Certificate:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Inkline")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + LIFETIME)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    _write(
        key_file,
        key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
    )  # fmt: skip
    _write(certificate_file, certificate.public_bytes(pem))
    return certificate


def pc_name(wanted: str = "") -> str:
    """The name phones see, cut to what fits into a message."""
    return short_name(wanted or socket.gethostname() or "PC")


def short_name(name: str) -> str:
    """At most 64 bytes, and nothing that could upset a line of text."""
    printable = "".join(c for c in name if c.isprintable()).strip()
    return printable.encode()[:MAX_TEXT_BYTES].decode(errors="ignore")


@dataclass(frozen=True, slots=True)
class Phone:
    phone_id: str
    name: str
    token_sha256: str


class Phones:
    """The paired phones. `problem` says why the file could not be read or written."""

    def __init__(self, folder: Path) -> None:
        self._file = folder / PHONES
        self.problem: str | None = None
        self._phones: dict[str, Phone] = {}
        try:
            for entry in json.loads(self._file.read_text(encoding="utf-8")):
                phone = Phone(**entry)
                self._phones[phone.phone_id] = phone
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as error:
            self.problem = f"{self._file} can't be read ({error}). Pair your phone again."

    def all(self) -> list[Phone]:
        return list(self._phones.values())

    def knows(self, phone_id: str, token: str) -> bool:
        phone = self._phones.get(phone_id)
        return phone is not None and hmac.compare_digest(phone.token_sha256, _sha256(token))

    def add(self, phone_id: str, name: str, token: str) -> None:
        """Raises OSError if it can't be kept."""
        self._save({**self._phones, phone_id: Phone(phone_id, name, _sha256(token))})

    def remove(self, phone_id: str) -> None:
        self._save({i: phone for i, phone in self._phones.items() if i != phone_id})

    def _save(self, phones: dict[str, Phone]) -> None:
        entries = [asdict(phone) for phone in phones.values()]
        _write(self._file, json.dumps(entries, indent=2).encode())
        self._phones = phones


def _sha256(token: str) -> str:
    return hashlib.sha256(bytes.fromhex(token)).hexdigest()


def _write(file: Path, data: bytes) -> None:
    """All of it or nothing, also if the power fails."""
    unfinished = file.with_name(file.name + ".tmp")
    with unfinished.open("wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    unfinished.replace(file)
