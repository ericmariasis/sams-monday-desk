"""Check the optional image, the original source path and running-session discovery."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import warehouse_dashboard as wb


class WorkbenchImageTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "analytics").mkdir()
        self.archive = root / wb.COMPANION
        self.lock_path = root / "analytics/workbench-image.json"
        self.payload = b"private test archive"
        self.lock = {
            "tag": wb.COMPANION_TAG, "sourceRevision": wb.WORKBENCH_REV, "platform": "linux/amd64",
            "archiveFilename": wb.COMPANION, "archiveBytes": len(self.payload),
            "archiveSha256": sha256(self.payload).hexdigest(), "configDigest": "sha256:" + "1" * 64,
            "manifestDigest": "sha256:" + "2" * 64,
        }
        self.info = {"Id": self.lock["manifestDigest"], "Os": "linux", "Architecture": "amd64",
                     "Config": {"Labels": {"org.opencontainers.image.revision": wb.WORKBENCH_REV}}}
        self._patch(wb, "ROOT", root)
        self.platform = self._patch(subprocess, "check_output", return_value="linux/amd64\n")
        self.inspect = self._patch(wb, "image_info", return_value=None)
        self.command = self._patch(subprocess, "run")

    def _patch(self, obj, name, *args, **kwargs):
        mocking = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(mocking.stop)
        return mocking.start()

    def install_fixture(self):
        self.archive.write_bytes(self.payload)
        self.lock_path.write_text(json.dumps(self.lock), encoding="utf-8")

    def assert_source_build(self):
        self.assertEqual(wb.select_workbench_image(), wb.IMAGE)
        self.command.assert_called_once_with(["docker", "build", "--tag", wb.IMAGE, wb.SOURCE], check=True)

    def test_absent_image_builds_the_original_pinned_revision(self):
        self.assert_source_build()

    def test_wrong_platform_uses_compatible_cached_source(self):
        self.install_fixture()
        self.platform.return_value = "linux/arm64"
        self.inspect.return_value = dict(self.info, Architecture="arm64")
        self.assertEqual(wb.select_workbench_image(), wb.IMAGE)
        self.inspect.assert_called_once_with(wb.IMAGE)
        self.command.assert_not_called()

    def test_corrupt_archive_falls_back_before_any_load_even_if_tag_exists(self):
        self.install_fixture()
        self.archive.write_bytes(b"x" * len(self.payload))
        self.assert_source_build()
        self.inspect.assert_called_once_with(wb.IMAGE)

    def test_missing_metadata_falls_back(self):
        self.archive.write_bytes(self.payload)
        self.assert_source_build()

    def test_wrong_revision_in_metadata_falls_back(self):
        self.lock["sourceRevision"] = "f" * 40
        self.install_fixture()
        self.assert_source_build()

    def test_verified_archive_loads_and_uses_immutable_config_id(self):
        self.install_fixture()
        expected = self.lock["configDigest"]
        self.inspect.side_effect = [None, dict(self.info, Id=expected)]

        def load(args, *, stdin, check):
            self.assertEqual(args, ["docker", "image", "load"])
            self.assertTrue(check)
            self.assertEqual(stdin.read(), self.payload)
        self.command.side_effect = load
        self.assertEqual(wb.select_workbench_image(), expected)
        self.assertEqual(self.command.call_count, 1)

    def test_verified_cached_platform_manifest_skips_the_load(self):
        self.install_fixture()
        self.inspect.return_value = self.info
        self.assertEqual(wb.select_workbench_image(), self.lock["manifestDigest"])
        self.command.assert_not_called()

    def test_wrong_revision_on_the_loaded_image_falls_back(self):
        self.install_fixture()
        self.inspect.side_effect = [None, dict(self.info, Config={"Labels": {}}), None]
        self.assertEqual(wb.select_workbench_image(), wb.IMAGE)
        self.assertEqual([c.args[0][1] for c in self.command.call_args_list], ["image", "build"])

    def test_correct_label_on_unrecognized_image_id_is_insufficient(self):
        self.install_fixture()
        other = dict(self.info, Id="sha256:" + "f" * 64)
        self.inspect.side_effect = [other, other, self.info]
        self.assertEqual(wb.select_workbench_image(), wb.IMAGE)
        self.assertEqual([c.args[0] for c in self.command.call_args_list], [["docker", "image", "load"]])

    def test_failed_load_uses_existing_compatible_source(self):
        self.install_fixture()
        self.inspect.side_effect = [None, self.info]
        self.command.side_effect = subprocess.CalledProcessError(1, ["docker", "image", "load"])
        self.assertEqual(wb.select_workbench_image(), wb.IMAGE)
        self.assertEqual(self.command.call_count, 1)

    def test_arm_source_cache_is_rebuilt_for_amd64(self):
        self.inspect.return_value = dict(self.info, Architecture="arm64")
        self.assert_source_build()


class FindWorkbenchTest(TestCase):
    def test_new_prebuilt_and_legacy_source_sessions(self):
        network = "holiday-rest-" + "a" * 32
        for hits, expected_filter in [(["ready"], "label=" + wb.WORKBENCH_LABEL),
                                      (["", "legacy"], "ancestor=" + wb.IMAGE)]:
            with self.subTest(expected_filter), patch("verify_rest.docker", side_effect=[json.dumps({network:{}}), *hits]) as cli:
                self.assertEqual(wb.locate_demo("a" * 12), hits[-1])
                self.assertEqual(cli.call_args.args[-1], expected_filter)
