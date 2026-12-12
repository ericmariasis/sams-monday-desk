"""Prepare the frozen Hilltop module and the private namespace template."""
import hashlib
import tarfile
from pathlib import Path
import sys

sys.path.insert(0, "/opt/crunchco/compose")
from start import ARCHIVE, CLIENT, CLIENT_SHA, DATA_READY, checked, session

digest, filename = ARCHIVE.with_suffix(".tgz.sha256").read_text(encoding="ascii").split()
if (filename != ARCHIVE.name or hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != digest
        or hashlib.sha256(CLIENT.read_bytes()).hexdigest() != CLIENT_SHA):
    raise ValueError("The packaged IRIS module or IPM client failed verification.")
session("%SYS", [*checked(f'$system.OBJ.Load("{CLIENT}","ck")'),
                 *checked('##class(%IPM.Main).Shell("enable -map -ns SC")')])
session("SC", checked(f'##class(%IPM.Main).Shell("load {ARCHIVE}")'))

# Each invited judge has its own SC data and routines. The cloud adapter
# extends the package's namespace guard without changing the release ZIP.
source = Path("/opt/crunchco/ipm/src/cls/CrunchCo/Hilltop.cls").read_text(encoding="utf-8")
guard = 'if $namespace\'="SC" { return "{""error"":""use_sc_namespace""}" }'
with tarfile.open(ARCHIVE) as package:
    packaged = package.extractfile("src/cls/CrunchCo/Hilltop.cls").read()
if source.encode("utf-8") != packaged or source.count(guard) != 1:
    raise ValueError("The class for the upgrade must match the installed IPM package.")
cloud_guard = 'if ($namespace\'="SC")&&($namespace\'?1"HCJ"2N) { return "{""error"":""use_sc_namespace""}" }'
cloud_class = Path("/tmp/CrunchCo.Hilltop.cls")
cloud_class.write_text(source.replace(guard, cloud_guard), encoding="utf-8")
session("SC", checked(f'$system.OBJ.Load("{cloud_class}","ck")'))

prepared = session("SC", ['write !,##class(CrunchCo.Hilltop).PrepareData(),!',
                           'write !,"TEMPLATE|",$get(^CrunchCo.HilltopCase("issueUid")),!'], timeout=630)
if DATA_READY not in prepared.splitlines() or "TEMPLATE|" not in prepared.splitlines():
    raise RuntimeError("The private image did not produce a clean, verified Hilltop template.")
print("Verified the pinned data and compiled a clean warehouse template with no saved shift.", flush=True)
