"""Start the organizer-cloud gateway with separate, persistent IRIS warehouses."""
import functools
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

import gateway

ROOT = Path(__file__).resolve().parent
# Retain the RC30 storage path and cookie derivation for returning judges.
STATE = Path("/data/crunchco-rc30")
PORT = 52773
sys.path.insert(0, "/opt/crunchco")
from compose import web


def configuration():
    origin = os.environ.get("HILLTOP_ORIGIN", "")
    url = urlsplit(origin)
    if (not url.hostname or origin != f"{url.scheme}://{url.netloc}" or url.username
            or url.password or origin != origin.lower()
            or not (url.scheme == "https" or (url.scheme == "http" and url.hostname == "127.0.0.1"))):
        raise ValueError("Set HILLTOP_ORIGIN to the exact judge-facing HTTPS origin.")
    hashes = os.environ.get("HILLTOP_INVITE_DIGESTS", "").split(",")
    if (not 1 <= len(hashes) <= 24 or len(hashes) != len(set(hashes))
            or any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in hashes)):
        raise ValueError("The invitation list must contain unique SHA-256 digests.")
    expiry = os.environ.get("HILLTOP_ACCESS_UNTIL", "")
    if not re.fullmatch(r"[0-9]{10}", expiry):
        raise ValueError("Set HILLTOP_ACCESS_UNTIL to the UTC epoch expiry.")
    return {"origin": origin, "deployment": hashlib.sha256(("rc30:" + origin).encode()).hexdigest(),
            "expires": int(expiry), "grants": {f"HCJ{n:02}": item for n, item in enumerate(hashes, 1)}}


def prepare_databases(grants):
    directory = STATE / "warehouses"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    for seat in grants:
        database = directory / seat
        if not database.exists():
            with tempfile.TemporaryDirectory(prefix="prepare-", dir=directory) as work:
                staging = Path(work) / seat
                staging.mkdir()
                shutil.copy2(ROOT / "seed/IRIS.DAT", staging / "IRIS.DAT")
                (staging / "stream").mkdir()
                staging.rename(database)
        if not (database / "IRIS.DAT").is_file():
            raise ValueError(f"Warehouse {seat} has an incomplete persistent database.")
    cpf = Path("/usr/irissys/iris.cpf")
    lines = cpf.read_text(encoding="ascii").splitlines()
    new_lines = list(lines)
    for section, values in (
        ("Databases", [f"{seat}={directory / seat}/" for seat in grants]),
        ("Namespaces", [f"{seat}={seat}" for seat in grants]),
    ):
        start = new_lines.index(f"[{section}]") + 1
        after = next(i for i in range(start, len(new_lines)) if new_lines[i].startswith("["))
        current = dict(line.split("=", 1) for line in new_lines[start:after] if "=" in line)
        for row in values:
            key, value = row.split("=", 1)
            if key in current and current[key] != value:
                raise ValueError("The private warehouse mapping has changed.")
        new_lines[start:start] = [row for row in values if row.split("=", 1)[0] not in current]
    if new_lines != lines:
        cpf.write_text("\n".join(new_lines) + "\n", encoding="ascii")


def native(namespace, expression):
    process = subprocess.run(
        ["iris", "session", "IRIS", "-U", namespace],
        input='set answer=' + expression + '\nwrite !,"TICKET|",answer,!\nhalt\n',
        capture_output=True, text=True, timeout=35,
    )
    rows = [line[7:] for line in process.stdout.splitlines() if line.startswith("TICKET|")]
    if process.returncode or len(rows) != 1 or not rows[0]:
        raise web.Problem(503, "IRIS could not open the ticket.")
    return rows[0]


class InvitationDeskHandler(web.Handler):
    def station(self):
        # One invitation owns this IRIS inspection. Never use the label for access.
        issue = self.server.warehouse.issue
        return hashlib.sha256(("invitation-desk:" + issue).encode("ascii")).hexdigest()[:8].upper()


class PrivateWarehouses:
    def __init__(self, grants):
        self.locks = {seat: threading.Lock() for seat in grants}
        self.servers = {}
        self.template = web.page()

    def call(self, seat, method, path, body=None, match=None):
        if seat not in self.locks:
            raise gateway.Denied(503, "This warehouse is temporarily unavailable.")
        with self.locks[seat]:
            server = self.servers.get(seat)
            if server is None:
                try:
                    warehouse = web.Warehouse(run=functools.partial(native, seat))
                except (web.Problem, KeyError, ValueError, OSError, subprocess.SubprocessError):
                    raise gateway.Denied(503, "The warehouse is starting. Please try again.") from None
                server = ThreadingHTTPServer(("127.0.0.1", 0), InvitationDeskHandler)
                server.page, server.warehouse = self.template, warehouse
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self.servers[seat] = server
        return gateway.upstream(seat, method, path, body, match, host="127.0.0.1", port=server.server_port)


def start():
    config = configuration()
    prepare_databases(config["grants"])
    arguments = list(sys.argv[2:])
    if "--after" in arguments:
        raise ValueError("The private deployment supplies the IRIS after-start command.")
    if "--ISCAgent" not in arguments:
        arguments.extend(["--ISCAgent", "false"])
    os.execv("/iris-main", ["/iris-main", *arguments, "--after",
                           "python3 -B /opt/crunchco-cloud/cloud.py open"])


def after_start():
    # Finish the local upgrade before opening any invitation or ticket.
    import upgrade
    config = configuration()
    sessions = gateway.Sessions(config, STATE / "sessions.sqlite3")
    upgrade.run(STATE, sessions, native)
    with (STATE / "gateway.log").open("a", encoding="utf-8") as log:
        subprocess.Popen([sys.executable, "-B", "-u", __file__, "serve"], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def serve():
    config = configuration()
    warehouses = PrivateWarehouses(config["grants"])
    sessions = gateway.Sessions(config, STATE / "sessions.sqlite3")
    with gateway.Server(("0.0.0.0", PORT), config, sessions, warehouses.call) as server:
        server.serve_forever()


def health():
    config = configuration()
    conn = HTTPConnection("127.0.0.1", PORT, timeout=4)
    try:
        conn.request("GET", "/healthz", headers={"Host": urlsplit(config["origin"]).netloc})
        response = conn.getresponse()
        response.read()
        if response.status != 200:
            raise RuntimeError("The private invitation gateway is unavailable.")
    finally:
        conn.close()


if __name__ == "__main__":
    {"start": start, "open": after_start, "serve": serve, "health": health}[sys.argv[1]]()
