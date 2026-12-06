"""Bounded full-duplex local subprocess transport for the LAB launcher."""
import os
import selectors
import subprocess
import time


class TransportError(RuntimeError):
    pass


def exchange(argv, payload, deadline, *, out_cap, err_cap):
    """Do not buffer subprocess output beyond the declared caps."""
    if type(payload) is not bytes or min(out_cap, err_cap) < 0:
        raise ValueError("transport bounds")
    if deadline <= time.monotonic():
        raise TransportError("deadline")
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, close_fds=True)
    offset = 0
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    caps = {"stdout": out_cap, "stderr": err_cap}
    try:
        with selectors.DefaultSelector() as sel:
            for pipe, name in ((p.stdout, "stdout"), (p.stderr, "stderr")):
                os.set_blocking(pipe.fileno(), False)
                sel.register(pipe, selectors.EVENT_READ, name)
            if payload:
                os.set_blocking(p.stdin.fileno(), False)
                sel.register(p.stdin, selectors.EVENT_WRITE, "stdin")
            else:
                p.stdin.close()
            while sel.get_map():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TransportError("deadline")
                events = sel.select(left)
                if not events:
                    raise TransportError("deadline")
                for key, _ in events:
                    pipe, name = key.fileobj, key.data
                    if name == "stdin":
                        try:
                            n = os.write(pipe.fileno(), memoryview(payload)[offset:offset+65536])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            sel.unregister(pipe)
                            pipe.close()
                            continue
                        offset += n
                        if offset == len(payload):
                            sel.unregister(pipe)
                            pipe.close()
                    else:
                        buf = buffers[name]
                        try:
                            chunk = os.read(pipe.fileno(), min(65536, caps[name]-len(buf)+1))
                        except BlockingIOError:
                            continue
                        if not chunk:
                            sel.unregister(pipe)
                            pipe.close()
                        elif len(buf)+len(chunk) > caps[name]:
                            raise TransportError(name+"_limit")
                        else:
                            buf.extend(chunk)
        left = deadline-time.monotonic()
        if left <= 0:
            raise TransportError("deadline")
        try:
            rc = p.wait(timeout=left)
        except subprocess.TimeoutExpired:
            raise TransportError("deadline") from None
        if offset != len(payload) and rc == 0:
            raise TransportError("incomplete_input")
        return rc, bytes(buffers["stdout"]), bytes(buffers["stderr"])
    finally:
        # This is only our local subprocess. Container teardown is the
        # responsibility of the caller, not equivalent to killing the CLI.
        if p.returncode is None:
            p.kill()
            p.wait(timeout=2)
        for pipe in (p.stdin,p.stdout,p.stderr):
            if not pipe.closed:
                pipe.close()
