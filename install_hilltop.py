"""Install the private Hilltop package into a new, port-free contest IRIS instance."""
import argparse
import hashlib
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IMAGE = "containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3"
MODULE = "crunchco-hilltop"
VERSION = "1.0.0"
ARCHIVE = f"{MODULE}-{VERSION}.tgz"
DATA_READY = "HILLTOP-DATA-READY|80aa4cd60c4f0222887388cdbb1b2215d54637a943a1b1dd34b0d3c9d09787b4"


def archive_path():
    archive = ROOT / "packages" / ARCHIVE
    expected, filename = archive.with_suffix(".tgz.sha256").read_text(encoding="ascii").split()
    actual = hashlib.sha256(archive.read_bytes()).hexdigest()
    if actual != expected or filename != ARCHIVE:
        raise ValueError("The package does not match its release checksum. Extract a fresh copy of the judge ZIP.")
    print(f"Verified {ARCHIVE}  SHA-256 {actual}", flush=True)
    return archive


def docker(*args, timeout=60):
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def session(container, commands, timeout=180):
    result = subprocess.run(["docker", "exec", "-i", container, "iris", "session", "IRIS", "-U", "SC"],
                            input=commands + "\nhalt\n", text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    return result.returncode, result.stdout


def install(container, archive):
    end = time.monotonic() + 180
    while True:
        code, output = session(container, 'write !,"NAMESPACE|",$namespace,!')
        if not code and "NAMESPACE|SC" in output.splitlines():
            break
        if time.monotonic() > end:
            raise RuntimeError("The fresh SC namespace did not start.\n" + output[-1200:])
        time.sleep(2)
    code, output = session(container,
        'write !,"BEFORE|",##class(%Dictionary.CompiledClass).%ExistsId("CrunchCo.Hilltop"),"|",$zversion,!')
    before = next((line for line in output.splitlines() if line.startswith("BEFORE|0|")), "")
    if code or not before:
        raise RuntimeError("Could not confirm an empty Hilltop installation.")
    print("Fresh SC namespace; Hilltop absent. " + before.split("|", 2)[2], flush=True)
    subprocess.run([sys.executable, "-B", str(ROOT / "bootstrap_ipm.py"), container], check=True)
    target = "/tmp/" + ARCHIVE
    docker("cp", str(archive), f"{container}:{target}")
    print("Installing with IPM in SC: load " + target, flush=True)
    code, output = session(container, '\n'.join([
        f'set sc=##class(%IPM.Main).Shell("load {target}")',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt',
        'write !,"REGISTERED MODULES",!',
        'set sc=##class(%IPM.Main).Shell("list")',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt',
        'write !,"INSTALLED|",##class(%Dictionary.CompiledClass).%ExistsId("CrunchCo.Hilltop"),!',
    ]), timeout=360)
    # IPM colors each field of its installed-module list even when stdout is a pipe.
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    print(output.strip(), flush=True)
    registry = output.partition("REGISTERED MODULES")[2]
    if (code or "INSTALLED|1" not in registry.splitlines()
            or not re.search(r"\bcrunchco-hilltop\s+1\.0\.0\b", registry, re.I)):
        raise RuntimeError("IPM did not confirm the installed package, version and Hilltop class.")
    print("Preparing Hilltop from the pinned contest data...",flush=True)
    code, output = session(container, 'write !,##class(CrunchCo.Hilltop).PrepareData(),!', timeout=630)
    print(output.strip(),flush=True)
    if code or DATA_READY not in output.splitlines():
        raise RuntimeError("The organizer data could not be verified; the warehouse was not opened.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true", help="run the shift and independent checks without prompts")
    ap.add_argument("--keep", action="store_true", help="keep this instance after a successful review")
    ap.add_argument("--evidence", type=Path, help="write the ticket and database checks to a local JSON file")
    args = ap.parse_args()
    archive = archive_path()
    print("Docker server " + docker("version", "--format", "{{.Server.Version}}"), flush=True)
    # ONLY the immutable container ID returned by our own create is used for cleanup.
    # Outbound HTTPS retrieves the pinned organizer artifact during setup. The
    # warehouse exposes no ports and has no host mounts or registry session.
    cid = docker("create", "--label", "crunchco.review=private-ipm", IMAGE, timeout=900)
    if not re.fullmatch("[0-9a-f]{64}", cid):
        raise RuntimeError("Docker did not return the fresh container ID.")
    keep = False
    try:
        print(f"Fresh contest warehouse {cid[:12]} (no ports or host mounts).", flush=True)
        docker("start", cid)
        install(cid, archive)
        command = [sys.executable, "-B", str(ROOT / "verify_ipm_hilltop.py"), cid]
        if not args.verify:
            command.append("--walk")
        if args.evidence:
            command.extend(["--evidence", str(args.evidence.resolve())])
        subprocess.run(command, check=True)
        keep = args.keep
    finally:
        if keep:
            print(f"Kept {cid[:12]}. Reopen with python -B verify_ipm_hilltop.py {cid[:12]}",
                  flush=True)
            print(f"When finished, remove this practice database with docker rm -fv {cid[:12]}", flush=True)
        else:
            docker("rm", "-fv", cid, timeout=120)
            print("Removed this practice database and its anonymous volumes.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
