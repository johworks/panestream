import concurrent.futures
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


CLI = Path(__file__).resolve().parents[1] / "panestream"
RECEIVER = Path(__file__).resolve()


def receive(destination):
    """Record each bracketed paste and keystroke sent to a real pane."""
    import tty

    tty.setraw(sys.stdin.fileno())
    sys.stdout.write("history\r\n" * 60 + "\033[?2004h")
    sys.stdout.flush()
    incoming = b""
    with open(destination, "a", encoding="utf-8", buffering=1) as log:
        while chunk := os.read(sys.stdin.fileno(), 65536):
            incoming += chunk
            while incoming:
                if incoming.startswith(b"\x1b"):
                    payload, end, rest = incoming.partition(b"\x1b[201~")
                    if not end:
                        break
                    assert payload.startswith(b"\x1b[200~"), payload
                    print(json.dumps(payload[6:].decode()), file=log)
                    incoming = rest
                else:
                    char, incoming = incoming[:1], incoming[1:]
                    print(json.dumps(char.decode()), file=log)
                    if char == b"\x02":
                        # Exercise sender inference from a command run inside a pane.
                        subprocess.run([CLI, "send", "coordinator", "from the builder"], check=True)


class PanestreamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Path(self.tmp.name) / "shared #{session_name} checkout"
        self.workspace.mkdir()
        self.socket = "panestream-test-" + uuid.uuid4().hex[:12]
        self.env = os.environ.copy()
        self.env.pop("TMUX", None)
        self.env.pop("TMUX_PANE", None)
        self.env["PANESTREAM_SOCKET"] = self.socket
        self.addCleanup(self.tmux, "kill-server", check=False)

    def run_process(self, executable, *args, data=None, check=True):
        result = subprocess.run(
            [executable, *args], input=data, capture_output=True,
            text=True, env=self.env, timeout=10,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def cli(self, *args, **kwargs):
        return self.run_process(CLI, *args, **kwargs)

    def tmux(self, *args, **kwargs):
        return self.run_process("tmux", "-L", self.socket, *args, **kwargs)

    def start(self, name):
        args = ["new", name, "--cwd", str(self.workspace)]
        for role in ("coordinator", "builder", "reviewer"):
            log = str(self.workspace / f"{name}-{role}")
            command = shlex.join([sys.executable, str(RECEIVER), log])
            args.extend([f"--{role}", command])
        self.cli(*args)
        return dict(line.split()[:2] for line in self.cli("status", name).stdout.splitlines())

    def wait_until(self, read):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if value := read():
                return value
            time.sleep(0.02)
        self.fail("timed out waiting for a pane event")

    def events(self, name, role):
        path = self.workspace / f"{name}-{role}"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_workstream_pane_delivery(self):
        self.env["NO_COLOR"] = "1"
        team = self.start("example")
        self.env.pop("NO_COLOR")
        second = self.start("example-two")
        self.assertEqual(self.tmux("show-environment", "-t", "example", "NO_COLOR").stdout, "NO_COLOR=1\n")
        self.assertEqual(self.tmux("show-environment", "-t", "example-two", "NO_COLOR").stdout, "-NO_COLOR\n")
        for role, color in (("coordinator", "colour81"), ("builder", "colour114"), ("reviewer", "colour221")):
            style = self.tmux("show-options", "-pv", "-t", team[role], "pane-border-style").stdout.strip()
            self.assertEqual(style, f"fg={color}")
        self.assertEqual(self.cli("ls").stdout.splitlines(), ["example", "example-two"])
        target = team["coordinator"]
        cwd = self.tmux("display-message", "-p", "-t", target, "#{pane_current_path}").stdout.strip()
        self.assertEqual(cwd, str(self.workspace))
        for pane in (*team.values(), *second.values()):
            self.wait_until(lambda: self.tmux("display-message", "-p", "-t", pane, "#{bracket_paste_flag}").stdout == "1\n")

        self.tmux("set-buffer", "-b", "existing-copy", "keep this copy")
        self.tmux("copy-mode", "-u", "-t", target)
        self.assertIn("copy-mode", self.cli("status", "example").stdout)
        payload = "literal Enter; #{session_name}\nUnicode → café\nindented\ttext"
        self.cli("send", "--stream", "example", "coordinator", data=payload)
        self.wait_until(lambda: len(self.events("example", "coordinator")) == 2)
        events = self.events("example", "coordinator")
        self.assertEqual(events, [f"[Panestream from operator]\n{payload}", "\r"])
        mode = self.tmux("display-message", "-p", "-t", target, "#{pane_in_mode}").stdout.strip()
        self.assertEqual(mode, "0")
        self.assertEqual(self.tmux("show-buffer", "-b", "existing-copy").stdout, "keep this copy")
        self.assertEqual(self.events("example-two", "coordinator"), [])

        self.tmux("send-keys", "-t", team["builder"], "C-b")
        self.wait_until(lambda: len(self.events("example", "coordinator")) == 4)
        self.assertEqual(self.events("example", "coordinator")[2:], ["[Panestream from builder@example]\nfrom the builder", "\r"])

        self.cli("hold", "--stream", "example", "coordinator")
        self.tmux("copy-mode", "-t", target)
        self.assertNotEqual(self.cli("send", "--stream", "example", "coordinator", "held", check=False).returncode, 0)
        self.assertEqual(self.tmux("display-message", "-p", "-t", target, "#{pane_in_mode}").stdout, "1\n")
        self.cli("release", "--stream", "example", "coordinator")
        self.cli("send", "--stream", "example", "--draft", "coordinator", "draft")
        self.wait_until(lambda: len(self.events("example", "coordinator")) == 5)
        self.assertEqual(self.events("example", "coordinator")[4], "[Panestream from operator]\ndraft")

        messages = [f"message {index}" for index in range(8)]
        with concurrent.futures.ThreadPoolExecutor() as pool:
            list(pool.map(lambda msg: self.cli("send", "--stream", "example", "reviewer", msg), messages))
        self.wait_until(lambda: len(self.events("example", "reviewer")) == 16)
        received = self.events("example", "reviewer")
        self.assertCountEqual(received[::2], [f"[Panestream from operator]\n{msg}" for msg in messages])
        self.assertEqual(received[1::2], ["\r"] * 8)

        self.tmux("respawn-pane", "-k", "-t", team["builder"], "exec sleep infinity")
        blocked = self.cli("send", "--stream", "example", "builder", "no paste mode", check=False)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertEqual(self.tmux("list-buffers", "-F", "#{buffer_name}").stdout.splitlines(), ["existing-copy"])

        self.cli("stop", "example")
        self.assertEqual(self.cli("ls").stdout, "example-two\n")
        self.cli("stop", "example-two")
        self.assertEqual(self.cli("ls").stdout, "")


if __name__ == "__main__":
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        receive(sys.argv[1])
    else:
        unittest.main()
