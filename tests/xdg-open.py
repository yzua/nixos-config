#!/usr/bin/env python3
"""Route files and links through the real xdg-open with each output's MIME defaults."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import nixeval


class XdgOpenRouting(unittest.TestCase):
    def test_every_home_output_routes_local_files_and_web_links(self):
        outputs = nixeval.apply(
            "homeConfigurations",
            "builtins.mapAttrs (_: h: h.config.xdg.mimeApps.defaultApplications)",
        )
        for output, defaults in outputs.items():
            with self.subTest(output=output):
                self.defaults = defaults
                self.check_routing()

    def check_routing(self):
        # Run the real opener with generated MIME defaults but harmless fake
        # desktop launchers. No GUI apps or live user settings are touched.
        with tempfile.TemporaryDirectory(prefix="mime-routing-test-") as temporary:
            root = Path(temporary)
            config = root / "config"
            applications = root / "data/applications"
            config.mkdir()
            applications.mkdir(parents=True)
            defaults = self.defaults
            (config / "mimeapps.list").write_text(
                "[Default Applications]\n"
                + "".join(f"{mime}={';'.join(apps)};\n" for mime, apps in defaults.items())
            )
            log = root / "opened.json"
            launcher = root / "launcher"
            launcher.write_text(
                f"#!{sys.executable}\nimport json, sys\nfrom pathlib import Path\n"
                f"Path({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n"
            )
            launcher.chmod(0o700)
            for desktop in {app for apps in defaults.values() for app in apps}:
                (applications / desktop).write_text(
                    "[Desktop Entry]\nType=Application\nName=Routing Fixture\n"
                    f"Exec={launcher} {desktop} %u\n"
                )
            fallback = root / "browser-fallback"
            fallback.write_text(f'#!/bin/sh\nexec "{launcher}" browser-fallback "$@"\n')
            fallback.chmod(0o700)
            # Keep only executable/locale/MIME-data discovery. Inherited KDE,
            # GNOME, portal or D-Bus settings must not select a live GUI backend.
            env = {
                key: os.environ[key]
                for key in ("PATH", "LANG", "LC_ALL", "XDG_DATA_DIRS")
                if key in os.environ
            }
            runtime = root / "runtime"
            runtime.mkdir(mode=0o700)
            env.update(
                HOME=str(root),
                XDG_CONFIG_HOME=str(config),
                XDG_CONFIG_DIRS=str(config),
                XDG_DATA_HOME=str(root / "data"),
                XDG_RUNTIME_DIR=str(runtime),
                XDG_CURRENT_DESKTOP="X-Generic",
                DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime / 'no-session-bus'}",
                BROWSER=str(fallback),
                DISPLAY=":fixture",
            )
            samples = [
                ("folder with spaces", None, "org.gnome.Nautilus.desktop"),
                ("notes.txt", b"editable plain text\n", "code.desktop"),
                ("README.md", b"# Editable Markdown\n", "code.desktop"),
                ("settings.json", b'{"editable": true}\n', "code.desktop"),
                ("settings.yaml", b"editable: true\n", "code.desktop"),
                ("settings.toml", b"editable = true\n", "code.desktop"),
                ("module.nix", b"{ }: { editable = true; }\n", "code.desktop"),
                ("script.py", b"print('editable')\n", "code.desktop"),
                ("script.sh", b"#!/bin/sh\nprintf editable\n", "code.desktop"),
                ("main.rs", b"fn main() {}\n", "code.desktop"),
                ("query.sql", b"SELECT 1;\n", "code.desktop"),
                ("Program.cs", b"class Program {}\n", "code.desktop"),
                ("change.patch", b"--- a/file\n+++ b/file\n", "code.desktop"),
                ("table.csv", b"name,value\neditable,true\n", "code.desktop"),
                ("image.png", b"\x89PNG\r\n\x1a\n", "org.gnome.Loupe.desktop"),
                ("report.pdf", b"%PDF-1.7\n", "org.gnome.Papers.desktop"),
                ("audio.mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00", "org.gnome.Decibels.desktop"),
                ("archive.zip", b"PK\x03\x04", "org.gnome.Nautilus.desktop"),
                ("page.html", b"<!doctype html><title>Fixture</title>\n", "firefox.desktop"),
            ]
            for name, content, expected in samples:
                target = root / name
                if content is None:
                    target.mkdir()
                else:
                    target.write_bytes(content)
                # Both raw paths and OSC 8 file URIs must use the file's MIME
                # type; a generic file-scheme browser handler is not a fix.
                for argument in (str(target), target.as_uri()):
                    with self.subTest(target=argument):
                        log.unlink(missing_ok=True)
                        subprocess.run(
                            ["xdg-open", argument],
                            env=env,
                            capture_output=True,
                            check=True,
                            timeout=10,
                        )
                        self.assertEqual(json.loads(log.read_text()), [expected, argument])
            log.unlink(missing_ok=True)
            subprocess.run(
                ["xdg-open", "https://example.com/issue/386"],
                env=env,
                capture_output=True,
                check=True,
                timeout=10,
            )
            self.assertEqual(
                json.loads(log.read_text()), ["firefox.desktop", "https://example.com/issue/386"]
            )


if __name__ == "__main__":
    unittest.main()
