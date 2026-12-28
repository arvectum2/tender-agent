"""Separate private append capability transport; normal IPC grant path unchanged."""

import hmac
import os
import re
import socketserver
import stat
from dataclasses import dataclass
from pathlib import Path

from . import chat_ipc as ipc
from . import chat_service as chat
from .append_policy import AppendOnlyAuthority, OwnerAppendService
from .append_schemas import APPEND_REQUEST_TYPES

WIRE = "tender.arc-append-ipc/1"
ROUTE = "/v1/tender/append"


@dataclass(frozen=True, slots=True)
class AppendPolicyCustody:
    """Exact private policy bytes, independently approved by deployment.

    Revocation or any replacement of bytes/permissions fails closed on every
    append; a caller cannot supply this path, hash or owner authorization.
    """

    path: Path
    expected_sha256: str
    verified_owner_reference: str
    historical_policy_path: Path | None = None
    historical_policy_sha256: str | None = None

    @staticmethod
    def _read_bytes(path):
        p = Path(path)
        ipc._private_dir(p.parent)
        s = p.lstat()
        if (
            p.resolve(strict=True) != p
            or not stat.S_ISREG(s.st_mode)
            or s.st_uid != os.getuid()
            or s.st_nlink != 1
            or stat.S_IMODE(s.st_mode) != 0o600
            or not 0 < s.st_size <= 16384
        ):
            raise PermissionError("exact private append policy required")

        def identity(v):
            return (
                v.st_dev,
                v.st_ino,
                v.st_mode,
                v.st_uid,
                v.st_nlink,
                v.st_size,
                v.st_mtime_ns,
                v.st_ctime_ns,
            )

        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            before = os.fstat(f.fileno())
            raw = f.read(16385)
            after = os.fstat(f.fileno())
        if (
            not identity(s)
            == identity(before)
            == identity(after)
            == identity(p.lstat())
            or len(raw) != s.st_size
        ):
            raise PermissionError("append policy custody changed")
        return raw

    def read(self):
        raw = self._read_bytes(self.path)
        if (self.historical_policy_path is None) != (
            self.historical_policy_sha256 is None
        ):
            raise PermissionError("complete private historical policy proof required")
        historical = (
            self._read_bytes(self.historical_policy_path)
            if self.historical_policy_path is not None
            else None
        )
        return AppendOnlyAuthority.from_reviewed_policy(
            raw,
            expected_sha256=self.expected_sha256,
            verified_owner_reference=self.verified_owner_reference,
            historical_policy_raw=historical,
            historical_policy_sha256=self.historical_policy_sha256,
        )

    def __call__(self, authority):
        try:
            return self.read() == authority
        except (PermissionError, OSError, ValueError, TypeError):
            return False


def request_signature(key, timestamp, nonce, raw):
    return ipc._mac(key, (WIRE, "POST", ROUTE, str(timestamp), nonce, ipc._digest(raw)))


def response_signature(key, nonce, status, raw):
    return ipc._mac(key, (WIRE, "RESPONSE", nonce, str(status), ipc._digest(raw)))


def _admitted(raw, authority):
    data = ipc.parse_wire(raw)
    if (
        type(data) is not dict
        or set(data)
        != {"schema", "operation", "request", "subject", "scopes", "policy_sha256"}
        or data["schema"] != WIRE
        or data["subject"] != authority.subject
        or data["scopes"] != ["arc:write"]
        or data["policy_sha256"] != authority.policy_sha256
        or type(data["operation"]) is not str
        or data["operation"] not in APPEND_REQUEST_TYPES
        or type(data["request"]) is not dict
    ):
        raise PermissionError("exact append envelope denied")
    return (
        data["operation"],
        data["request"],
        chat.VerifiedTransportPrincipal(authority.subject, frozenset({"arc:write"})),
    )


