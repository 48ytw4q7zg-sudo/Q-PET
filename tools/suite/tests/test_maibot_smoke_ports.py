"""The real MaiBot smoke must reserve distinct ports before starting its Host."""
from contextlib import ExitStack, redirect_stderr
import importlib.util
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

MODULE_PATH = Path(__file__).with_name("smoke_maibot_runtime.py")
SPEC = importlib.util.spec_from_file_location("qpet_maibot_smoke_ports", MODULE_PATH)
smoke = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(MODULE_PATH.parent), *sys.path]):
    SPEC.loader.exec_module(smoke)

NAMES = ("llbotWeb", "onebot", "astrbotWeb", "astrbotWs", "maibotWeb", "qpetBridge", "maiBridge")
VERSIONS = {"maibot": "1.4.9", "maiPluginSdk": "2.23.0", "maiDashboard": "1.0.0"}


class ReusingKernel:
    """Always reuse the lowest port as soon as its socket is closed."""
    def __init__(self, fail_bind=None):
        self.active, self.sockets, self.fail_bind = set(), [], fail_bind

    def socket(self):
        kernel = self

        class Reservation:
            port = None
            closed = False

            def bind(self, address):
                if address != ("127.0.0.1", 0):
                    raise AssertionError("Only ephemeral loopback reservations are allowed")
                if len(kernel.sockets) == kernel.fail_bind:
                    raise OSError("injected bind failure")
                self.port = next(port for port in range(41000, 41100) if port not in kernel.active)
                kernel.active.add(self.port)

            def getsockname(self):
                return "127.0.0.1", self.port

            def close(self):
                if not self.closed:
                    kernel.active.discard(self.port)
                    self.closed = True

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.close()

        result = Reservation()
        self.sockets.append(result)
        return result


class MaiBotSmokePortTests(unittest.TestCase):
    def exercise_setup(self, *, init_fails=False, launch=False):
        kernel, observed = ReusingKernel(), {}
        server = SimpleNamespace(server_address=("127.0.0.1", 40000), serve_forever=lambda: None,
                                 shutdown=Mock(), server_close=Mock())

        def configure_run(root, command, data=None):
            if command == "apply":
                observed["ports"] = dict(data["ports"])
                observed["held_during_configuration"] = len(kernel.active)
                (root / "config").mkdir(parents=True)
                (root / "config/suite.json").write_text(json.dumps({"cooperation": {"bridgeToken": "fixture-only"}}))

        def subprocess_run(command, **_kwargs):
            if command[1] == "-c":
                return subprocess.CompletedProcess(command, 0, json.dumps({"version": VERSIONS["maibot"],
                    "localWheel": True, "sdk": VERSIONS["maiPluginSdk"], "dashboard": VERSIONS["maiDashboard"]}).encode(), b"")
            observed.setdefault("held_during_probes", []).append(len(kernel.active))
            return subprocess.CompletedProcess(command, int(init_fails), b"", b"")

        def launch_process(*_args, **_kwargs):
            observed["held_at_launch"] = len(kernel.active)
            raise RuntimeError("startup boundary reached")

        configure = SimpleNamespace(DEFAULT_PORTS=NAMES, Files=lambda _root: SimpleNamespace(put=lambda *_: None, commit=lambda: None), run=configure_run)
        fake_spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _module: None))
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as patches, redirect_stderr(io.StringIO()):
            for owner, attribute, value in (
                (smoke, "REPOSITORY", Path(temporary)), (smoke, "pinned_versions", lambda: VERSIONS),
                (smoke, "ThreadingHTTPServer", lambda *_: server), (smoke.socket, "socket", kernel.socket),
                (smoke.importlib.util, "spec_from_file_location", lambda *_: fake_spec),
                (smoke.importlib.util, "module_from_spec", lambda *_: configure),
                (smoke.subprocess, "run", subprocess_run), (smoke.subprocess, "Popen", launch_process),
                (smoke.shutil, "copytree", lambda *_args, **_kwargs: None),
            ):
                patches.enter_context(patch.object(owner, attribute, value))
            if init_fails or launch:
                message = "Real MaiBot CLI init failed" if init_fails else "startup boundary reached"
                with self.assertRaisesRegex(RuntimeError, message):
                    smoke.run(Path("fixture-python"), load_only=not launch)
            else:
                self.assertTrue(smoke.run(Path("fixture-python"), load_only=True)["ok"])
        self.assertFalse(kernel.active)
        self.assertTrue(all(item.closed for item in kernel.sockets))
        server.shutdown.assert_called_once()
        server.server_close.assert_called_once()
        return observed

    def test_reused_ephemeral_port_does_not_abort_real_smoke_setup(self):
        observed = self.exercise_setup()
        self.assertEqual(len(set(observed["ports"].values())), len(NAMES))
        self.assertEqual(observed["ports"]["qpetBridge"], 40000)
        self.assertEqual(observed["held_during_configuration"], len(NAMES) - 1)
        self.assertEqual(observed["held_during_probes"], [len(NAMES) - 1] * 2)

    def test_reservations_are_released_at_the_actual_process_launch_boundary(self):
        self.assertEqual(self.exercise_setup(launch=True)["held_at_launch"], 0)

    def test_initialization_failure_releases_every_reservation(self):
        self.exercise_setup(init_fails=True)

    def test_partial_bind_failure_releases_open_and_failed_sockets(self):
        kernel = ReusingKernel(fail_bind=2)
        with patch.object(smoke.socket, "socket", kernel.socket):
            with self.assertRaisesRegex(OSError, "injected bind failure"), ExitStack() as reservations:
                smoke.reserve_ports(NAMES, reservations)
        self.assertFalse(kernel.active)
        self.assertEqual(len(kernel.sockets), 2)
        self.assertTrue(all(item.closed for item in kernel.sockets))

    def test_real_kernel_keeps_ports_unique_until_explicit_release(self):
        real_socket, opened = socket.socket, []

        def recording_socket():
            result = real_socket()
            opened.append(result)
            return result

        with patch.object(smoke.socket, "socket", recording_socket), ExitStack() as reservations:
            ports = smoke.reserve_ports(NAMES, reservations)
            self.assertEqual(len(set(ports.values())), len(NAMES))
            self.assertTrue(all(item.fileno() >= 0 for item in opened))
            with real_socket() as contender, self.assertRaises(OSError):
                contender.bind(("127.0.0.1", ports["maiBridge"]))
        self.assertTrue(all(item.fileno() == -1 for item in opened))


if __name__ == "__main__":
    unittest.main()
