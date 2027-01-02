"""Transport binaire borné, sans shell, pour la session Ctags autorisée."""

from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
from time import monotonic

from .api import MapError

MAX_LINE = 64 * 1024
MAX_OUTPUT = 32 * 1024 * 1024
REQUEST_SECONDS = 5


def _windows_job(child):
    """Un processus, 512 Mio, arrêt à la fermeture du dernier handle."""
    import ctypes as c
    from ctypes import wintypes as w

    size = c.c_size_t

    class Limits(c.Structure):
        _fields_ = [("times", c.c_int64 * 2), ("flags", w.DWORD), ("minimum", size),
                    ("maximum", size), ("active", w.DWORD), ("affinity", size),
                    ("priority", w.DWORD), ("scheduling", w.DWORD), ("io", c.c_uint64 * 6),
                    ("memory", size * 4)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    job = w.HANDLE(kernel.CreateJobObjectW(None, None))
    if not job:
        raise c.WinError(c.get_last_error())
    limits = Limits()
    limits.flags = 0x2000 | 0x100 | 0x8  # KILL_ON_JOB_CLOSE, PROCESS_MEMORY, ACTIVE_PROCESS
    limits.active = 1
    limits.memory[0] = 512 * 1024 * 1024
    if (not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, w.HANDLE(int(child._handle)))):
        error = c.get_last_error()
        kernel.CloseHandle(job)
        raise c.WinError(error)
    return lambda: kernel.CloseHandle(job)


def _limits(child):
    # Sur Linux, abaisser aussi les plafonds du fils, sans preexec_fn dans
    # l'hôte multithread. L'isolation du binaire appartient toujours à l'hôte.
    if os.name == "nt":
        return _windows_job(child)
    if os.name == "posix":
        import resource
        if hasattr(resource, "prlimit"):
            for kind, cap in ((resource.RLIMIT_AS, 512 * 1024 * 1024), (resource.RLIMIT_CPU, 60),
                              (resource.RLIMIT_CORE, 0), (resource.RLIMIT_NOFILE, 64)):
                soft, hard = resource.prlimit(child.pid, kind)
                bound = min(v for v in (soft, hard, cap) if v != resource.RLIM_INFINITY)
                resource.prlimit(child.pid, kind, (bound, bound))


class Process:
    """Un seul échange en vol. Lire et écrire sur deux fils indépendants."""

    def __init__(self, argv, cwd, deadline):
        self.argv, self.cwd, self.deadline = argv, cwd, deadline
        self.volume = 0
        self.pending = None
        self.eof = False
        self.close_job = None
        self.text_input = False

    def __enter__(self):
        env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive") if k in os.environ}
        env.update(HOME=self.cwd, USERPROFILE=self.cwd, TMPDIR=self.cwd, TEMP=self.cwd,
                   TMP=self.cwd, LC_ALL="C")
        self._start_request()
        try:
            self.child = subprocess.Popen(
                self.argv, cwd=self.cwd, env=env, shell=False, close_fds=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            raise MapError("provider_unavailable") from None
        self.pool = ThreadPoolExecutor(max_workers=2)
        try:
            self.close_job = _limits(self.child)
        except (OSError, ValueError):
            self._stop()
            raise MapError("provider_failed") from None
        return self

    def _start_request(self):
        self.until = min(self.deadline, monotonic() + REQUEST_SECONDS)
        self._remaining()

    def _remaining(self):
        seconds = self.until - monotonic()
        if seconds <= 0:
            raise MapError("provider_timeout")
        return seconds

    def _wait(self, future):
        try:
            return future.result(timeout=self._remaining())
        except TimeoutError:
            raise MapError("provider_timeout") from None
        except OSError:
            raise MapError("provider_failed") from None

    def _write(self, packet):
        self.child.stdin.write(packet)
        self.child.stdin.flush()

    def send(self, packet):
        if self.text_input:
            # La CRT Windows traduit CRLF en LF avant le comptage par Ctags.
            # Échapper le CR sur le fil restitue les octets et la taille d'origine.
            # Ctrl-Z clôt le flux et un CR final attend un octet supplémentaire.
            if b"\x1a" in packet or packet.endswith(b"\r"):
                raise MapError("provider_incompatible")
            packet = packet.replace(b"\r\n", b"\r\r\n")
        self._start_request()
        if self.pending is not None:
            self._wait(self.pending)
        self.pending = self.pool.submit(self._write, packet)

    def finish_input(self):
        if self.pending is not None:
            self._wait(self.pending)
            self.pending = None
        self._wait(self.pool.submit(self.child.stdin.close))

    def read(self):
        raw = self._wait(self.pool.submit(self.child.stdout.readline, MAX_LINE + 1))
        self.volume += len(raw)
        if len(raw) > MAX_LINE or self.volume > MAX_OUTPUT:
            raise MapError("provider_limit")
        self.eof = not raw
        return raw

    def _stop(self):
        if self.close_job is not None:
            self.close_job()
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.child.stdout.close()
        try:
            self.child.stdin.close()
        except OSError:
            pass

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._start_request()
                if not self.child.stdin.closed:
                    self.finish_input()
                if not self.eof and self.read():
                    raise MapError("provider_invalid")
                if self.child.wait(timeout=self._remaining()):
                    raise MapError("provider_failed")
        except subprocess.TimeoutExpired:
            raise MapError("provider_timeout") from None
        finally:
            self._stop()
