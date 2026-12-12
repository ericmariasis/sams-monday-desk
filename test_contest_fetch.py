"""Checks for handling valid, corrupt and interrupted contest downloads, without a network."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import contest_fetch as fetch


class FetchIntegrity(unittest.TestCase):
    def test_release_manifest_and_double_pin(self):
        self.assertEqual(len(fetch.manifest()),16)
        with TemporaryDirectory() as tmp:
            lock=json.loads(fetch.LOCK.read_text(encoding="utf-8"))
            item=next(iter(lock["files"].values()))
            item["sha256"]="0"*64
            lock["sha256_manifest"]=hashlib.sha256("".join(
                f"{s['sha256']}  {n}\n" for n,s in sorted(lock["files"].items())).encode("ascii")).hexdigest()
            path=Path(tmp)/"lock.json";path.write_text(json.dumps(lock))
            with patch.object(fetch,"LOCK",path), self.assertRaisesRegex(ValueError,"manifest checksum"):
                fetch.manifest()

    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.cache=Path(self.tmp.name)
        self.payload={"A.csv":b"quantity\n11\n","B.csv":b"quantity\n12\n"}
        self.entries={n:{"sha256":hashlib.sha256(b).hexdigest(),"bytes":len(b)} for n,b in self.payload.items()}

    def test_first_install_and_offline_reuse(self):
        with patch.object(fetch,"manifest",return_value=self.entries),patch.object(fetch,"read_upstream",side_effect=lambda n,_:self.payload[n]) as dl:
            out=fetch.fetch_verified(self.cache)
            self.assertEqual(dl.call_count,2)
            dl.reset_mock();self.assertEqual(fetch.fetch_verified(self.cache),out)
            dl.assert_not_called()
            self.assertEqual({p.name:p.read_bytes() for p in out.iterdir()},self.payload)

    def test_bad_download_does_not_promote_partial_dataset(self):
        with patch.object(fetch,"manifest",return_value=self.entries),patch.object(fetch,"read_upstream",
                side_effect=lambda n,_: self.payload[n] if n=="A.csv" else self.payload["A.csv"]):
            with self.assertRaisesRegex(ValueError,"checksum mismatch"):
                fetch.fetch_verified(self.cache)
            self.assertEqual(list((self.cache/fetch.REV).iterdir()),[])

    def test_same_size_corrupt_cache_is_rejected_without_using_it(self):
        out=self.cache/fetch.REV;out.mkdir()
        (out/"A.csv").write_bytes(self.payload["B.csv"])
        with patch.object(fetch,"manifest",return_value=self.entries),patch.object(fetch,"read_upstream") as dl:
            with self.assertRaisesRegex(ValueError,"checksum mismatch"):
                fetch.fetch_verified(self.cache)
            dl.assert_not_called()
