"""Check the prerequisites for loading a fresh warehouse."""
from contextlib import ExitStack
import subprocess
import unittest
from unittest.mock import patch


class VerifiedStartupTest(unittest.TestCase):
    def test_namespace_can_open_after_a_timed_out_probe(self):
        from verify_rest import wait_for_warehouse_namespace
        ready = subprocess.CompletedProcess([], 0, stdout="SC_READY|SC\n")
        with patch("verify_rest.session", side_effect=[subprocess.TimeoutExpired("iris", 30), ready]) as probe, \
                patch("verify_rest.time.sleep"):
            wait_for_warehouse_namespace("fresh-warehouse")
        self.assertEqual(probe.call_count, 2)

    def test_readiness_retries_end_at_the_startup_deadline(self):
        from verify_rest import wait_for_warehouse_namespace
        with patch("verify_rest.time.monotonic", side_effect=[0, 176, 180, 180]), \
                patch("verify_rest.time.sleep"), \
                patch("verify_rest.session", side_effect=subprocess.TimeoutExpired("iris", 4)) as probe:
            with self.assertRaisesRegex(RuntimeError, "did not open namespace SC"):
                wait_for_warehouse_namespace("fresh-warehouse")
        self.assertEqual(probe.call_args.kwargs["timeout"], 4)

    def test_data_failure_does_not_start_services(self):
        from verify_rest import start_warehouse_services
        with patch("contest_fixtures.prepare_contest_data", side_effect=ValueError("checksum mismatch")), \
                patch("verify_rest.docker") as docker, ExitStack() as cleanup:
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                start_warehouse_services(cleanup)
        docker.assert_not_called()
