"""Checks the fresh, resumed, and failed startup paths without creating a warehouse."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from compose import start


class ComposeStartupTest(unittest.TestCase):
    def test_fresh_install_uses_only_release_packages_before_browser(self):
        with patch.object(start, "session", side_effect=[
                "HILLTOP|0|0\n", "", "LOOKUPS|1\n", "crunchco-hilltop    1.0.3\n", start.DATA_READY]) as run, \
                patch.object(start, "Path"), patch.object(start.subprocess, "Popen") as launch:
            start.main()
        calls = run.call_args_list
        self.assertEqual([c.args[0] for c in calls], ["SC", "%SYS", "SC", "SC", "SC"])
        self.assertIn(str(start.CLIENT), calls[1].args[1][0])
        self.assertIn(str(start.ARCHIVE), calls[2].args[1][0])
        self.assertIn('Shell("list")', calls[3].args[1][0])
        self.assertIn('PrepareData()',calls[4].args[1][0])
        launch.assert_called_once()

    def test_restart_skips_install_and_rechecks_version(self):
        with patch.object(start, "session", side_effect=[
                "HILLTOP|1|1\n", "crunchco-hilltop    1.0.3\n", start.DATA_READY]) as run, \
                patch.object(start, "Path"), patch.object(start.subprocess, "Popen") as launch:
            start.main()
        self.assertEqual(run.call_count, 3)
        self.assertIn('Shell("list")', run.call_args_list[1].args[1][0])
        self.assertIn('PrepareData()', run.call_args_list[-1].args[1][0])
        self.assertTrue(launch.call_args.kwargs["start_new_session"])

    def test_wrong_registered_version_stops_browser(self):
        with patch.object(start, "session", side_effect=["HILLTOP|1|1\n", "crunchco-hilltop    1.1.0\n"]), \
                patch.object(start.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "Could not confirm"):
                start.main()
            launch.assert_not_called()

    def test_failed_snapshot_does_not_start_browser(self):
        with patch.object(start, "session", side_effect=["HILLTOP|1|1\n","crunchco-hilltop    1.0.3\n",
                                                       "Invalid source hash"]), \
                patch.object(start.subprocess,"Popen") as launch:
            with self.assertRaisesRegex(RuntimeError,"data setup failed"):
                start.main()
            launch.assert_not_called()

    def test_existing_warehouse_gets_both_lookups_without_reinstalling_ipm(self):
        with patch.object(start, "session", side_effect=[
                "HILLTOP|1|0\n", "LOOKUPS|1\n", "crunchco-hilltop    1.0.3\n", start.DATA_READY]) as run, \
                patch.object(start, "Path"), patch.object(start.subprocess, "Popen") as launch:
            start.main()
        self.assertEqual([c.args[0] for c in run.call_args_list], ["SC"] * 4)
        self.assertIn(str(start.ARCHIVE), run.call_args_list[1].args[1][0])
        self.assertIn("CrunchCo.Hilltop||StoreTickets", run.call_args_list[0].args[1][0])
        self.assertIn("CrunchCo.Hilltop||Dispatch", run.call_args_list[0].args[1][0])
        digest = start.ARCHIVE.with_suffix(".tgz.sha256").read_text().split()[0]
        self.assertIn(f'$get(^CrunchCo.HilltopCase("moduleSha256"))="{digest}"', run.call_args_list[0].args[1][0])
        self.assertIn(f'set ^CrunchCo.HilltopCase("moduleSha256")="{digest}"', run.call_args_list[1].args[1][-2])
        launch.assert_called_once()

    def test_unavailable_dispatch_after_upgrade_stops_browser(self):
        with patch.object(start, "session", side_effect=["HILLTOP|1|0\n", "LOOKUPS|0\n"]), \
                patch.object(start.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "dispatch lookup"):
                start.main()
            launch.assert_not_called()

    def test_altered_client_rejected_before_using_iris(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "client.xml"
            file.write_bytes(b"different client")
            with patch.object(start, "CLIENT", file), patch.object(start, "session") as run:
                with self.assertRaisesRegex(ValueError, "checksum"):
                    start.main()
                run.assert_not_called()

    def test_unsuccessful_iris_session_cannot_start_browser(self):
        proc = subprocess.CompletedProcess([], 0, "Error before completion", "")
        with patch.object(start.subprocess, "run", return_value=proc), \
                patch.object(start.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "IRIS setup failed in SC"):
                start.main()
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
