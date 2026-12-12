"""After IRIS starts, install or reopen the local IPM module, then start its browser."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PACKAGES = HERE.parent / "packages"
CLIENT = PACKAGES / "ipm-client/zpm-0.10.7.xml"
CLIENT_SHA = "e04fbd077e179a39d55518292e949f95359d64f298467a559c105f9e07fa45af"
ARCHIVE = PACKAGES / "crunchco-hilltop-1.0.0.tgz"
DATA_READY = "HILLTOP-DATA-READY|80aa4cd60c4f0222887388cdbb1b2215d54637a943a1b1dd34b0d3c9d09787b4"


def session(namespace, lines, timeout=320):
    proc = subprocess.run(["iris","session","IRIS","-U",namespace],
                          input="\n".join([*lines,'write !,"CRUNCHCO_OK",!','halt','']),
                          capture_output=True,text=True,timeout=timeout)
    out=re.sub(r"\x1b\[[0-9;]*m","",proc.stdout)
    if proc.returncode or "CRUNCHCO_OK" not in out.splitlines():
        raise RuntimeError("IRIS setup failed in "+namespace+"\n"+(out+proc.stderr)[-3800:])
    return out


def checked(expression):
    return ["set sc="+expression,'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt']


def main():
    digest, name=ARCHIVE.with_suffix(".tgz.sha256").read_text(encoding="ascii").split()
    if (hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()!=digest or name!=ARCHIVE.name
            or hashlib.sha256(CLIENT.read_bytes()).hexdigest()!=CLIENT_SHA):
        raise ValueError("The local package or IPM client failed its checksum. Extract a fresh release.")
    has_lookups=('(##class(%Dictionary.CompiledMethod).%ExistsId("CrunchCo.Hilltop||Dispatch")'
                 '&&##class(%Dictionary.CompiledMethod).%ExistsId("CrunchCo.Hilltop||StoreTickets")'
                 '&&##class(%Dictionary.CompiledMethod).%ExistsId("CrunchCo.Hilltop||ChoosePack")'
                 '&&##class(%Dictionary.CompiledMethod).%ExistsId("CrunchCo.Hilltop||Dashboard"))')
    # The module version also identifies older private builds with the same
    # method names. Reinstall when their store result format predates this archive.
    current_module = f'({has_lookups}&&($get(^CrunchCo.HilltopCase("moduleSha256"))="{digest}"))'
    probe=session("SC",['write !,"HILLTOP|",##class(%Dictionary.CompiledClass).%ExistsId("CrunchCo.Hilltop"),"|",'+current_module+',!']).splitlines()
    if "HILLTOP|0|0" in probe:
        print("Installing the local IPM client and warehouse in fresh SC.",flush=True)
        session("%SYS",[*checked(f'$system.OBJ.Load("{CLIENT}","ck")'),
                        *checked('##class(%IPM.Main).Shell("enable -map -ns SC")')])
    elif "HILLTOP|1|0" in probe:
        print("Updating the installed warehouse from the verified local package.",flush=True)
    elif "HILLTOP|1|1" not in probe:
        raise RuntimeError("IRIS could not identify the installed warehouse.")
    if "HILLTOP|1|1" not in probe:
        loaded=session("SC",[*checked(f'##class(%IPM.Main).Shell("load {ARCHIVE}")'),
                             f'if {has_lookups} set ^CrunchCo.HilltopCase("moduleSha256")="{digest}"',
                             'write !,"LOOKUPS|",'+current_module+',!'])
        if "LOOKUPS|1" not in loaded.splitlines():
            raise RuntimeError("The installed package did not provide the store ticket and dispatch lookups or warehouse dashboard.")
    listing=session("SC",checked('##class(%IPM.Main).Shell("list")'))
    if not re.search(r"\bcrunchco-hilltop\s+1\.0\.0\b",listing):
        raise RuntimeError("Could not confirm crunchco-hilltop 1.0.0 in SC.")
    print("Preparing Hilltop from the pinned contest data...",flush=True)
    prepared=session("SC",['write !,##class(CrunchCo.Hilltop).PrepareData(),!'],timeout=630)
    if DATA_READY not in prepared.splitlines():
        raise RuntimeError("Pinned contest data setup failed.\n"+prepared[-4000:])
    print(prepared.strip(),flush=True)
    print("Using crunchco-hilltop 1.0.0 in SC. Starting the browser service.",flush=True)
    # Detach from the short-lived iris-main --after command. Keep iris-main as the
    # container supervisor so stop/start use the vendor's normal shutdown path.
    with Path("/tmp/crunchco-browser.log").open("a",encoding="utf8") as logfile:
        subprocess.Popen([sys.executable,"-u","-B",str(HERE/"web.py")],stdin=subprocess.DEVNULL,
                         stdout=logfile,stderr=subprocess.STDOUT,start_new_session=True)


if __name__=="__main__":
    main()
