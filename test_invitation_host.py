"""Regression checks for the packaged private invitation host. No credentials or Docker required."""
import hashlib
import sys
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

from compose import start
import install_hilltop

ROOT = Path(__file__).resolve().parent


class InvitationHostTest(unittest.TestCase):
    def test_bundled_and_registry_files_match_source(self):
        from ipm.build import assets
        expected = assets()
        with tarfile.open(start.ARCHIVE, "r:gz") as bundle:
            self.assertCountEqual(bundle.getnames(), expected.keys())
            for name, data in expected.items():
                self.assertEqual(bundle.extractfile(name).read(), data, name)
                if name != "module.xml":
                    self.assertEqual((ROOT / "ipm/registry" / name).read_bytes(), data, name)

    def test_docker_context_contains_verified_module_and_sidecar(self):
        module = ElementTree.parse(ROOT / "module.xml").find(".//Module")
        filename = f"{module.findtext('Name')}-{module.findtext('Version')}.tgz"
        self.assertEqual(start.ARCHIVE.name, filename)
        self.assertEqual(install_hilltop.ARCHIVE, filename)
        self.assertEqual(ElementTree.parse(ROOT / "ipm/module.xml").findtext(".//Module/Version"),
                         module.findtext("Version"))
        digest, target = start.ARCHIVE.with_suffix(".tgz.sha256").read_text("ascii").split()
        self.assertEqual(target, filename)
        self.assertEqual(hashlib.sha256(start.ARCHIVE.read_bytes()).hexdigest(), digest)
        rules = (ROOT / "hosting/Dockerfile.dockerignore").read_text("utf8").splitlines()
        self.assertEqual(rules[0], "**")
        package = "!packages/" + filename
        self.assertEqual({s for s in rules if s.startswith("!packages/")},
                         {package, package + ".sha256", "!" + start.CLIENT.relative_to(ROOT).as_posix()})
        self.assertTrue(all(s.startswith("!") and any(ROOT.glob(s[1:])) for s in rules[1:]))

    def test_host_label_stays_with_one_invitation_across_requests(self):
        # The outer gateway already verifies the invitation. The private upstream
        # receives a fresh HTTP request for each save without the Compose cookie.
        with patch.object(sys, "path", [str(ROOT / "hosting"), *sys.path]), patch.dict(sys.modules):
            from hosting import cloud
            from compose import web
            def label(inspection):
                handler = object.__new__(cloud.InvitationDeskHandler)
                handler.server = SimpleNamespace(warehouse=SimpleNamespace(issue=inspection))
                return handler.station()
            first = label("0F5C7BA9-6E55-4037-B611-136E054E4896")
            self.assertRegex(first, r"^[0-9A-F]{8}$")
            self.assertEqual(first, label("0F5C7BA9-6E55-4037-B611-136E054E4896"))
            self.assertNotEqual(first, label("5DBA1209-F38C-4344-926F-A4E8A33F72B0"))
            self.assertIsNot(web.Handler.station, cloud.InvitationDeskHandler.station)


if __name__ == "__main__":
    unittest.main()
