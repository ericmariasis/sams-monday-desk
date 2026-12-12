"""Download and verify the fixed organizer revision used by Sam's Monday Desk."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO = "isc-chlangle/sc-developer-contest-setup"
REV = "90f15b90705043aab2cd79092db925acc3604a62"
MANIFEST_SHA256 = "0dbffa1378adc93afbc8efe952cf83378af58181c17607a977118924aaac4d8f"
LOCK = Path(__file__).resolve().parent / "data/contest-lock.json"


def manifest():
    lock=json.loads(LOCK.read_text(encoding="utf-8"))
    if (lock.get("schema"),lock.get("repository"),lock.get("revision"))!=(1,REPO,REV):
        raise ValueError("Contest manifest does not identify the pinned organizer revision.")
    files=lock["files"]
    if len(files)!=16 or any(not re.fullmatch(r"[A-Za-z]+\.csv",n)
          or not re.fullmatch(r"[0-9a-f]{64}",item["sha256"])
          or not 0<item["bytes"]<=10_000_000 for n,item in files.items()):
        raise ValueError("Invalid contest input list.")
    canonical="".join(f"{s['sha256']}  {n}\n" for n,s in sorted(files.items())).encode("ascii")
    if lock["sha256_manifest"]!=MANIFEST_SHA256 or hashlib.sha256(canonical).hexdigest()!=MANIFEST_SHA256:
        raise ValueError("Contest manifest checksum mismatch. Extract a fresh release.")
    return files


def read_upstream(name, expected_size):
    url=f"https://raw.githubusercontent.com/{REPO}/{REV}/dataset/{name}"
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={"User-Agent":"Sams-Monday-Desk-setup"}),timeout=45) as stream:
                if not stream.geturl().startswith("https://"):
                    raise ValueError("Contest download requires HTTPS.")
                return stream.read(expected_size+1)
        except (OSError, URLError) as exc:
            if isinstance(exc,HTTPError) and exc.code<500 and exc.code not in (408,429):
                raise
            if isinstance(getattr(exc,"reason",exc),ssl.SSLCertVerificationError):
                if os.name!="nt":
                    raise
                # Some Windows Python installations use a different CA store than the OS.
                curl=Path(os.environ["SystemRoot"])/"System32/curl.exe"
                if not curl.is_file():
                    raise
                return subprocess.check_output([str(curl),"--proto","=https","--fail","--silent","--show-error",
                        "--connect-timeout","12","--max-time","60","--max-filesize",str(expected_size),url],timeout=65)
            if attempt==2:
                raise
            time.sleep(1+attempt)


def validate(data,name,entry):
    if len(data)!=entry["bytes"] or hashlib.sha256(data).hexdigest()!=entry["sha256"]:
        raise ValueError(f"Contest data checksum mismatch for {name}. Remove that file from the local cache if present, then retry.")


def fetch_verified(target_dir):
    files=manifest()
    cache=Path(target_dir).absolute()
    root=cache/REV
    if root.resolve()!=root:
        raise ValueError("The contest cache must be a local directory without links.")
    root.mkdir(parents=True,exist_ok=True)
    missing=[]
    for name,entry in sorted(files.items()):
        p=root/name
        if p.is_symlink() or p.resolve()!=p:
            raise ValueError(f"Linked contest cache entry {name}.")
        if p.exists():
            if not p.is_file() or p.stat().st_size!=entry["bytes"]:
                raise ValueError(f"Contest data checksum mismatch for cached {name}. Remove that cache entry and retry.")
            validate(p.read_bytes(),name,entry)
        else:
            missing.append(name)
    if missing:
        print(f"Fetching {len(missing)} organizer files from {REPO} at {REV}.",flush=True)
        with tempfile.TemporaryDirectory(prefix="pending-",dir=root) as tmp:
            def fetch(name):
                try:
                    data=read_upstream(name,files[name]["bytes"])
                except (OSError,subprocess.SubprocessError) as exc:
                    raise RuntimeError(f"Unable to fetch {name} from the pinned organizer source. Check internet access and retry: {exc}") from exc
                validate(data,name,files[name])
                (Path(tmp)/name).write_bytes(data)
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(fetch,missing))
            for name in missing:
                os.replace(Path(tmp)/name,root/name)
    print(f"Verified {len(files)} organizer files at {REV} ({len(missing)} fetched, {len(files)-len(missing)} cached). Manifest SHA-256 {MANIFEST_SHA256}.",flush=True)
    return root
