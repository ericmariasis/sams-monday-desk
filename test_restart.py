"""Fallback network choices must survive the next ordinary Compose launch."""
from ipaddress import ip_network
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import start_hilltop_network as helper


class NetworkResumeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.override = self.root / "compose.override.yaml"
        patcher = patch.dict(helper.os.environ, {"COMPOSE_FILE": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ordinary_launch_uses_the_saved_project_subnet(self):
        first = next(helper.FALLBACK_RANGE.subnets(new_prefix=helper.FALLBACK_PREFIX))
        with patch.object(helper.subprocess, "check_output", return_value=""), \
             patch.object(helper, "allocated_subnets", return_value=[first]), \
             patch.object(helper.subprocess, "run") as launch:
            helper.start(self.root)
        data = json.loads(self.override.read_text("utf8").split("\n", 1)[1])
        saved = ip_network(data["networks"]["default"]["ipam"]["config"][0]["subnet"])
        self.assertTrue(saved.subnet_of(helper.FALLBACK_RANGE))
        self.assertFalse(saved.overlaps(first))
        launch.assert_called_once_with(["docker", "compose", "up", "-d", "--wait"],
                                       text=True, cwd=self.root, check=True)

    def test_existing_override_left_intact(self):
        self.override.write_bytes(b"# custom\n")
        with patch.object(helper.subprocess, "check_output") as lookup, \
             self.assertRaisesRegex(RuntimeError, "settings"):
            helper.start(self.root)
        lookup.assert_not_called()
        self.assertEqual(self.override.read_bytes(), b"# custom\n")

    def test_existing_warehouse_left_intact(self):
        with patch.object(helper.subprocess, "check_output", return_value="123abc\n"), \
             patch.object(helper.subprocess, "run") as launch, \
             self.assertRaisesRegex(RuntimeError, "already has a container"):
            helper.start(self.root)
        launch.assert_not_called()
        self.assertFalse(self.override.exists())
