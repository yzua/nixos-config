#!/usr/bin/env python3
"""Offline checks of pi-re's shared process seam with harmless local Python children."""

import contextlib
import errno
import os
import signal
import socket
import stat
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "home-manager/modules/ai/pi-re"))
import process  # noqa: E402
from errors import LabError  # noqa: E402

# The leader starts a grandchild in its group that would outlive a leader-only kill,
# records its PID for the group-cleanup check, prints, then sleeps.
GROUP_CHILD = r"""
import os, subprocess, sys, time
grandchild = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(60)"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
open(sys.argv[1], "w").write(str(grandchild.pid))
print("ready", flush=True)
print("diagnostic", file=sys.stderr, flush=True)
time.sleep(float(sys.argv[2]))
"""


def alive(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state not in ("Z", "X")


def gone(pid, seconds=5):
    """Signals are asynchronous: allow the killed grandchild a moment to exit."""
    end = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.02)
    return not alive(pid)


class LinuxProcessesRunTests(unittest.TestCase):
    def test_run_merges_bounded_output_and_reports_exit_code(self):
        code, output = process.LinuxProcesses().run(
            [
                sys.executable,
                "-c",
                "import sys; print('out'); print('err', file=sys.stderr); "
                "sys.stdout.write('x' * 20000); sys.exit(3)",
            ],
            dict(os.environ),
            10,
        )
        self.assertEqual(code, 3)
        self.assertIn("out", output)
        self.assertIn("err", output)
        self.assertEqual(len(output), process.OUTPUT_BYTES)

    def test_run_deadline_is_a_timeout_lab_error(self):
        with self.assertRaises(LabError) as caught:
            process.LinuxProcesses().run(
                [sys.executable, "-c", "import time; time.sleep(5)"], dict(os.environ), 0.2
            )
        self.assertTrue(caught.exception.timeout)

    def test_terminate_refuses_changed_identity_and_ignores_exited_pid(self):
        backend = process.LinuxProcesses()
        # spawn() deliberately returns a bare PID; its Popen object is not retained.
        warnings.simplefilter("ignore", ResourceWarning)
        child = backend.spawn(
            [sys.executable, "-c", "import time; time.sleep(30)"], dict(os.environ), None
        )
        try:
            identity = backend.process(child)
            self.assertEqual(identity["session"], child)
            with self.assertRaisesRegex(LabError, "identity changed"):
                backend.terminate(child, {**identity, "start": "0"}, signal.SIGKILL)
            self.assertTrue(alive(child))
            backend.terminate(child, identity, signal.SIGKILL)
            os.waitpid(child, 0)
            self.assertIsNone(backend.process(child))
            backend.terminate(child, identity, signal.SIGKILL)  # Exited: no signal, no error.
        finally:
            with contextlib.suppress(ProcessLookupError, ChildProcessError):
                os.kill(child, signal.SIGKILL)
                os.waitpid(child, 0)


class ProcessIdentityTests(unittest.TestCase):
    def test_identity_is_persistable_and_absent_for_exited_processes(self):
        identity = process.process_identity(os.getpid())
        self.assertEqual(set(identity), {"pid", "start", "boot"})
        self.assertEqual(identity["pid"], os.getpid())
        self.assertTrue(identity["start"].isdigit())
        with process.owned_group([sys.executable, "-c", "pass"], grace=0) as proc:
            while process.child_running(proc):
                time.sleep(0.01)
            self.assertIsNone(process.process_identity(proc.pid))  # Unreaped zombie.


class OwnedGroupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def group(self, seconds, **options):
        marker = self.root / f"grandchild-{len(list(self.root.iterdir()))}"
        argv = [sys.executable, "-c", GROUP_CHILD, str(marker), str(seconds)]
        return marker, process.owned_group(argv, **options)

    def test_relay_collects_both_streams_until_exit(self):
        chunks = []
        marker, group = self.group(0, grace=0.75)
        with group as proc:
            reason = process.relay(
                proc, lambda name, data: chunks.append((name, data)), deadline=time.monotonic() + 20
            )
        self.assertIsNone(reason)
        self.assertEqual(proc.returncode, 0)
        output = {
            name: b"".join(d for n, d in chunks if n == name) for name in ("stdout", "stderr")
        }
        self.assertEqual(output, {"stdout": b"ready\n", "stderr": b"diagnostic\n"})
        # The leader exited normally; its group cleanup still retired the grandchild.
        self.assertTrue(gone(int(marker.read_text())))

    def test_deadline_and_interrupt_stop_the_whole_group(self):
        for label, options in (
            ("timeout", {"deadline": time.monotonic() + 0.5}),
            ("cancelled", {"deadline": time.monotonic() + 20, "interrupt": None}),
        ):
            with self.subTest(label=label):
                seen = []
                if "interrupt" in options:
                    options["interrupt"] = lambda: "cancelled" if seen else None
                started = time.monotonic()
                marker, group = self.group(60, grace=0.2)
                with group as proc:
                    reason = process.relay(proc, lambda n, d: seen.append(n), **options)
                self.assertEqual(reason, label)
                self.assertLess(time.monotonic() - started, 10)
                self.assertEqual(proc.returncode, -signal.SIGTERM)
                self.assertTrue(gone(int(marker.read_text())))
                self.assertTrue(proc.stdout.closed and proc.stderr.closed)

    def test_exception_inside_group_still_terminates_and_reaps(self):
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            marker, group = self.group(60, grace=0)
            with group as proc:
                process.relay(
                    proc,
                    lambda n, d: (_ for _ in ()).throw(RuntimeError("fixture")),
                    deadline=time.monotonic() + 20,
                )
        self.assertIsNotNone(proc.returncode)
        self.assertTrue(gone(int(marker.read_text())))

    def test_helper_tied_child_is_private_and_leader_is_retained_until_reaped(self):
        output = self.root / "child-file"
        with process.owned_group(
            [sys.executable, "-c", f"open({str(output)!r}, 'w').close()"],
            grace=0,
            helper_pid=os.getpid(),
        ) as proc:
            while process.child_running(proc):
                time.sleep(0.01)
            # WNOWAIT kept the exited leader as a zombie: its PID cannot be reused yet.
            self.assertTrue(Path(f"/proc/{proc.pid}").exists())
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
        self.assertFalse(Path(f"/proc/{proc.pid}").exists())

    def test_start_group_files_and_terminate_group(self):
        log = self.root / "log"
        with log.open("wb") as stream:
            proc = process.start_group(
                [sys.executable, "-c", "import time; print('x', flush=True); time.sleep(60)"],
                stdout=stream,
                stderr=stream,
            )
            try:
                self.assertEqual(os.getpgid(proc.pid), proc.pid)
                process.terminate_group(proc, grace=0.5)
            finally:
                proc.wait(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGTERM)
        with mock.patch.object(process.os, "killpg", side_effect=ProcessLookupError):
            process.terminate_group(proc, grace=0)  # Already gone: no error.


class HostBootTests(unittest.TestCase):
    def test_host_boot_reads_and_strips_current_kernel_identity(self):
        with mock.patch.object(Path, "read_text", return_value="current-host-boot\n") as read:
            self.assertEqual(process.LinuxProcesses().host_boot(), "current-host-boot")
        read.assert_called_once_with()

    def test_blank_host_boot_fails_closed(self):
        for value in ("", " \n\t"):
            with self.subTest(value=value):
                with mock.patch.object(Path, "read_text", return_value=value):
                    with self.assertRaisesRegex(LabError, "host boot identity"):
                        process.LinuxProcesses().host_boot()

    def test_inaccessible_host_boot_fails_closed_without_exposing_details(self):
        for error in (FileNotFoundError("private canary"), PermissionError("private canary")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(Path, "read_text", side_effect=error):
                    with self.assertRaisesRegex(LabError, "host boot identity") as caught:
                        process.LinuxProcesses().host_boot()
            self.assertNotIn("canary", str(caught.exception))


class PortProbeTests(unittest.TestCase):
    def test_time_wait_does_not_block_restart(self):
        # Active-close the server side so TIME_WAIT belongs to the emulator's port,
        # not the client's ephemeral port. No real SDK/ADB process is involved.
        with contextlib.ExitStack() as stack:
            listener = stack.enter_context(socket.socket())
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.settimeout(2)
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            listener.listen(1)
            client = stack.enter_context(socket.socket())
            client.settimeout(2)
            client.connect(("127.0.0.1", port))
            connection, _ = listener.accept()
            stack.enter_context(connection)
            connection.settimeout(2)
            connection.shutdown(socket.SHUT_WR)
            self.assertEqual(client.recv(1), b"")
            client.shutdown(socket.SHUT_WR)
            self.assertEqual(connection.recv(1), b"")
        # Prove that the fixture retained TIME_WAIT and catches the original probe.
        with socket.socket() as without_reuse:
            with self.assertRaises(OSError) as caught:
                without_reuse.bind(("0.0.0.0", port))
            self.assertEqual(caught.exception.errno, errno.EADDRINUSE)
        self.assertTrue(process.LinuxProcesses().port_free(port))

    def test_live_reusable_listener_still_blocks_start(self):
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            self.assertFalse(process.LinuxProcesses().port_free(listener.getsockname()[1]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
