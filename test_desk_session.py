"""Check that a launch recovers only its own abandoned resources and survives full address pools."""
import json
import signal
import socket
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import desk_session
from desk_session import DeskSession, OWNER, OWNER_LABEL, SESSION_LABEL

HOST = socket.gethostname()


def failure(stderr):
    return subprocess.CalledProcessError(1, ["docker"], "", stderr)


class FakeDocker:
    """A small Docker stand-in: labeled resources plus a record of every command."""

    def __init__(self, resources=(), subnets=(), create_errors=()):
        self.resources = list(resources)  # (kind, id, name, session, host, pid, started)
        self.subnets = list(subnets)
        self.create_errors = list(create_errors)
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        filters = [args[i + 1] for i, arg in enumerate(args) if arg == "--filter"]
        session = next((f.split("=", 2)[2] for f in filters if f.startswith(f"label={SESSION_LABEL}=")), None)
        if args[:2] == ("ps", "-a"):
            return self._format("container", session=None)
        if args[:2] == ("ps", "-aq"):
            return "\n".join(r[1] for r in self.resources if r[0] == "container" and r[3] == session)
        if args[:2] == ("network", "ls"):
            if "-q" in args and session:
                return "\n".join(r[1] for r in self.resources if r[0] == "network" and r[3] == session)
            if "-q" in args:
                return "\n".join(f"net{i}" for i in range(len(self.subnets)))
            if any(f == f"label={OWNER_LABEL}={OWNER}" for f in filters):
                return self._format("network", session=None)
            return ""
        if args[:2] == ("network", "inspect"):
            return json.dumps([{"IPAM": {"Config": [{"Subnet": s}]}} for s in self.subnets])
        if args[:2] == ("network", "create"):
            if self.create_errors:
                error = self.create_errors.pop(0)
                if error:
                    raise failure(error)
            return "new-network-id"
        if args[0] in ("rm", "network"):
            return ""
        raise AssertionError(f"Unexpected docker call {args}")

    def _format(self, kind, session):
        return "\n".join("\t".join(r[1:]) for r in self.resources if r[0] == kind)

    def removed(self):
        return [arg for call in self.calls if call[0] == "rm" or call[:2] == ("network", "rm")
                for arg in call if arg not in ("rm", "-fv", "network")]


class DeskSessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def abandoned_file(self, session):
        (self.folder / (session + ".lock")).write_text(" {}\n", encoding="utf-8")

    def test_a_running_launcher_holds_its_session(self):
        live = DeskSession(self.folder)
        self.addCleanup(live.close)
        self.assertEqual(desk_session.session_state(live.id, HOST, str(live.pid), self.folder), "live")

    def test_an_unheld_session_file_means_the_launcher_exited(self):
        self.abandoned_file("a" * 32)
        self.assertEqual(desk_session.session_state("a" * 32, HOST, "999999", self.folder), "abandoned")

    def test_without_a_session_file_a_running_process_is_kept(self):
        with patch("desk_session.process_exists", return_value=True):
            self.assertEqual(desk_session.session_state("b" * 32, HOST, "4242", self.folder), "live")
        with patch("desk_session.process_exists", return_value=False):
            self.assertEqual(desk_session.session_state("b" * 32, HOST, "4242", self.folder), "abandoned")

    def test_sessions_from_another_computer_are_left_alone(self):
        self.abandoned_file("c" * 32)
        self.assertEqual(desk_session.session_state("c" * 32, "other-pc", "1", self.folder), "foreign")

    def test_closing_releases_the_claim_and_its_labels(self):
        session = DeskSession(self.folder)
        self.assertIn(f"{OWNER_LABEL}={OWNER}", desk_session.labels_for(session.network))
        session.close()
        self.assertFalse(session.lock_path.exists())
        self.assertEqual(desk_session.labels_for(session.network), [])

    def test_recovery_removes_only_abandoned_sessions_of_this_launcher(self):
        live = DeskSession(self.folder)
        self.addCleanup(live.close)
        dead, foreign = "d" * 32, "f" * 32
        self.abandoned_file(dead)
        self.abandoned_file(foreign)
        docker = FakeDocker([
            ("container", "dead-sco", "x", dead, HOST, "11", "2026-12-11T10:00:00Z"),
            ("container", "dead-gw", "y", dead, HOST, "11", "2026-12-11T10:00:00Z"),
            ("network", "dead-net", "holiday-rest-" + dead, dead, HOST, "11", "2026-12-11T10:00:00Z"),
            ("container", "live-sco", "z", live.id, HOST, str(live.pid), live.started),
            ("network", "live-net", live.network, live.id, HOST, str(live.pid), live.started),
            ("container", "other-sco", "w", foreign, "other-pc", "12", "2026-12-11T09:00:00Z"),
        ])
        messages = []
        with patch("desk_session._docker", docker):
            sessions = desk_session.recover(self.folder, out=messages.append)
        self.assertEqual(sorted(docker.removed()), ["dead-gw", "dead-net", "dead-sco"])
        self.assertEqual({s["session"]: s["state"] for s in sessions},
                         {dead: "abandoned", live.id: "live", foreign: "foreign"})
        self.assertFalse((self.folder / (dead + ".lock")).exists())
        self.assertTrue(any("Recovered an interrupted desk session" in m for m in messages))

    def test_recovery_skips_the_current_launch(self):
        session = DeskSession(self.folder)
        self.addCleanup(session.close)
        docker = FakeDocker([("network", "mine", session.network, session.id, HOST, "1", session.started)])
        with patch("desk_session._docker", docker):
            self.assertEqual(desk_session.recover(self.folder, exclude=session.id, out=lambda m: None), [])
        self.assertEqual(docker.removed(), [])

    def test_full_pools_use_a_free_subnet_without_assuming_the_last_one(self):
        session = DeskSession(self.folder)
        self.addCleanup(session.close)
        pool = "Error response from daemon: all predefined address pools have been fully subnetted"
        overlap = "Error response from daemon: Pool overlaps with other one on this address space"
        # 198.18.0.0/28 is already held, and 198.18.0.16/28 is claimed between listing and creating.
        docker = FakeDocker(subnets=["172.17.0.0/16", "198.18.0.0/28"], create_errors=[pool, overlap, None])
        with patch("desk_session._docker", docker):
            subnet = desk_session.create_network(session, out=lambda m: None)
        self.assertEqual(subnet, "198.18.0.32/28")
        creates = [call for call in docker.calls if call[:2] == ("network", "create")]
        self.assertEqual([c[c.index("--subnet") + 1] if "--subnet" in c else None for c in creates],
                         [None, "198.18.0.16/28", "198.18.0.32/28"])
        self.assertTrue(all(f"{SESSION_LABEL}={session.id}" in c for c in creates))

    def test_a_free_pool_uses_dockers_own_allocation(self):
        session = DeskSession(self.folder)
        self.addCleanup(session.close)
        docker = FakeDocker(create_errors=[None])
        with patch("desk_session._docker", docker):
            self.assertIsNone(desk_session.create_network(session, out=lambda m: None))

    def test_other_network_errors_are_reported_without_a_fallback(self):
        session = DeskSession(self.folder)
        self.addCleanup(session.close)
        docker = FakeDocker(create_errors=["Cannot connect to the Docker daemon"])
        with patch("desk_session._docker", docker), self.assertRaisesRegex(RuntimeError, "Docker daemon"):
            desk_session.create_network(session, out=lambda m: None)
        self.assertEqual(len(docker.calls), 1)

    def test_containers_on_a_session_network_carry_its_labels(self):
        from verify_rest import container
        session = DeskSession(self.folder)
        self.addCleanup(session.close)
        with patch("verify_rest.docker", return_value="cid") as docker, ExitStack() as cleanup:
            container(cleanup, session.network, "image", "--network-alias", "sco")
            cleanup.pop_all()
        args = docker.call_args.args
        self.assertIn(f"{SESSION_LABEL}={session.id}", args)
        self.assertEqual(args[-1], "image")


class LauncherSignalTest(unittest.TestCase):
    def test_a_stop_signal_runs_the_normal_cleanup_once(self):
        import start_warehouse
        for other in ("SIGTERM", "SIGHUP", "SIGBREAK"):
            if hasattr(signal, other):
                self.addCleanup(signal.signal, getattr(signal, other), signal.getsignal(getattr(signal, other)))
        number = getattr(signal, "SIGBREAK", signal.SIGTERM)
        start_warehouse.stop_on_signal()
        with self.assertRaises(KeyboardInterrupt):
            signal.getsignal(number)(number, None)
        self.assertIs(signal.getsignal(number), signal.SIG_IGN)


if __name__ == "__main__":
    unittest.main()
