#!/usr/bin/env python3
"""Exercise the FreePi shim's cold start with native Pi and no upstream requests."""

import socket
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from pi_test_support import isolated_environment, require_pi

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "home-manager/modules/ai/pi-base/extensions/freepi-provider.ts"


class FreePiTests(unittest.TestCase):
    def test_cold_start_launches_standalone_and_warm_start_reuses_it(self):
        with tempfile.TemporaryDirectory(prefix="pi-freepi-") as temporary:
            root = Path(temporary)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "serve.mjs").write_text(
                """import { createServer } from 'node:http';
import { appendFileSync } from 'node:fs';
const server = createServer((req, res) => {
  res.setHeader('content-type', 'application/json');
  if (req.url === '/healthz') res.end(JSON.stringify({ ok: true }));
  else if (req.url === '/v1/models') {
    res.end(JSON.stringify({ data: [{ id: 'deepseek-v4.1-flash' }] }));
  } else if (req.url === '/stop') {
    res.end('{}');
    server.close();
  } else {
    res.writeHead(404).end('{}');
  }
});
server.listen(Number(process.env.FREEPI_PLUGIN_PORT), '127.0.0.1', () => {
  appendFileSync(new URL('../starts', import.meta.url), 'started\\n');
});
setTimeout(() => server.close(), 30_000).unref();
"""
            )
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            env = dict(
                isolated_environment(),
                HOME=str(root),
                PI_CODING_AGENT_DIR=str(root / "agent"),
                FREPI_PLUGIN_DIR=str(root),
                FREPI_PLUGIN_PORT=str(port),
                FREEPI_PLUGIN_PORT=str(port),
            )
            try:
                for start in ("cold", "warm"):
                    result = subprocess.run(
                        [
                            require_pi(),
                            "--offline",
                            "--no-extensions",
                            "-e",
                            str(EXTENSION),
                            "--list-models",
                            "freepi",
                        ],
                        cwd=root,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    self.assertNotIn("Failed to load extension", result.stderr, start)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertRegex(result.stdout, r"freepi\s+deepseek-v4\.1-flash\b")
                    self.assertEqual((root / "starts").read_text(), "started\n", start)
            finally:
                if (root / "starts").exists():
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    try:
                        with opener.open(f"http://127.0.0.1:{port}/stop", timeout=1):
                            pass
                    except urllib.error.URLError:
                        pass  # The fixture also stops itself on timeout.


if __name__ == "__main__":
    unittest.main()
