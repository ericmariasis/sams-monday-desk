"""Own, label and recover the Docker resources of one warehouse desk launch.

Every launch creates one network and a few containers. A launcher that is stopped with
Enter or Ctrl+C removes them. A launcher whose terminal closes, or whose process is killed,
cannot. The next launch therefore looks for those leftovers and removes them, but only
when it can prove both that this launcher created them and that their launcher has exited:

* Ownership: every network and container carries ``org.crunchco.desk.*`` labels written
  when Docker created it. Unlabeled resources, including networks from releases before
  these labels, are never removed.
* Liveness: while it runs, each launcher holds an exclusive operating-system lock on a
  session file in this user's local state folder. The operating system releases that lock
  however the process ends, so a lock that can be taken belongs to an exited launcher.
  Sessions recorded on another computer sharing this Docker engine are left alone.

If Docker's default address pools are already allocated, the launcher picks an unused
subnet from the reserved 198.18.0.0/15 benchmarking range for its own network instead.
It never changes Docker's settings and never prunes other resources.
"""

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PREFIX = "org.crunchco.desk."
OWNER_LABEL = PREFIX + "owner"
OWNER = "sams-monday-desk"
SESSION_LABEL = PREFIX + "session"
HOST_LABEL = PREFIX + "host"
PID_LABEL = PREFIX + "pid"
STARTED_LABEL = PREFIX + "started"
NETWORK_PREFIX = "holiday-rest-"
LEGACY_NETWORK = re.compile(r"holiday-rest-[0-9a-f]{32}")
FALLBACK_RANGE = ipaddress.ip_network("198.18.0.0/15")
FALLBACK_PREFIX = 28
POOL_ERRORS = ("fully subnetted", "address pool", "non-overlapping")
_LABELS = {}


def say(message):
    print(message, flush=True)


def state_dir():
    """A per-user folder shared by every extracted copy of the project on this computer."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return base / "Sams-Monday-Desk" / "launcher-sessions"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "sams-monday-desk" / "launcher-sessions"


def _try_lock(stream):
    """Take a non-blocking exclusive lock on the first byte. Return False if another process holds it."""
    stream.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(stream):
    stream.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def process_exists(pid):
    """True if a process with this ID is running. PID reuse can only make this answer more cautious."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.GetLastError() == 5  # Access denied: the process exists.
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class DeskSession:
    """One launcher's claim on the Docker resources it creates. Hold it for the launcher's lifetime."""

    def __init__(self, directory=None):
        self.id = uuid.uuid4().hex
        self.network = NETWORK_PREFIX + self.id
        self.host = socket.gethostname()
        self.pid = os.getpid()
        self.started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.directory = Path(directory) if directory else state_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.directory / (self.id + ".lock")
        self._stream = open(self.lock_path, "a+", encoding="utf-8")
        if not _try_lock(self._stream):
            self._stream.close()
            raise RuntimeError("Could not claim a new desk session file.")
        self._stream.seek(0)
        self._stream.truncate()
        # Byte 0 is the lock. Keep the description after it for anyone reading the folder.
        self._stream.write(" " + json.dumps({"pid": self.pid, "host": self.host, "started": self.started,
                                             "network": self.network, "folder": str(Path.cwd())}) + "\n")
        self._stream.flush()
        _LABELS[self.network] = self.label_args()

    def labels(self):
        return {OWNER_LABEL: OWNER, SESSION_LABEL: self.id, HOST_LABEL: self.host,
                PID_LABEL: str(self.pid), STARTED_LABEL: self.started}

    def label_args(self):
        return [arg for key, value in self.labels().items() for arg in ("--label", f"{key}={value}")]

    def close(self):
        """Release the claim after the launcher's own cleanup has run."""
        _LABELS.pop(self.network, None)
        if self._stream.closed:
            return
        try:
            _unlock(self._stream)
        except OSError:
            pass
        self._stream.close()
        try:
            self.lock_path.unlink()
        except OSError:
            pass


def labels_for(network):
    """Docker --label arguments for resources created on a session's network."""
    return list(_LABELS.get(network, ()))


def _docker(*args):
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, ["docker", args[0]], result.stdout, result.stderr)
    return result.stdout.strip()


def _rows(*args, width=1):
    return [(line.split("\t") + [""] * width)[:width] for line in _docker(*args).splitlines() if line.strip()]


def session_state(session, host, pid, directory=None):
    """Classify a labeled session as 'live', 'abandoned' or 'foreign' (another computer)."""
    if host != socket.gethostname():
        return "foreign"
    path = (Path(directory) if directory else state_dir()) / (session + ".lock")
    try:
        stream = open(path, "r+", encoding="utf-8")
    except FileNotFoundError:
        # Without a session file, fall back to the recorded process. A reused PID only delays recovery.
        try:
            return "live" if process_exists(int(pid)) else "abandoned"
        except ValueError:
            return "live"
    except OSError:
        return "live"
    with stream:
        if not _try_lock(stream):
            return "live"
        _unlock(stream)
    return "abandoned"


