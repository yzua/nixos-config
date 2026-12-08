#!/usr/bin/env python3
"""Run generated tmux settings in an isolated server: hyperlinks and quoted reloads."""

import fcntl
import os
import pty
import select
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

import nixeval


class TmuxConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("tmux"):
            raise RuntimeError("Managed tmux is required for generated-config validation")
        cls.temporary = tempfile.TemporaryDirectory(prefix="tmux-config-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.config_home = cls.root / "config with $dollar and 'quote"
        # tmux settings are shared; check one explicitly named output with a custom XDG path.
        cls.generated = nixeval.evaluate(
            """
  home = flake.homeConfigurations.${builtins.getEnv "CONFIG_TEST_OUTPUT"};
  custom = home.extendModules { modules = [{ xdg.configHome = builtins.getEnv "CONFIG_TEST_HOME"; }]; };
in { tmux = custom.config.programs.tmux.extraConfig; }
""",
            {
                "CONFIG_TEST_OUTPUT": nixeval.output_names("homeConfigurations")[0],
                "CONFIG_TEST_HOME": str(cls.config_home),
            },
        )

    def test_tmux_preserves_ghostty_labelled_web_and_file_links(self):
        # Exercise tmux's actual terminal output, not capture-pane (which can
        # retain link metadata even when tmux strips it before Ghostty sees it).
        with tempfile.TemporaryDirectory(prefix="tmux-links-test-") as temporary:
            root = Path(temporary)
            command = ["tmux", "-S", str(root / "tmux.sock")]
            env = {
                key: value
                for key, value in os.environ.items()
                if key not in {"TMUX", "TMUX_PANE"} and not key.startswith("HERDR_")
            }
            env.update(HOME=str(root), TERM="xterm-ghostty")
            config = root / "tmux.conf"
            config.write_text(self.generated["tmux"] + "\nset -g mouse on\n")
            urls = ("https://example.com/issue/386", (root / "file with spaces.txt").as_uri())
            payload = (
                "".join(
                    f"\x1b]8;;{url}\x1b\\Label {index}\x1b]8;;\x1b\\\r\n"
                    for index, url in enumerate(urls)
                )
                + "LINK_FIXTURE_READY\r\n"
            )
            fixture = root / "fixture.py"
            fixture.write_text(f"import os\nos.write(1, {payload.encode()!r})\nos.read(0, 1)\n")
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))

            def controlling_terminal():
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)

            process = None
            try:
                process = subprocess.Popen(
                    [
                        *command,
                        "-f",
                        str(config),
                        "new-session",
                        "-s",
                        "fixture",
                        shlex.join([sys.executable, str(fixture)]),
                    ],
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    env=env,
                    preexec_fn=controlling_terminal,
                )
                output = bytearray()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    readable, _, _ = select.select(
                        [master], [], [], max(0, deadline - time.monotonic())
                    )
                    if not readable:
                        break
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output.extend(chunk)
                    if b"LINK_FIXTURE_READY" in output:
                        break
                self.assertIn(b"LINK_FIXTURE_READY", output, "tmux fixture did not render")
                features = subprocess.check_output(
                    [*command, "list-clients", "-F", "#{client_termfeatures}"],
                    env=env,
                    text=True,
                    timeout=10,
                ).strip()
                # Pi uses this capability to decide whether to emit links.
                self.assertIn("hyperlinks", features.split(","))
                self.assertIn(b"\x1b]8;", output)
                for url in urls:
                    with self.subTest(url=url):
                        self.assertIn(url.encode(), output, "tmux stripped the link destination")
            finally:
                subprocess.run([*command, "kill-server"], env=env, capture_output=True, timeout=10)
                if process is not None:
                    process.wait(timeout=10)
                os.close(slave)
                os.close(master)

    def test_tmux_reload_uses_quoted_custom_xdg_path(self):
        socket = str(self.root / "tmux.sock")
        command = ["tmux", "-S", socket]
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"TMUX", "TMUX_PANE"} and not key.startswith("HERDR_")
        }
        env["HOME"] = str(self.root)
        subprocess.run(
            [*command, "-f", "/dev/null", "new-session", "-d", "-s", "fixture", "sleep 60"],
            env=env,
            check=True,
            capture_output=True,
            timeout=10,
        )
        try:
            config = self.root / "tmux.conf"
            config.write_text(self.generated["tmux"])
            subprocess.run(
                [*command, "source-file", str(config)],
                env=env,
                check=True,
                capture_output=True,
                timeout=10,
            )
            binding = subprocess.run(
                [*command, "list-keys", "-T", "prefix"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            expected = self.config_home / "tmux/tmux.conf"
            expected.parent.mkdir(parents=True)
            expected.write_text("set -g @reload-fixture accepted\n")
            # Replay the stored binding through tmux's parser, not a shell parser.
            # The two grammars treat escaped dollars inside quotes differently.
            # tmux 3.7 sends single-binding results to the status line, not stdout.
            bindings = [line.split(maxsplit=4) for line in binding.stdout.splitlines()]
            reload_command = next(
                (
                    parts[4]
                    for parts in bindings
                    if len(parts) == 5 and parts[:4] == ["bind-key", "-T", "prefix", "r"]
                ),
                "",
            )
            self.assertTrue(reload_command, binding.stdout)
            reload = self.root / "reload.conf"
            reload.write_text(reload_command.replace(r"\;", ";"))
            subprocess.run(
                [*command, "source-file", str(reload)],
                env=env,
                check=True,
                capture_output=True,
                timeout=10,
            )
            marker = subprocess.run(
                [*command, "show-options", "-gv", "@reload-fixture"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(marker.stdout.strip(), "accepted")
        finally:
            subprocess.run([*command, "kill-server"], env=env, capture_output=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
