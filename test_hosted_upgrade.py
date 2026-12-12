"""Check the hosted upgrade's refusal and interruption paths without Docker."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from hosting import upgrade

UID = "D76CA0C0-3C2E-4F2D-A889-7584A59F5127"
SEAT = "HCJ01"


class ChoiceUpgrade(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.file = self.folder / ("crunchco-label-" + UID + ".txt")
        self.file.write_bytes(b"B01")
        self.claimed = {SEAT: UID}
        self.state = dict(issueUid=UID, orderId=upgrade.ORDER, activeReport="counted",
                          history=[dict(reportId="precaution"), dict(reportId="counted")])

    def test_labels_must_match_a_known_inspection_and_bin(self):
        self.assertEqual(upgrade.inventory(self.folder, self.claimed), {UID:"B01"})
        with self.assertRaisesRegex(RuntimeError, "Unmatched"):
            upgrade.inventory(self.folder, {})
        self.file.write_bytes(b"B03")
        with self.assertRaisesRegex(RuntimeError, "Unrecognized"):
            upgrade.inventory(self.folder, self.claimed)

    def test_stop_before_writes_if_inspection_label_or_report_disagrees(self):
        for issue, fields, message in [
            ("", {}, "invitation"),
            (UID, {"savedPackBin":"B02"}, "conflict"),
            (UID, {"orderId":"other"}, "store order"),
            (UID, {"activeReport":"precaution"}, "crew count"),
        ]:
            with self.subTest(message=message):
                native = Mock(side_effect=["1|"+issue, json.dumps(dict(self.state, **fields))])
                with self.assertRaisesRegex(RuntimeError, message):
                    upgrade.preflight([SEAT], self.claimed, {UID:"B01"}, native)
                self.assertFalse(any("ChoosePack(" in call.args[1] for call in native.call_args_list))

    def test_retry_after_native_commit_preserves_first_choice(self):
        response = json.dumps(dict(self.state, savedPackBin="B01"))
        native = Mock(side_effect=["1|"+UID, response, response])
        install, rows = upgrade.preflight([SEAT], self.claimed, {UID:"B01"}, native)
        self.assertEqual(install, [])
        result = upgrade.apply_records(rows, native)
        self.assertEqual(result, dict(imported=[], retained=[SEAT], noSelection=[]))
        self.assertFalse(any(".ChoosePack(" in call.args[1] for call in native.call_args_list))

    def test_a_changed_report_blocks_retiring_the_label(self):
        saved = dict(self.state, savedPackBin="B01")
        native = Mock(side_effect=[json.dumps(saved), json.dumps(dict(saved,history=[]))])
        with self.assertRaisesRegex(RuntimeError, "history changed"):
            upgrade.apply_records({SEAT:(UID,self.state,None,"B01")}, native)
        self.assertEqual(self.file.read_bytes(), b"B01")
