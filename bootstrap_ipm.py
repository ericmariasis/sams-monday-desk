"""Enable the pinned, local IPM client for SC inside the private practice container."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys

CLIENT = Path(__file__).resolve().parent / "packages/ipm-client/zpm-0.10.7.xml"
SHA256 = "e04fbd077e179a39d55518292e949f95359d64f298467a559c105f9e07fa45af"


def enable(cid):
    if not re.fullmatch(r"[0-9a-f]{64}", cid):
        raise ValueError("Use the fresh container ID returned by the Hilltop installer.")
    if hashlib.sha256(CLIENT.read_bytes()).hexdigest() != SHA256:
        raise ValueError("The IPM client differs from the official v0.10.7 release.")
    subprocess.run(["docker", "cp", str(CLIENT), cid+":/tmp/crunchco-ipm-client.xml"], check=True)
    cmds = [
        'set sc=$system.OBJ.Load("/tmp/crunchco-ipm-client.xml","ck")',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt',
        'set sc=##class(%IPM.Main).Shell("enable -map -ns SC")',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt',
        'zn "SC"',
        'set sc=##class(%IPM.Main).Shell("version")',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt',
        'write !,"IPM_READY|",$namespace,!', 'halt', '',
    ]
    p = subprocess.run(["docker","exec","-i",cid,"iris","session","IRIS","-U","%SYS"],
                       input="\n".join(cmds), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
    if p.returncode or "IPM_READY|SC" not in p.stdout.splitlines() or "0.10.7" not in p.stdout:
        raise RuntimeError("Could not enable the packaged IPM 0.10.7 client in SC.\n"+p.stdout[-4000:])
    print("Official IPM client 0.10.7 verified and enabled in SC from the local kit.", flush=True)


if __name__ == "__main__":
    try:
        enable(sys.argv[1])
    except (OSError, IndexError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
