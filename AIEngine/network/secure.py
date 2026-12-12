"""Encrypted connections between PCs that prove who they are. No outside certificate is needed.

The server's certificate is made with the same key that signs its history, so a PC knows
whom it is talking to. The caller proves itself by signing each request for that one server.
"""
import hashlib
import http.client
import json
import os
import secrets
import socket
import ssl
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (BestAvailableEncryption, Encoding,
                                                          PrivateFormat)
from cryptography.x509.oid import NameOID

from ..bundles import BundleError
from ..ledger.history import is_sealed
from ..windows import key_folder

CALL = b"vthink call 1\0"
MB = 1024 * 1024
ANSWER_SECONDS = 30  # for a whole answer, not only for each part of it
SLOWEST = 100 * 1024  # bytes per second that a file must reach


class PeerError(Exception):
    """Another PC could not be reached, or was not the expected one."""


def server_context(ledger) -> ssl.SSLContext:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "VThink.SI")])
    key = ledger.secret_key
    certificate = x509.CertificateBuilder().subject_name(name).issuer_name(name) \
        .public_key(key.public_key()).serial_number(x509.random_serial_number()) \
        .not_valid_before(datetime(2026, 1, 1)).not_valid_after(datetime(2099, 1, 1)) \
        .sign(key, None)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    # Python reads keys only from a file. It is encrypted, and exists only for this moment.
    password = secrets.token_bytes(32).hex().encode()
    key_folder().mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(dir=key_folder())
    try:
        with open(handle, "wb") as output:
            output.write(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8,
                                           BestAvailableEncryption(password)))
            output.write(certificate.public_bytes(Encoding.PEM))
        context.load_cert_chain(path, password=password)
    finally:
        Path(path).unlink(missing_ok=True)
    return context


def sign_call(ledger, server: str, path: str, body: bytes) -> dict[str, str]:
    return {"X-VThink-Key": ledger.me,
            "X-VThink-Signature": ledger.seal(_call(server, path, body), CALL)}


def caller(ledger, headers, path: str, body: bytes) -> str | None:
    """The key of the PC that sent a request, or None when it did not prove it."""
    key, signature = headers.get("X-VThink-Key", ""), headers.get("X-VThink-Signature", "")
    return key if is_sealed(key, _call(ledger.me, path, body), signature, CALL) else None


def _call(server: str, path: str, body: bytes) -> str:
    return f"{server} {path} {hashlib.sha256(body).hexdigest()}"


class Peer:
    """One connection to another PC. With key, only the PC that holds it is accepted."""
    def __init__(self, ledger, host: str, port: int, key: str | None = None, timeout: float = 10,
                 own_port: int | None = None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        # There is no certificate authority. The key itself is compared below instead.
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        self.ledger, self.own_port = ledger, own_port
        self._http = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
        try:
            plain = socket.create_connection((host, port), timeout)
            self._http.sock = context.wrap_socket(plain, do_handshake_on_connect=False)
            with self._in_time():
                self._http.sock.do_handshake()
            certificate = x509.load_der_x509_certificate(self._http.sock.getpeercert(True))
            public = certificate.public_key()
        except (OSError, ValueError) as error:
            self.close()
            raise PeerError("The other PC could not be reached.") from error
        self.key = public.public_bytes_raw().hex() if isinstance(public, Ed25519PublicKey) else ""
        if not self.key or key not in (None, self.key):
            self.close()
            raise PeerError("Another PC answered at this address.")

    def ask(self, path: str, message: dict, limit: int = 20 * MB) -> dict:
        reply = self._send(path, message)
        try:
            with self._in_time():
                data = reply.read(limit + 1)
            if len(data) > limit:
                raise ValueError
            answer = json.loads(data)
            if not isinstance(answer, dict):
                raise ValueError
            return answer
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            raise PeerError("The other PC sent an answer that cannot be read.") from error

    def fetch(self, path: str, message: dict, target: Path, limit: int) -> None:
        reply, size, started = self._send(path, message), 0, time.monotonic()
        try:
            with open(target, "wb") as output:
                while chunk := reply.read1(MB):
                    size += len(chunk)
                    if time.monotonic() - started > ANSWER_SECONDS + size / SLOWEST:
                        raise PeerError("The other PC sends too slowly.")
                    if size > limit:
                        raise PeerError("The other PC sent a file that is too large.")
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
        except (OSError, http.client.HTTPException) as error:
            raise PeerError("The connection ended before the file was complete.") from error

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def _in_time(self):
        """Cut the connection when the whole step takes too long. The normal time limit starts
        again with every byte, so a PC could hold us for hours by sending one at a time."""
        line = self._http.sock

        def cut():
            try:
                socket.socket.shutdown(line, socket.SHUT_RDWR)
            except (OSError, AttributeError, TypeError):
                pass  # already closed
        timer = threading.Timer(ANSWER_SECONDS, cut)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()

    def _send(self, path: str, message: dict) -> http.client.HTTPResponse:
        body = json.dumps(message).encode()
        try:
            with self._in_time():
                self._http.request("POST", path, body, {
                    "Content-Type": "application/json",
                    **({"X-VThink-Port": str(self.own_port)} if self.own_port else {}),
                    **sign_call(self.ledger, self.key, path, body)})
                reply = self._http.getresponse()
                if reply.status == 200:
                    return reply
                problem = json.loads(reply.read(10_000)).get("error")
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as error:
            self.close()
            raise PeerError("The other PC did not answer.") from error
        raise BundleError(problem[:300] if isinstance(problem, str)
                          else "The other PC refused the request.")