class _AppendHandler(ipc._Handler):
    server_version = "TenderOwnerAppendIPC/1"

    def _response_signature(self, nonce, status, raw):
        return response_signature(self.server.key, nonce, status, raw)

    def do_POST(self):
        self.close_connection = True
        try:
            if self.path != ROUTE or self.headers.get_all("Transfer-Encoding"):
                raise PermissionError("fixed append route required")
            length = self._header("Content-Length")
            if (
                not re.fullmatch(r"[1-9][0-9]{0,5}", length)
                or not 0 < int(length) <= ipc.MAX_BODY
                or self._header("Content-Type") != "application/json"
            ):
                raise ValueError("bounded JSON required")
            timestamp = self._header("X-ARC-Timestamp")
            nonce = self._header("X-ARC-Nonce")
            signature = self._header("X-ARC-Signature")
            if (
                not re.fullmatch(r"[0-9]{13}", timestamp)
                or abs(int(timestamp) - ipc._now_ms()) > ipc.SKEW_MS
                or not ipc.HEX32.fullmatch(nonce)
                or not ipc.HEX64.fullmatch(signature)
            ):
                raise PermissionError("signature shape/clock")
            raw = self.rfile.read(int(length))
            if len(raw) != int(length) or not hmac.compare_digest(
                signature, request_signature(self.server.key, timestamp, nonce, raw)
            ):
                raise PermissionError("signature mismatch")
            authority = self.server.append_service.authority
            op, req, principal = _admitted(raw, authority)
            if (
                abs(int(timestamp) - ipc._now_ms()) > ipc.SKEW_MS
                or self.server.policy_active(authority) is not True
            ):
                raise PermissionError("append policy no longer admitted")
            ipc.reserve_nonce(
                self.server.nonce_dir, nonce, int(timestamp), ipc._digest(raw)
            )
            if self.server.policy_active(authority) is not True:
                raise PermissionError("append policy revoked")
        except (ValueError, TypeError, PermissionError, OSError, RecursionError):
            self._send(403, b'{"state":"TRANSPORT_DENIED"}')
            return
        result = self.server.append_service.invoke(
            operation=op,
            request=req,
            principal=principal,
            policy_sha256=authority.policy_sha256,
        )
        try:
            encoded = chat._json_bytes(result)
            if len(encoded) > ipc.MAX_RESPONSE:
                raise ValueError("response bound")
        except (ValueError, TypeError, UnicodeError):
            encoded = chat._json_bytes(
                chat._response(
                    op, req.get("correlation_id"), "HOLD_RECONCILE_NO_REPLAY"
                )
            )
        self._send(200, encoded, nonce)


class AppendIPCServer(ipc.OwnerIPCServer):
    """Independent private socket, key and nonce custody; no approval gate."""

    def __init__(self, socket_path, nonce_dir, key, append_service, *, policy_active):
        sock = Path(socket_path)
        ipc._private_dir(sock.parent)
        self.nonce_dir = ipc._private_dir(nonce_dir)
        if (
            sock.resolve() != sock
            or len(os.fsencode(sock)) > 100
            or sock.exists()
            or sock.is_symlink()
            or type(key) is not bytes
            or len(key) != 32
            or type(append_service) is not OwnerAppendService
            or type(policy_active) is not AppendPolicyCustody
            or policy_active(append_service.authority) is not True
        ):
            raise PermissionError("exact private append service binding required")
        self.append_service = append_service
        self.policy_active = policy_active
        self.key = key
        self._path = sock
        self._socket_identity = None
        socketserver.UnixStreamServer.__init__(
            self, str(sock), _AppendHandler, bind_and_activate=False
        )
        try:
            self.server_bind()
            sock.chmod(0o600)
            s = sock.lstat()
            if (
                not stat.S_ISSOCK(s.st_mode)
                or s.st_uid != os.getuid()
                or stat.S_IMODE(s.st_mode) != 0o600
            ):
                raise PermissionError("socket custody failed")
            self._socket_identity = (s.st_dev, s.st_ino)
            self.server_activate()
        except BaseException:
            self.server_close()
            raise
