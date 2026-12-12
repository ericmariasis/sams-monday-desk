"""Copy a stopped judge installation to a new volume, or verify its fingerprint.

Run in a helper container with /source mounted read-only. See hosting/README.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path


def fingerprint(root):
    if root.is_symlink() or not (root / "sessions.sqlite3").is_file():
        raise ValueError("Expected the private invitation store.")
    paths = sorted(root.rglob("*"))
    if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in paths):
        raise ValueError("Expected only ordinary files and directories.")
    files = [p for p in paths if p.is_file()]
    digest = hashlib.sha256()
    for path in files:
        file_hash = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(2**20), b""):
                file_hash.update(block)
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + file_hash.digest())
    databases = list(root.glob("warehouses/HCJ[0-9][0-9]/IRIS.DAT"))
    if not databases:
        raise ValueError("No Hilltop databases found.")
    return dict(sha256=digest.hexdigest(), files=len(files), databases=len(databases),
                labels=len(list(root.glob("pack-choices/*.txt"))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["copy", "verify"])
    parser.add_argument("--expected", help="Refuse a different snapshot SHA-256.")
    args = parser.parse_args()
    source, destination = Path("/source"), Path("/data")
    if not source.is_mount() or not (os.statvfs(source).f_flag & os.ST_RDONLY):
        raise ValueError("Mount the stopped source read-only at /source.")
    tree = source / "crunchco-rc30"
    state = fingerprint(tree)
    if args.expected and args.expected != state["sha256"]:
        raise ValueError("The supplied snapshot fingerprint does not match.")
    if args.action == "copy":
        if not destination.is_mount() or any(destination.iterdir()):
            raise ValueError("Mount a new, empty destination volume at /data.")
        # Keep numeric owners and permissions, including the private session database.
        import subprocess
        subprocess.run(["cp", "-a", str(tree), str(destination / ".staged")], check=True)
        if fingerprint(destination / ".staged") != state or fingerprint(tree) != state:
            raise ValueError("The source or copy changed. Do not start this volume.")
        (destination / ".staged").rename(destination / tree.name)
    print(json.dumps(dict(action=args.action, **state)))


if __name__ == "__main__":
    main()
