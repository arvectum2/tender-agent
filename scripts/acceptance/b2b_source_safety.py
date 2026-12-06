"""Bounded read-only source primitives; no external action authorization."""
from __future__ import annotations

import json
import os
import select
import signal
import stat
import subprocess
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import HTTPRedirectHandler

MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_BROWSER_BYTES = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("original source redirect refused")


class _HeadIdentity(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_head = False
        self.seen_head = False
        self.values = []
        self.children = []
        self.phase = "before_head"
        self.seen_html = False

    def _finish_head(self):
        self.in_head = False
        self.phase = "after_head"
        self.children.clear()

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            if self.phase != "before_head" or self.seen_head:
                raise ValueError("ambiguous source head identity")
            self.phase = "in_head"
            self.in_head = self.seen_head = True
            return
        if self.phase == "before_head":
            if tag == "html" and not self.seen_html:
                self.seen_html = True
            else:
                # Any content token consumes the sole admission opportunity.
                self.phase = "after_head"
            return
        if not self.in_head:
            return
        if tag in {"html", "body"}:
            self._finish_head()
            return
        # Metadata and inert containers are the only admitted direct head
        # children. Nested tokens in an inert container cannot establish identity.
        void = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                "link", "meta", "param", "source", "track", "wbr"}
        if self.children:
            if tag not in void:
                self.children.append(tag)
            return
        if tag in {"title", "script", "style", "template", "noscript"}:
            self.children.append(tag)
            return
        if tag not in {"base", "link", "meta"}:
            self._finish_head()
            return
        fields = dict(attrs)
        if tag in {"link", "meta"} and len(fields) != len(attrs):
            raise ValueError("duplicate identity attributes")
        if (tag == "link" and "canonical" in (fields.get("rel") or "").casefold().split()
                or tag == "meta" and (fields.get("property") or "").casefold() == "og:url"):
            self.values.append(fields.get("href" if tag == "link" else "content"))

    def handle_endtag(self, tag):
        if self.phase == "before_head":
            self.phase = "after_head"
        elif self.in_head:
            if tag in {"head", "html", "body"}:
                self._finish_head()
            elif self.children and self.children[-1] == tag:
                self.children.pop()
            elif not self.children:
                self._finish_head()

    def handle_data(self, data):
        if not data.strip(" \t\n\r\f"):
            return
        if self.phase == "before_head":
            self.phase = "after_head"
        elif self.in_head and not self.children:
            self._finish_head()


def verify_workspace_identity(source: str, expected_url: str) -> None:
    parser = _HeadIdentity()
    parser.feed(source)
    parser.close()
    if not parser.values or any(value != expected_url for value in parser.values):
        raise ValueError("original HTML identity missing or conflicting")


def read_bounded_json(path: Path, *, limit: int = MAX_JSON_BYTES):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError("source JSON outside bounded regular-file envelope")
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        if (len(data) != before.st_size or len(data) > limit
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError("source JSON changed or exceeded bound")
    return json.loads(data.decode("utf-8"))


def bounded_browser_stdout(args: list[str], *, timeout: float, limit: int = MAX_BROWSER_BYTES) -> str:
    deadline = time.monotonic() + timeout
    data = bytearray()
    with subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
    ) as proc:
        assert proc.stdout is not None
        success = False
        try:
            while True:
                wait = deadline - time.monotonic()
                if wait <= 0 or not select.select([proc.stdout], [], [], wait)[0]:
                    raise ValueError("browser output deadline exceeded")
                chunk = os.read(proc.stdout.fileno(), min(65536, limit - len(data) + 1))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError("browser output limit exceeded")
            if proc.wait(timeout=max(0, deadline - time.monotonic())) != 0:
                raise ValueError("browser returned error")
            result = data.decode("utf-8")
            success = True
            return result
        except subprocess.TimeoutExpired as exc:
            raise ValueError("browser output deadline exceeded") from exc
        finally:
            if not success:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
