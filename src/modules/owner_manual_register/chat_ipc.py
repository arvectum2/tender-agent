"""Private fixed AF_UNIX transport for the authenticated ARC owner gateway.

No TCP, public router, generic executor, DB URL, or key generation. The trusted
deployment composition supplies exact owner service, independent IPC key and
private durable nonce directory. Signed application responses bind request nonce.
"""

import ctypes
import hashlib
import hmac
import json
import os
import re
import socket
import socketserver
import stat
import struct
import sys
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from .chat_schemas import COVERAGE_RECEIPT_READ_OPERATION, REQUEST_TYPES, WRITES
from .chat_service import (
    ChatTenderService,
    VerifiedTransportPrincipal,
    _json_bytes,
    _response,
    _sha,
)

WIRE = "tender.arc-ipc/1"
ROUTE = "/v1/tender/invoke"
MAX_BODY = 64 * 1024
MAX_RESPONSE = 2 * 1024 * 1024
SKEW_MS = 30_000
MAX_APPROVAL_TTL_MS = 300_000
SAFE_JSON_INT = (1 << 53) - 1
HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class _VerifiedApproval:
    subject: str
    operation: str
    request_sha256: str
    approval_id: str
    expires_at: int


def _now_ms():
    return time.time_ns() // 1_000_000


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _mac(key, lines):
    return hmac.new(key, "\n".join(lines).encode("ascii"), hashlib.sha256).hexdigest()


def request_signature(key, timestamp, nonce, raw):
    return _mac(key, (WIRE, "POST", ROUTE, str(timestamp), nonce, _digest(raw)))


def response_signature(key, nonce, status, raw):
    return _mac(key, (WIRE, "RESPONSE", nonce, str(status), _digest(raw)))


def _unique_pairs(rows):
    out = {}
    for k, v in rows:
        if k in out or not k.isascii():
            raise ValueError("duplicate or unsupported JSON key")
        out[k] = v
    return out


def _integer(value):
    n = int(value)
    if not -SAFE_JSON_INT <= n <= SAFE_JSON_INT:
        raise ValueError("integer outside interoperable range")
    return n


def _reject_number(_):
    raise ValueError("decimal values require typed strings")


def parse_wire(raw):
    return json.loads(
        raw.decode("utf-8", errors="strict"),
        object_pairs_hook=_unique_pairs,
        parse_int=_integer,
        parse_float=_reject_number,
        parse_constant=_reject_number,
    )


def _private_dir(path):
    p = Path(path)
    s = p.lstat()
    if (
        not p.is_absolute()
        or p.resolve(strict=True) != p
        or not stat.S_ISDIR(s.st_mode)
        or s.st_uid != os.getuid()
        or stat.S_IMODE(s.st_mode) != 0o700
    ):
        raise PermissionError("private canonical directory required")
    return p


def read_private_key(path):
    p = Path(path)
    _private_dir(p.parent)
    s = p.lstat()
    if (
        p.resolve(strict=True) != p
        or not stat.S_ISREG(s.st_mode)
        or s.st_uid != os.getuid()
        or s.st_nlink != 1
        or stat.S_IMODE(s.st_mode) != 0o600
        or s.st_size != 32
    ):
        raise PermissionError("exact private IPC key required")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        before = os.fstat(f.fileno())
        b = f.read(33)
        after = os.fstat(f.fileno())
    end = p.lstat()

    def pin(x):
        return (
            x.st_dev,
            x.st_ino,
            x.st_size,
            x.st_mtime_ns,
            x.st_ctime_ns,
            x.st_mode,
            x.st_uid,
            x.st_nlink,
        )

    if not pin(s) == pin(before) == pin(after) == pin(end) or len(b) != 32:
        raise PermissionError("IPC key identity changed")
    return b


