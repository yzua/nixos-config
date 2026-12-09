"""Owned Linux process primitives shared by pi-re helpers; not a sandbox.

`LinuxProcesses` is the injectable seam for lab lifecycles (tests substitute a fake
with the same methods). The group helpers own one fresh process group per child:
the leader stays unreaped (WNOWAIT) until cleanup has signalled its group, so a
group ID can never be reused between verification and signal.
"""

import contextlib
import ctypes
import errno
import os
import selectors
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from errors import LabError

OUTPUT_BYTES = 16384


class LinuxProcesses:
    """Small injectable Linux process/subprocess seam for offline tests."""

    now = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)

    def run(self, argv, env, timeout, input=None):
        # Tool output remains private; diagnostics never echo arbitrary subprocess text.
        # An anonymous file avoids unbounded RAM capture and is deleted when closed.
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
            try:
                result = subprocess.run(
                    argv,
                    env=env,
                    input=input,
                    text=True,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise LabError("Android tool deadline exceeded", timeout=True) from exc
            output.seek(0)
            return result.returncode, output.read(OUTPUT_BYTES)

    def spawn(self, argv, env, log):
        return subprocess.Popen(
            argv,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ).pid

    def host_boot(self):
        try:
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            if not boot:
                raise ValueError()
            return boot
        except (OSError, ValueError) as exc:
            raise LabError("Cannot verify host boot identity") from exc

    def process(self, pid):
        try:
            proc = Path(f"/proc/{pid}")
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            if fields[0] == "Z":
                return None
            return {
                "start": fields[19],
                "session": int(fields[3]),
                "uid": proc.stat().st_uid,
                "boot": self.host_boot(),
            }
        except FileNotFoundError:
            return None
        except (OSError, ValueError, IndexError) as exc:
            raise LabError("Cannot verify emulator process identity") from exc

    def port_free(self, port):
        # Probe both families: an IPv6-only console must not evade preflight.
        for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
            try:
                with socket.socket(family) as sock:
                    # Stopped emulators leave TIME_WAIT connections. Reuse addresses,
                    # not ports: live listeners must still fail this wildcard bind.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    if family == socket.AF_INET6:
                        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    sock.bind((address, port))
            except OSError as exc:
                if family == socket.AF_INET6 and exc.errno in (errno.EAFNOSUPPORT, errno.ENODEV):
                    continue
                return False
        return True

    def terminate(self, pid, identity, sig):
        # pidfd prevents signaling a recycled PID between verification and kill.
        try:
            fd = os.pidfd_open(pid)
        except ProcessLookupError:
            return
        try:
            if self.process(pid) != identity:
                raise LabError("Emulator process identity changed; refusing signal")
            signal.pidfd_send_signal(fd, sig)
        finally:
            os.close(fd)


def process_identity(pid):
    """Persistable writer identity {pid, start, boot}; None once exited or a zombie."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        fields = text[text.rfind(")") + 2 :].split()
        if fields[0] in ("Z", "X"):
            return None  # Exited/zombie processes cannot retain a native-session writer.
        return {
            "pid": pid,
            "start": fields[19],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        }
    except FileNotFoundError:
        return None


def child_running(proc):
    # WNOWAIT retains the leader as a zombie until owned group cleanup is complete,
    # preventing PID/process-group reuse while cancellation escalates.
    return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None


def die_with_helper(parent_pid):
    os.umask(0o077)  # Pi's own native session writes must also be private.
    # Linux backstop if the helper itself is killed before it can relay cleanup.
    # This protects the direct launcher/Pi child, not arbitrary escaped descendants.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "Cannot establish child ownership")
    if os.getppid() != parent_pid:
        os.kill(os.getpid(), signal.SIGKILL)


def start_group(argv, *, helper_pid=None, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **popen):
    """Start `argv` as the leader of a fresh process group with no stdin.

    With `helper_pid`, the child is private-umasked and dies with that helper.
    """
    preexec = None if helper_pid is None else (lambda: die_with_helper(helper_pid))
    return subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
        start_new_session=True,
        preexec_fn=preexec,
        **popen,
    )


def terminate_group(proc, grace):
    """SIGTERM the owned group, wait up to `grace` seconds, then SIGKILL it. No reaping."""
    # The fresh process group belongs to this Popen only. Never find/kill by name or stale PID.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    end = time.monotonic() + grace
    while time.monotonic() < end and child_running(proc):
        time.sleep(0.025)
    # Leader has not been reaped: this group cannot have been reused.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


@contextlib.contextmanager
def owned_group(argv, *, grace, **options):
    """`start_group`, then always terminate the whole group, reap it and close pipes."""
    proc = start_group(argv, **options)
    try:
        yield proc
    finally:
        terminate_group(proc, grace)
        proc.wait()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


def relay(proc, on_chunk, *, deadline, interrupt=None):
    """Pass piped output chunks to `on_chunk(name, data)` ("stdout"/"stderr").

    Runs until the leader exits and both pipes close (returns None), until the
    monotonic `deadline` ("timeout"), or until `interrupt()` returns a reason.
    """
    with selectors.DefaultSelector() as selector:
        for stream, name in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        while selector.get_map() or child_running(proc):
            reason = interrupt() if interrupt is not None else None
            if reason:
                return reason
            if time.monotonic() >= deadline:
                return "timeout"
            for key, _ in selector.select(timeout=0.05):
                data = os.read(key.fd, 65536)
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                on_chunk(key.data, data)
    return None
