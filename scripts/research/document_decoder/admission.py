"""One local consumer flight per service UID, including interrupted launches.

No automatic removal of another run or retry after uncertain cleanup.
The durable token must be reconciled by an operator before admission resumes.
"""
import contextlib
import fcntl
import os
import stat
import uuid

from . import journal, launcher


@contextlib.contextmanager
def slot():
    root = journal.ROOT.parent
    try:
        root.mkdir(mode=0o700)
        journal.fsync_dir(root.parent)
    except FileExistsError:
        pass
    journal.private_dir(root)
    fd = os.open(root / "admission.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise journal.JournalError("unsafe_admission_lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise journal.JournalError("decoder_busy") from None
        yield root
    finally:
        os.close(fd)


def launch(metadata, original):
    launcher.v.validate_request(metadata, original)
    with slot() as root:
        marker = root / "pending"
        token = uuid.uuid4().hex
        try:
            mfd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            raise journal.JournalError("decoder_reconciliation_required") from None
        with os.fdopen(mfd, "w") as stream:
            stream.write(token + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        journal.fsync_dir(root)
        try:
            result = launcher._launch(metadata, original, 35, launcher.v.MAX_WIRE, token=token)
        except launcher.LaunchError as exc:
            if exc.receipt["cleanup"] in {"removed", "not_created"}:
                marker.unlink()
                journal.fsync_dir(root)
            raise
        # Unexpected error/process interruption leaves marker: no new create.
        marker.unlink()
        journal.fsync_dir(root)
        return result


def reconcile(token):
    """Explicit exact-token recovery; never infer success from absence alone."""
    if not journal.token_ok(token):
        raise journal.JournalError("invalid_run_token")
    with slot() as root:
        marker = root / "pending"
        fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                    or st.st_mode & 0o077 or stream.read(34) != (token + "\n").encode()):
                raise journal.JournalError("pending_token_mismatch")
        state = launcher.recover(token)
        if state["token"] != token or state["image"] != launcher.IMAGE:
            raise journal.JournalError("journal_identity")
        if state["phase"] in {"removed", "not_created"}:
            marker.unlink()
            journal.fsync_dir(root)
        return state
