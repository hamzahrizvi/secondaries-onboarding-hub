"""Run PDF work (parse, render) in a child process (WO-9 security review): a hard wall-clock limit with kill(),
at most SLOTS at once, a memory cap on POSIX and a cap on decompressed stream bytes. The server process never
opens a PDF itself.

The child is a fresh `python -c` started with subprocess rather than multiprocessing: spawn re-imports the
parent's __main__ in the child, which made start-up depend on how the hub was launched (pytest, uvicorn, the demo
recorder, stdin). The job goes in as a pickle on stdin (the parent wrote it). The answer comes back as one tag
byte and raw bytes, never a pickle: the child has handled a hostile file, so the parent trusts nothing from it
beyond a str or bytes."""
from __future__ import annotations

import os
import pickle
import subprocess
import sys
import threading

SECONDS, SLOTS, MEMORY = 10, 2, 1 << 30
BUSY = "Busy reading other PDFs, try again shortly."
_slots = threading.BoundedSemaphore(SLOTS)
_tenants, _tenants_lock = set(), threading.Lock()  # one PDF job per tenant at a time, so no client takes both slots
LIVE: set = set()  # child processes running now
_ENV = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")  # all the child gets from the server's environment
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the folder that holds the hub package


class Busy(Exception):
    pass


def _main() -> None:
    """The child: read (sys.path, job) from stdin, run it under the caps, write (ok, result or message) to stdout."""
    # self-destruct: even if the server is hard-killed and never reaps it, the child stops just past its budget
    timer = threading.Timer(float(os.environ.get("HUB_PDF_SECONDS", SECONDS)) + 2, os._exit, (1,))
    timer.daemon = True
    timer.start()
    out = sys.stdout.buffer
    try:
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        except ImportError:
            pass  # ponytail: Windows has no RLIMIT_AS; a job object would cap memory there, the 10 s kill bounds it for now
        paths, job = pickle.loads(sys.stdin.buffer.read())
        sys.path[:0] = [p for p in paths if p not in sys.path]  # so a test's stand-in function can be found
        fn, args = pickle.loads(job)
        from hub import ingest
        ingest.cap_streams()
        r = fn(*args)
        answer = b"N" if r is None else b"B" + r if isinstance(r, bytes) else b"T" + r.encode()
    except ValueError as e:
        answer = b"E" + str(e).encode()
    except BaseException:  # MemoryError past the cap, anything pdfminer or pdfium throws
        answer = b"E" + b"Could not read the .pdf file."
    out.write(answer)
    out.flush()


def run(fn, *args, tenant: str | None = None):
    """fn(*args) in a fresh child process. Busy when SLOTS are in use or this tenant already has a job running;
    ValueError with the child's message, or "The PDF took too long to read." after SECONDS (the child is killed and
    reaped)."""
    with _tenants_lock:
        if tenant in _tenants:
            raise Busy(BUSY)
        if not _slots.acquire(blocking=False):
            raise Busy(BUSY)
        _tenants.add(tenant)
    try:
        # a minimal environment: never the session secret, LLM keys or anything else the server was given
        env = {k: os.environ[k] for k in _ENV if k in os.environ} | {"PYTHONPATH": _ROOT, "HUB_PDF_SECONDS": str(SECONDS)}
        p = subprocess.Popen([sys.executable, "-c", "from hub.pdfwork import _main; _main()"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=_ROOT)
        LIVE.add(p)
        try:
            raw, _ = p.communicate(pickle.dumps((sys.path, pickle.dumps((fn, args)))), timeout=SECONDS)
        except subprocess.TimeoutExpired:
            raise ValueError("The PDF took too long to read.") from None
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate()  # reap it: no orphan, no zombie
            LIVE.discard(p)
        tag, body = raw[:1], raw[1:]
        if tag == b"E":
            raise ValueError(body.decode(errors="replace")[:200])
        if tag == b"T":
            return body.decode()
        if tag == b"B":
            return body
        if tag == b"N" and not body:
            return None
        raise ValueError("Could not read the .pdf file.")  # the child died without answering (killed for memory, say)
    finally:
        with _tenants_lock:
            _tenants.discard(tenant)
            _slots.release()
