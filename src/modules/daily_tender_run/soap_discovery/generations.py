"""Fresh observed listing generations; never infer identity from a reused URL.
The admitted CLI cycle lock serializes callers, including screening. Each new
listing has an independent queue/store and an immutable link to its predecessor.
Historical unresolved coverage is retained even if the latest listing verifies.
"""

import os
from datetime import UTC, datetime, timedelta

from src.modules.daily_tender_run.soap_discovery.full_queue import (
    FullQueue,
    checked_key,
    record,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    js,
    put,
    read,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.retry_journal import delay_seconds
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest


class GenerationQueue:
    def __init__(self, root):
        self.base = FullQueue(root)
        self.root = self.base.root

    def _root(self, k):
        return self.base._cell(k) / "generations"

    @staticmethod
    def _due(s, number):
        if s["status"] != "REVIEW" or not s.get("expired_links") or s["pending"]:
            return None
        return datetime.fromisoformat(s["expired_at_utc"]) + timedelta(
            seconds=delay_seconds(number)
        )

    def _chain(self, k, now, progress=lambda: None):
        queue = self.base
        s = queue.status(k, now=now, progress=progress)
        entries = [(queue, s)]
        root = self._root(k)
        if not os.path.lexists(root):
            return entries
        directory(root)
        for i, p in enumerate(sorted(root.iterdir(), key=lambda p: p.name), 1):
            if p.name != f"{i:08d}" or self._due(s, i - 1) is None:
                raise CollectionHold("generation_binding")
            directory(p)
            link = record(p / "generation.json")
            expected = {
                "schema": 1,
                "slice": ident(k),
                "generation": i,
                "parent_status_sha256": digest(js(s)),
                "parent_listing_sha256": digest(
                    read(queue._cell(k) / "listing-v2.json", 32 * 1024 * 1024)
                ),
            }
            if set(link) != set(expected) | {"created_at_utc"} or any(
                link.get(n) != v for n, v in expected.items()
            ):
                raise CollectionHold("generation_binding")
            at = datetime.fromisoformat(link["created_at_utc"])
            if at.utcoffset() != timedelta(0) or at < self._due(s, i - 1) or at > now:
                raise CollectionHold("generation_clock")
            queue = FullQueue(p / "store")
            s = queue.status(k, now=now, progress=progress)
            entries.append((queue, s))
        return entries

    def _combined(self, entries, now):
        latest = entries[-1][1]
        number = len(entries) - 1
        due = self._due(latest, number)
        if number == 0 and due is None:
            return latest
        result = dict(latest)
        result.update(
            generation_count=len(entries),
            latest_generation_status=latest["status"],
            historical_gaps=any(s["status"] != "VERIFIED" for _, s in entries[:-1]),
            refresh_ready=due is not None and now >= due,
            refresh_after_utc=due.isoformat() if due else None,
            generations=[{"generation": i, **s} for i, (_, s) in enumerate(entries)],
        )
        for name in (
            "documents",
            "verified",
            "partial_archives",
            "rejected_members",
            "review",
            "expired_links",
        ):
            result[name] = sum(s.get(name, 0) for _, s in entries)
        result["listed"] = (
            sum(s["listed"] for _, s in entries)
            if all(s["listed"] is not None for _, s in entries)
            else None
        )
        result["distinct"] = sum(s.get("distinct", 0) for _, s in entries)
        if number and latest["status"] == "VERIFIED":
            result["status"] = "REVIEW"
        return result

    def status(self, k, *, now=None):
        now = now or datetime.now(UTC)
        return self._combined(self._chain(k, now), now)

    def batch(
        self,
        k,
        t,
        *,
        key_file,
        clock,
        batch_size,
        before_request=lambda: True,
        progress=lambda: None,
        first_timeout_sha256=None,
        archive_only=None,
        strict_first=False,
    ):
        now = clock()
        if now.utcoffset() is None:
            raise ValueError("generation_clock")
        now = now.astimezone(UTC)
        entries = self._chain(k, now, progress)
        queue, s = entries[-1]
        number = len(entries) - 1
        due = self._due(s, number)
        if strict_first and (
            number
            or due is not None
            or first_timeout_sha256 is not None
            or archive_only is not None
            or s["status"] not in ("MISSING", "PENDING", "READY")
        ):
            raise CollectionHold("group_first_no_relist")
        if archive_only is not None and (
            number
            or due is not None
            or first_timeout_sha256 is not None
            or s["status"] != "PENDING"
        ):
            raise CollectionHold("archive_only_no_relist")
        if first_timeout_sha256 is not None and (number or due is not None):
            raise CollectionHold("timeout_resume_no_relist")
        if due is not None:
            if now < due or not before_request():
                return self._combined(entries, now)
            checked_key(key_file, self.root)
            root = self._root(k)
            if not os.path.lexists(root):
                root.mkdir(mode=0o700)
                syncdir(root.parent)
            directory(root)
            p = root / f"{number + 1:08d}"
            p.mkdir(mode=0o700)
            syncdir(root)
            put(
                p / "generation.json",
                js(
                    {
                        "schema": 1,
                        "slice": ident(k),
                        "generation": number + 1,
                        "parent_status_sha256": digest(js(s)),
                        "parent_listing_sha256": digest(
                            read(queue._cell(k) / "listing-v2.json", 32 * 1024 * 1024)
                        ),
                        "created_at_utc": now.isoformat(),
                    }
                ),
            )
            queue = FullQueue.create(p / "store")
        queue.batch(
            k,
            t,
            key_file=key_file,
            clock=clock,
            batch_size=batch_size,
            before_request=before_request,
            progress=progress,
            first_timeout_sha256=first_timeout_sha256,
            **({"archive_only": archive_only} if archive_only is not None else {}),
            **({"strict_first": True} if strict_first else {}),
        )
        now = clock()
        return self._combined(self._chain(k, now, progress), now)

    def iter_documents(self, k, *, allow_partial=False, on_reject=None):
        entries = self._chain(k, datetime.now(UTC))
        result = self._combined(entries, datetime.now(UTC))
        if not allow_partial and result["status"] != "VERIFIED":
            raise CollectionHold("queue_not_complete")
        for i, (q, _s) in enumerate(entries):

            def rejected(e, generation=i):
                if on_reject is not None:
                    on_reject({**e, "generation": generation})

            yield from q.iter_documents(
                k, allow_partial=allow_partial, on_reject=rejected
            )