def _reserve(directory, name, timestamp, body_sha):
    if not re.fullmatch(
        r"(?:nonce-[0-9a-f]{32}|approval-[0-9a-f]{64})", name
    ) or not HEX64.fullmatch(body_sha):
        raise ValueError("claim identity")
    root = _private_dir(directory)
    # Never overwrite a prior claim, including after process restart. No raw
    # request, approval envelope, key, or owner record is persisted here.
    fd = os.open(
        root / name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(fd, "wb") as f:
        f.write(_json_bytes({"timestamp": timestamp, "body_sha256": body_sha}))
        f.flush()
        os.fsync(f.fileno())
    parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def reserve_nonce(directory, nonce, timestamp, body_sha):
    _reserve(directory, "nonce-" + nonce, timestamp, body_sha)


def reserve_approval(directory, grant, timestamp, body_sha):
    # Gateway's approval ID is deterministic for exact args. A separately
    # approved new grant has a new expiry; consuming the pair is defense in
    # depth against reuse of the same approved instance with a fresh nonce.
    name = "approval-" + _sha([grant.approval_id, grant.expires_at])
    _reserve(directory, name, timestamp, body_sha)


def _peer_uid(sock):
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.getpeereid
        fn.argtypes = [
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        fn.restype = ctypes.c_int
        uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
        if fn(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
            raise PermissionError("peer credential lookup failed")
        return uid.value
    if sys.platform.startswith("linux") and hasattr(socket, "SO_PEERCRED"):
        b = sock.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        _, uid, _ = struct.unpack("3i", b)
        return uid
    raise PermissionError("peer credential lookup unsupported")


def authorize_ipc_write(principal, operation, request_sha, grant):
    return (
        type(principal) is VerifiedTransportPrincipal
        and type(grant) is _VerifiedApproval
        and grant.subject == principal.subject
        and grant.operation == operation
        and hmac.compare_digest(grant.request_sha256, request_sha)
        and grant.expires_at > _now_ms()
    )


def _admitted(
    raw,
    *,
    expected_subject,
    now_ms,
    read_only_fallback=False,
    coverage_receipt_read_enabled=False,
):
    data = parse_wire(raw)
    if (
        type(data) is not dict
        or set(data)
        != {"schema", "operation", "request", "subject", "scopes", "approval"}
        or data["schema"] != WIRE
        or data["subject"] != expected_subject
    ):
        raise PermissionError("IPC envelope denied")
    op = data["operation"]
    request = data["request"]
    if type(op) is not str or op not in REQUEST_TYPES or type(request) is not dict:
        raise ValueError("IPC operation")
    # Fail before parsing/consuming a grant or registering the request nonce.
    # The server's fallback mode is selected by trusted deployment, never wire.
    if read_only_fallback and op in WRITES:
        raise PermissionError("fallback write denied")
    if op == COVERAGE_RECEIPT_READ_OPERATION and (
        coverage_receipt_read_enabled is not True or read_only_fallback
    ):
        raise PermissionError("native coverage receipt read not admitted")
    scope = "arc:write" if op in WRITES else "arc:read"
    if data["scopes"] != [scope]:
        raise PermissionError("IPC scope denied")
    approval = data["approval"]
    grant = None
    if op in WRITES:
        if (
            type(approval) is not dict
            or set(approval)
            != {"operation", "request_sha256", "approval_id", "expires_at"}
            or approval["operation"] != op
            or type(approval["request_sha256"]) is not str
            or not HEX64.fullmatch(approval["request_sha256"])
            or type(approval["approval_id"]) is not str
            or not HEX64.fullmatch(approval["approval_id"])
            or type(approval["expires_at"]) is not int
            or not now_ms < approval["expires_at"] <= now_ms + MAX_APPROVAL_TTL_MS
        ):
            raise PermissionError("exact approval missing")
        actual = _sha(request)
        approval_id = _sha({"subject": expected_subject, "name": op, "args": request})
        if not hmac.compare_digest(
            actual, approval["request_sha256"]
        ) or not hmac.compare_digest(approval_id, approval["approval_id"]):
            raise PermissionError("approval request mismatch")
        grant = _VerifiedApproval(
            expected_subject, op, actual, approval_id, approval["expires_at"]
        )
    elif approval is not None:
        raise PermissionError("read must not contain grant")
    return (
        op,
        request,
        VerifiedTransportPrincipal(expected_subject, frozenset({scope})),
        grant,
    )


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TenderOwnerIPC/1"
    sys_version = ""

    def log_message(self, fmt, *args):
        # No request payload, headers, secrets or private procurement details.
        return

    def _header(self, name):
        items = self.headers.get_all(name)
        if not items or len(items) != 1:
            raise ValueError("single header required")
        return items[0]

    def _response_signature(self, nonce, status, raw):
        return response_signature(self.server.key, nonce, status, raw)

    def _send(self, status, raw, nonce=None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        if nonce is not None:
            self.send_header(
                "X-ARC-Response-Signature",
                self._response_signature(nonce, status, raw),
            )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def send_error(self, code, message=None, explain=None):
        self._send(code, b'{"state":"TRANSPORT_DENIED"}')

    def do_POST(self):
        self.close_connection = True
        try:
            if self.path != ROUTE or self.headers.get_all("Transfer-Encoding"):
                raise PermissionError("fixed route required")
            length = self._header("Content-Length")
            if (
                not re.fullmatch(r"[1-9][0-9]{0,5}", length)
                or not 0 < int(length) <= MAX_BODY
            ):
                raise ValueError("bounded request required")
            if self._header("Content-Type") != "application/json":
                raise ValueError("JSON content type required")
            timestamp = self._header("X-ARC-Timestamp")
            nonce = self._header("X-ARC-Nonce")
            signature = self._header("X-ARC-Signature")
            now = _now_ms()
            if (
                not re.fullmatch(r"[0-9]{13}", timestamp)
                or abs(int(timestamp) - now) > SKEW_MS
                or not HEX32.fullmatch(nonce)
                or not HEX64.fullmatch(signature)
            ):
                raise PermissionError("timestamp or signature shape")
            raw = self.rfile.read(int(length))
            if len(raw) != int(length) or not hmac.compare_digest(
                signature, request_signature(self.server.key, timestamp, nonce, raw)
            ):
                raise PermissionError("signature mismatch")
            op, request, principal, grant = _admitted(
                raw,
                expected_subject=self.server.owner_service.binding.subject,
                now_ms=_now_ms(),
                read_only_fallback=self.server.read_only_fallback,
                coverage_receipt_read_enabled=self.server.coverage_receipt_read_enabled,
            )
            if abs(int(timestamp) - _now_ms()) > SKEW_MS:
                raise PermissionError("request expired")
            reserve_nonce(self.server.nonce_dir, nonce, int(timestamp), _digest(raw))
            if grant is not None:
                reserve_approval(
                    self.server.nonce_dir, grant, int(timestamp), _digest(raw)
                )
        except (ValueError, TypeError, PermissionError, OSError, RecursionError):
            self._send(403, b'{"state":"TRANSPORT_DENIED"}')
            return
        result = self.server.owner_service.invoke(
            operation=op, request=request, principal=principal, approval=grant
        )
        try:
            encoded = _json_bytes(result)
            if len(encoded) > MAX_RESPONSE:
                raise ValueError("response bound")
        except (ValueError, TypeError, UnicodeError):
            # A writer may already have committed; never describe this as a
            # failed mutation or instruct retry. Reads require a narrower view.
            result = _response(
                op,
                request.get("correlation_id"),
                "HOLD_RECONCILE_NO_REPLAY" if op in WRITES else "CONFLICT",
                None if op in WRITES else {"reason": "RESPONSE_BOUND"},
            )
            encoded = _json_bytes(result)
        self._send(200, encoded, nonce)


class OwnerIPCServer(socketserver.UnixStreamServer):
    """One private local receiver; does not listen on a network interface."""

    def __init__(self, socket_path, nonce_dir, key, owner_service):
        sock = Path(socket_path)
        _private_dir(sock.parent)
        self.nonce_dir = _private_dir(nonce_dir)
        if (
            sock.resolve() != sock
            or len(os.fsencode(sock)) > 100
            or sock.exists()
            or sock.is_symlink()
            or type(key) is not bytes
            or len(key) != 32
            or type(owner_service) is not ChatTenderService
            or (
                owner_service.read_only_fallback
                and owner_service.authorize_write is not None
            )
            or (
                not owner_service.read_only_fallback
                and owner_service.authorize_write is not authorize_ipc_write
            )
        ):
            raise PermissionError("private exact service socket binding required")
        self.owner_service = owner_service
        self.read_only_fallback = owner_service.read_only_fallback
        self.coverage_receipt_read_enabled = owner_service.coverage_receipt_read_enabled
        self.key = key
        self._path = sock
        self._socket_identity = None
        super().__init__(str(sock), _Handler, bind_and_activate=False)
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

    def get_request(self):
        request, address = super().get_request()
        try:
            if _peer_uid(request) != os.getuid():
                raise PermissionError("local peer owner denied")
            request.settimeout(30)
            return request, address
        except BaseException:
            request.close()
            raise

    def server_close(self):
        super().server_close()
        try:
            s = self._path.lstat()
            if (
                self._socket_identity == (s.st_dev, s.st_ino)
                and s.st_uid == os.getuid()
                and stat.S_ISSOCK(s.st_mode)
            ):
                self._path.unlink()
        except FileNotFoundError:
            pass
