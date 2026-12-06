"""Durable local per-run intent journal. Contains no document bytes or text."""
import contextlib
import fcntl
import json
import os
import pwd
import re
import stat
import tempfile
from pathlib import Path

ROOT = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".arvectum-document-decoder-v2" / "runs"
PHASES = {"prepared","creating","created","starting","removed","not_created","uncertain"}


class JournalError(RuntimeError):
    pass


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_dir(path):
    st = path.stat(follow_symlinks=False)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise JournalError("unsafe_journal_directory")


def token_ok(token):
    return isinstance(token,str) and re.fullmatch("[a-f0-9]{32}",token) is not None


def valid_state(data,token,image):
    if (type(data) is not dict or set(data)!={"schema","token","image","phase","cid"}
            or data["schema"]!="arvectum_decoder_run_intent_v1"
            or data["token"]!=token or data["image"]!=image
            or data["phase"] not in PHASES
            or (data["cid"] is not None and (not isinstance(data["cid"],str)
                 or not re.fullmatch("[a-f0-9]{64}",data["cid"])))):
        raise JournalError("journal_identity")
    return data


class Run:
    def __init__(self, directory, token, image):
        self.directory=directory
        self.token=token
        self.image=image
        self.state=None

    def read(self):
        fd=os.open(self.directory/"state.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
                raise JournalError("unsafe_journal_file")
            raw=f.read(4097)
        if len(raw)>4096:
            raise JournalError("journal_size")
        self.state=valid_state(json.loads(raw),self.token,self.image)
        return self.state

    def save(self,phase,cid=None):
        if self.state and self.state["cid"]:
            if cid is not None and cid!=self.state["cid"]:
                raise JournalError("journal_cid_change")
            cid=self.state["cid"]
        state=valid_state({"schema":"arvectum_decoder_run_intent_v1","token":self.token,
                           "image":self.image,"phase":phase,"cid":cid},self.token,self.image)
        fd,tmp=tempfile.mkstemp(prefix=".state-",dir=self.directory)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(json.dumps(state,sort_keys=True,separators=(",",":")).encode()+b"\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.directory/"state.json")
            fsync_dir(self.directory)
            self.state=state
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


@contextlib.contextmanager
def locked(token,image,*,create=False):
    if not token_ok(token):
        raise JournalError("invalid_run_token")
    try:
        ROOT.mkdir(mode=0o700)
        fsync_dir(ROOT.parent)
    except FileExistsError:
        pass
    private_dir(ROOT)
    directory=ROOT/token
    if create:
        directory.mkdir(mode=0o700)
        fsync_dir(ROOT)
    private_dir(directory)
    fd=os.open(directory/"lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
            raise JournalError("unsafe_lock")
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise JournalError("run_active") from None
        run=Run(directory,token,image)
        if create:
            run.save("prepared")
        else:
            run.read()
        yield run
    finally:
        os.close(fd)
