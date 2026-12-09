"""Private immutable listing index; encrypt URLs individually, no aggregate cap.
Trusted cooperative store lock required. SQLite stores hashes, ordinals and
AEAD ciphertext, never URLs or key bytes. No network or production DB.
"""

import hashlib
import os
import sqlite3
from contextlib import closing, contextmanager
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.modules.daily_tender_run.soap_discovery.official_transport import origin
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.streaming import hash_stream, open_blob


def sha(b):
    return hashlib.sha256(b).hexdigest()


def aad(intent, i, h):
    return intent + js({"index": i, "url_sha256": h})


@contextmanager
def reader(path):
    # The caller verifies the whole-file digest under the cooperative lock.
    with open_blob(path):
        try:
            with closing(
                sqlite3.connect(
                    "file:" + quote(str(path), safe="/") + "?mode=ro&immutable=1",
                    uri=True,
                )
            ) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                yield db
        except sqlite3.Error:
            raise CollectionHold("listing_index_invalid") from None


def create(path, intent, key, produce, space=lambda: True, progress=lambda: None):
    if not space():
        raise CollectionHold("disk_admission")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    os.close(fd)
    listed = 0
    distinct = 0
    cipher = AESGCM(key)
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA temp_store=FILE")
            db.execute(
                "CREATE TABLE tasks (idx INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, sealed BLOB NOT NULL)"
            )
            db.execute(
                "CREATE TABLE occurrences (idx INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES tasks(idx))"
            )
            db.execute("BEGIN")

            def append(url):
                nonlocal listed, distinct
                if type(url) is not str or not url:
                    raise CollectionHold("listing_invalid")
                origin(url)
                if not space():
                    raise CollectionHold("disk_admission")
                raw = url.encode()
                h = sha(raw)
                row = db.execute("SELECT idx FROM tasks WHERE hash=?", (h,)).fetchone()
                if row is None:
                    distinct += 1
                    idx = distinct
                    nonce = os.urandom(12)
                    sealed = nonce + cipher.encrypt(nonce, raw, aad(intent, idx, h))
                    db.execute("INSERT INTO tasks VALUES (?,?,?)", (idx, h, sealed))
                else:
                    idx = row[0]
                listed += 1
                db.execute("INSERT INTO occurrences VALUES (?,?)", (listed, idx))
                progress()

            produce(append)
            if not listed:
                raise CollectionHold("listing_invalid")
            db.commit()
        with open_blob(path) as f:
            os.fsync(f.fileno())
            h = hash_stream(f, progress)
        syncdir(path.parent)
    except sqlite3.Error:
        raise CollectionHold("listing_index_invalid") from None
    return {
        "schema": 2,
        "intent_sha256": sha(intent),
        "listed_count": listed,
        "distinct_count": distinct,
        "sealed_sha256": h,
    }


def validate(path, m, intent, progress=lambda: None):
    with open_blob(path) as f:
        if hash_stream(f, progress) != m["sealed_sha256"]:
            raise CollectionHold("sealed_listing_binding")
    with reader(path) as db:
        n = 0
        for i, h, sealed in db.execute(
            "SELECT idx,hash,sealed FROM tasks ORDER BY idx"
        ):
            n += 1
            if (
                i != n
                or type(h) is not str
                or len(h) != 64
                or any(c not in "0123456789abcdef" for c in h)
                or type(sealed) is not bytes
                or len(sealed) < 29
            ):
                raise CollectionHold("listing_binding")
            progress()
        if n != m["distinct_count"]:
            raise CollectionHold("listing_binding")
        n = 0
        next_task = 1
        for i, task in db.execute("SELECT idx,task FROM occurrences ORDER BY idx"):
            n += 1
            if i != n or not 1 <= task <= m["distinct_count"] or task > next_task:
                raise CollectionHold("listing_binding")
            if task == next_task:
                next_task += 1
            progress()
        if (
            n != m["listed_count"]
            or next_task != m["distinct_count"] + 1
            or m["intent_sha256"] != sha(intent)
        ):
            raise CollectionHold("listing_binding")


def hashes(path):
    with reader(path) as db:
        yield from db.execute("SELECT idx,hash FROM tasks ORDER BY idx")


def hash_at(path, i):
    with reader(path) as db:
        row = db.execute("SELECT hash FROM tasks WHERE idx=?", (i,)).fetchone()
        if row is None:
            raise CollectionHold("listing_binding")
        return row[0]


class URLs:
    def __init__(self, path, intent, key, progress=lambda: None):
        self.path = path
        self.intent = intent
        self.cipher = AESGCM(key)
        # Authenticate every distinct URL before permitting any source call.
        with reader(path) as db:
            for i, h, sealed in db.execute(
                "SELECT idx,hash,sealed FROM tasks ORDER BY idx"
            ):
                self._decrypt(i, h, sealed)
                progress()

    def _decrypt(self, i, h, sealed):
        try:
            raw = self.cipher.decrypt(sealed[:12], sealed[12:], aad(self.intent, i, h))
            url = raw.decode("utf8")
        except (InvalidTag, ValueError, TypeError):
            raise CollectionHold("sealed_listing_invalid") from None
        if sha(raw) != h:
            raise CollectionHold("listing_binding")
        origin(url)
        return url

    def __getitem__(self, zero_index):
        with reader(self.path) as db:
            row = db.execute(
                "SELECT idx,hash,sealed FROM tasks WHERE idx=?", (zero_index + 1,)
            ).fetchone()
            if row is None:
                raise CollectionHold("listing_binding")
            return self._decrypt(*row)