def find_sessions(directory=None, exclude=None):
    """Group this launcher's labeled containers and networks by session and classify each one."""
    owner = f"label={OWNER_LABEL}={OWNER}"
    fields = "\t".join("{{.Label \"%s\"}}" % key for key in (SESSION_LABEL, HOST_LABEL, PID_LABEL, STARTED_LABEL))
    sessions = {}
    for kind, rows in (
        ("containers", _rows("ps", "-a", "--filter", owner, "--format", "{{.ID}}\t{{.Names}}\t" + fields, width=6)),
        ("networks", _rows("network", "ls", "--filter", owner, "--format", "{{.ID}}\t{{.Name}}\t" + fields, width=6)),
    ):
        for identifier, name, session, host, pid, started in rows:
            if not session or session == exclude:
                continue
            entry = sessions.setdefault(session, {"session": session, "host": host, "pid": pid,
                                                  "started": started, "containers": [], "networks": []})
            entry[kind].append({"id": identifier, "name": name})
    for entry in sessions.values():
        entry["state"] = session_state(entry["session"], entry["host"], entry["pid"], directory)
    return sorted(sessions.values(), key=lambda entry: entry["started"])


def legacy_networks():
    """Unlabeled desk-style networks from earlier releases. Their owner cannot be established."""
    return [name for (name,) in _rows("network", "ls", "--filter", "name=" + NETWORK_PREFIX, "--format", "{{.Name}}")
            if LEGACY_NETWORK.fullmatch(name) and name not in _labeled_network_names()]


def _labeled_network_names():
    return {name for (name,) in _rows("network", "ls", "--filter", f"label={OWNER_LABEL}={OWNER}",
                                      "--format", "{{.Name}}")}


def recover(directory=None, exclude=None, out=say):
    """Remove only sessions proven abandoned by this launcher. Return what was found."""
    sessions = find_sessions(directory, exclude)
    for entry in sessions:
        count = f"{len(entry['containers'])} container(s) and {len(entry['networks'])} network(s)"
        if entry["state"] == "live":
            out(f"Leaving a running desk session started {entry['started']} (process {entry['pid']}): {count}.")
            continue
        if entry["state"] == "foreign":
            out(f"Leaving a desk session started on {entry['host']} at {entry['started']}: {count}.")
            continue
        # Re-read the labels at removal time so only resources still carrying this session are removed.
        session_filter = f"label={SESSION_LABEL}={entry['session']}"
        containers = _docker("ps", "-aq", "--filter", f"label={OWNER_LABEL}={OWNER}", "--filter", session_filter).split()
        if containers:
            _docker("rm", "-fv", *containers)
        networks = _docker("network", "ls", "-q", "--filter", f"label={OWNER_LABEL}={OWNER}",
                           "--filter", session_filter).split()
        if networks:
            _docker("network", "rm", *networks)
        try:
            ((Path(directory) if directory else state_dir()) / (entry["session"] + ".lock")).unlink()
        except OSError:
            pass
        entry["removed"] = True
        out(f"Recovered an interrupted desk session started {entry['started']} (process {entry['pid']}): "
            f"removed {count}.")
    return sessions


def allocated_subnets():
    ids = _docker("network", "ls", "-q").split()
    if not ids:
        return []
    networks = json.loads(_docker("network", "inspect", *ids))
    return [ipaddress.ip_network(entry["Subnet"], strict=False) for network in networks
            for entry in (network.get("IPAM", {}).get("Config") or []) if entry.get("Subnet")]


def create_network(session, out=say):
    """Create the session network with Docker's own allocation, or an unused reserved subnet if the pools are full."""
    create = ["network", "create", *session.label_args()]
    try:
        _docker(*create, session.network)
        return None
    except subprocess.CalledProcessError as error:
        message = (error.stderr or "").strip()
        if not any(marker in message.lower() for marker in POOL_ERRORS):
            raise RuntimeError("Docker could not create the desk network. " + message) from None
    out("Docker's default address pools are fully allocated to other networks. "
        "Choosing an unused subnet for this desk only; Docker's settings are unchanged.")
    # Check every network Docker knows about now. Never assume a subnet used by an earlier run is still free.
    used = [net for net in allocated_subnets() if net.version == 4]
    for subnet in FALLBACK_RANGE.subnets(new_prefix=FALLBACK_PREFIX):
        if any(net.overlaps(subnet) for net in used):
            continue
        try:
            _docker(*create, "--subnet", str(subnet), session.network)
        except subprocess.CalledProcessError as error:
            if "overlap" in (error.stderr or "").lower():
                continue  # Another program claimed it after the listing. Try the next one.
            raise RuntimeError("Docker could not create the desk network. " + (error.stderr or "").strip()) from None
        out(f"Desk network {session.network} uses {subnet}.")
        return str(subnet)
    raise RuntimeError(f"No unused subnet is available in {FALLBACK_RANGE}. "
                       "Run: python -B start_warehouse.py --cleanup")


def report(sessions, legacy, out=say):
    removed = sum(1 for entry in sessions if entry.get("removed"))
    kept = len(sessions) - removed
    out(f"Desk sessions recovered: {removed}. Running or other-computer sessions left in place: {kept}.")
    if legacy:
        out(f"{len(legacy)} older holiday-rest-* network(s) have no owner labels, so the launcher cannot tell "
            "whether they are abandoned. It left them in place. List them with: "
            "docker network ls --filter name=holiday-rest-")


def cleanup_main():
    """Remove abandoned desk sessions on this computer and report anything left in place."""
    try:
        sessions = recover()
        report(sessions, legacy_networks())
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Desk cleanup failed: {getattr(error, 'stderr', '') or error}")
