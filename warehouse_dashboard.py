"""Install the three warehouse KPI gauges in SCO Workbench and verify their chart data."""

import argparse
import base64
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from pick_lot import ROOT


LAYOUT = ROOT / "analytics/warehouse-dashboard.json"
WORKBENCH_REV = "552b3cc1b62d53aa243974c37907c635479b2d9f"
IMAGE = "holiday-sco-workbench:" + WORKBENCH_REV[:12]
SOURCE = "https://github.com/intersystems-community/sco-workbench.git#" + WORKBENCH_REV
COMPANION = "workbench-" + WORKBENCH_REV[:12] + "-linux-amd64.tar.gz"
COMPANION_TAG = "holiday-workbench-prebuilt:" + WORKBENCH_REV[:12] + "-amd64"
WORKBENCH_LABEL = "org.crunchco.demo.role=workbench"


class WorkbenchSetupError(RuntimeError):
    """The running Workbench remains available for setup and another layout attempt."""

    def __init__(self, origin, reason):
        super().__init__(str(reason))
        self.origin = origin


def weather_case(request):
    """Save the review copy of the native field map. Workbench owns its draft/deploy status."""
    spec = json.loads((ROOT / "analytics/weather-integration-case.json").read_text(encoding="utf-8"))
    cases = "/api/data-integration/cases"
    listing = request(cases)["cases"]
    if not any(case["id"] == spec["id"] for case in listing):
        saved = request(cases + "/save", "POST", {"case": spec})
        if saved.get("ok") is not True or saved.get("id") != spec["id"]:
            raise RuntimeError("Workbench did not save the KCXY field map.")
    row = request(cases + "/" + spec["id"])["case"]
    definition = row["definition"]
    differing = [k for k,v in spec.items() if k != "source" and definition.get(k) != v]
    # Workbench adds blank redacted credential fields even for a file adapter.
    differing.extend("source." + k for k,v in spec["source"].items() if definition.get("source", {}).get(k) != v)
    if row["name"] != spec["name"] or differing:
        raise RuntimeError("The KCXY Workbench case differs in " + ", ".join(differing or ["name"])
                           + ". The existing case was left untouched.")
    print("Verified Workbench Data Integration saved case 'KCXY outdoor humidity': CSV file source, "
          "four mapped fields to Holiday.HumidityReading. Native hosts are installed by the project launcher.", flush=True)


def install_layout(origin, *, include_weather_case=False):
    """Add missing tiles to the Workbench layout after confirming all three gauges render."""
    location = urlsplit(origin)
    if location.scheme not in {"http", "https"} or not location.hostname or location.username or location.password:
        raise ValueError("Pass the HTTP(S) address of your SCO Workbench.")
    if location.path not in {"", "/"} or location.query or location.fragment:
        raise ValueError("Pass the base address of Workbench, without a page path.")
    origin = origin.rstrip("/")
    client = build_opener(ProxyHandler({}))
    headers = {"Accept": "application/json"}

    def request(path, method="GET", payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        req = Request(origin + path, data=body, method=method, headers=headers)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with client.open(req, timeout=40) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code in (502, 503, 504):
                raise ConnectionError(f"Workbench {method} {path} returned HTTP {error.code}.") from error
            raise RuntimeError(f"Workbench {method} {path} returned HTTP {error.code}.") from error

    token = request("/config.json").get("apiToken")
    if not token:
        raise RuntimeError("Workbench did not supply its browser API configuration.")
    headers["Authorization"] = "Bearer " + token
    readiness = request("/api/preflight")
    if readiness.get("ok") is not True:
        reason = readiness.get("reason", "unknown")
        detail = readiness.get("detail", "")
        path = urlsplit(readiness.get("endpoint", "")).path
        http_status = detail if re.fullmatch(r"HTTP [1-5]\d{2}", detail) else ""
        diagnosis = " ".join(x for x in ("GET", path, reason, http_status) if x)
        if reason in ("unreachable", "timeout") or (
            reason == "http-error" and detail in ("HTTP 502", "HTTP 503", "HTTP 504")
        ):
            raise ConnectionError(f"Workbench is waiting for SCO: {diagnosis}")
        raise RuntimeError(f"Workbench could not open SCO: {diagnosis}")
    template = json.loads(LAYOUT.read_text(encoding="utf-8"))
    readings = {}
    for tile in template["tiles"]:
        selection = tile["selection"]
        kpi = selection["kpi"]
        chart = request("/api/dashboard/chart-data", "POST", {"source": "kpi", "kpi": kpi})
        series = chart.get("series", [])
        values = series[0].get("data", []) if len(series) == 1 else []
        if (len(values) != 1 or type(values[0]) not in (int, float)
                or not math.isfinite(values[0]) or not 0 <= values[0] <= 100):
            raise RuntimeError(f"Workbench returned no valid scalar percentage for {kpi}.")
        spec = request("/api/dashboard/chart-spec", "POST", {"type": selection["chartType"], "chartData": chart})
        if spec.get("type") != selection["chartType"] or not spec.get("spec", {}).get("series"):
            raise RuntimeError(f"Workbench could not build the gauge for {kpi}.")
        readings[kpi] = values[0]

    layout_api = "/api/dashboard/layout"
    current = request(layout_api)["config"]
    if current["schemaVersion"] != template["schemaVersion"]:
        raise RuntimeError("The running Workbench uses a different dashboard layout version.")
    saved = {tile["id"]: tile for tile in current["tiles"]}
    additions = []
    for tile in template["tiles"]:
        existing = saved.get(tile["id"])
        if existing is None:
            additions.append(tile)
        elif existing.get("selection") != tile["selection"]:
            raise RuntimeError(f"Workbench already uses tile ID {tile['id']} for another selection.")
    if additions:
        # Workbench saves a single layout; retain its tile order and user-customized titles/sizes.
        updated = {**current, "tiles": current["tiles"] + additions}
        if request(layout_api)["config"] != current:
            raise RuntimeError("The dashboard changed while the tiles were being checked. Run the command again.")
        if request(layout_api, "PUT", {"config": updated}).get("ok") is not True:
            raise RuntimeError("Workbench did not save the updated warehouse layout.")
        if request(layout_api)["config"] != updated:
            raise RuntimeError("The layout returned by Workbench differs from the saved layout.")
    print("Verified SCO Workbench gauges: " + ", ".join(f"{name} {value:g}%" for name, value in readings.items()),
          flush=True)
    if include_weather_case:
        weather_case(request)
    return readings


def attach_inspection_link(workbench, desk_origin, directory):
    """Add the local inspection link to this disposable Workbench's static dashboard."""
    from verify_rest import docker

    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", desk_origin) or not urlsplit(desk_origin).port:
        raise ValueError("The A3 inspection needs the running warehouse's local HTTP address.")
    # The pinned Workbench supports chart and table tiles, with no action-link setting.
    public = f"{workbench}:/app/backend/public"
    index = Path(directory) / "index.html"
    docker("cp", public + "/index.html", str(index))
    page = index.read_bytes()
    if page.count(b"</body>") != 1:
        raise RuntimeError("Cannot add the A3 inspection link to this Workbench template.")
    script = ROOT / "analytics/workbench-inspection.js"
    tag = (f'<script defer src="/{script.name}" data-inspection-url="{desk_origin}/inspection/a3"></script>\n')
    index.write_bytes(page.replace(b"</body>", tag.encode("ascii") + b"</body>"))
    docker("cp", str(script), public + "/" + script.name)
    docker("cp", str(index), public + "/index.html")


def image_info(reference):
    found = subprocess.run(["docker", "image", "inspect", reference], capture_output=True, text=True)
    return json.loads(found.stdout)[0] if found.returncode == 0 else None


def image_platform(info):
    return f"{info['Os']}/{info['Architecture']}"


def verified_companion(archive, platform):
    lock = json.loads((ROOT / "analytics/workbench-image.json").read_text(encoding="utf-8"))
    if (lock["sourceRevision"] != WORKBENCH_REV or lock["platform"] != platform
            or lock["tag"] != COMPANION_TAG or lock["archiveFilename"] != COMPANION):
        raise ValueError("the companion metadata identifies a different release")
    identities = {lock["configDigest"], lock["manifestDigest"]}
    # Classic and containerd stores can identify an image by its config, its
    # platform manifest, or the OCI index that selects that manifest.
    if lock.get("indexReferenceDigest"):
        identities.add(lock["indexReferenceDigest"])
    if not all(re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in identities):
        raise ValueError("the companion is missing its pinned image identity")
    with archive.open("rb") as payload:
        digest = hashlib.sha256()
        for chunk in iter(lambda: payload.read(1024 * 1024), b""):
            digest.update(chunk)
        if payload.tell() != lock["archiveBytes"] or digest.hexdigest() != lock["archiveSha256"]:
            raise ValueError("the companion file does not match its release checksum")
        info = image_info(COMPANION_TAG)
        if not info or info["Id"] not in identities:
            print("Loading the checksum-verified SCO Workbench companion into Docker.", flush=True)
            payload.seek(0)
            subprocess.run(["docker", "image", "load"], stdin=payload, check=True)
            info = image_info(COMPANION_TAG)
    if (not info or info["Id"] not in identities or image_platform(info) != platform
            or (info["Config"].get("Labels") or {}).get("org.opencontainers.image.revision") != WORKBENCH_REV):
        raise ValueError("Docker did not identify the expected Workbench image")
    print("Using the verified prebuilt SCO Workbench image.", flush=True)
    return info["Id"]


def select_workbench_image():
    """Prefer the optional release image when its archive and Docker identity both match."""
    platform = subprocess.check_output(
        ["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"], text=True
    ).strip()
    archive = ROOT / COMPANION
    if archive.is_file() and platform == "linux/amd64":
        try:
            return verified_companion(archive, platform)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
            print(f"Workbench companion unavailable ({error}). Using the pinned source version.", flush=True)
    elif archive.is_file():
        print(f"The Workbench companion is for linux/amd64. Using the pinned source version for {platform}.", flush=True)

    source_image = image_info(IMAGE)
    if not source_image or image_platform(source_image) != platform:
        print("Building SCO Workbench from its pinned upstream revision. The first build can take several minutes.",
              flush=True)
        subprocess.run(["docker", "build", "--tag", IMAGE, SOURCE], check=True)
    else:
        print("Using the cached SCO Workbench source image.", flush=True)
    return IMAGE


def start_workbench(cleanup, network, authorization, sco=None, *, desk_origin=None):
    """Start the pinned upstream Workbench on the demo network and publish it on loopback."""
    from verify_rest import container, docker

    image = select_workbench_image()
    user, password = base64.b64decode(authorization.removeprefix("Basic ")).decode().split(":", 1)
    with tempfile.TemporaryDirectory() as directory:
        env_file = Path(directory) / "workbench.env"
        env_file.write_text(
            f"SCO_USER={user}\nSCO_PASSWORD={password}\nSCO_NAMESPACE=sc\nSCO_HOST=holiday-kpi\n"
            "SCO_WEB_PORT=80\nBIND_HOST=0.0.0.0\n", encoding="utf-8", newline="\n")
        workbench = container(cleanup, network, image, "--label", WORKBENCH_LABEL,
                              "--env-file", str(env_file), "-p", "127.0.0.1::3000")
        if desk_origin is not None:
            attach_inspection_link(workbench, desk_origin, directory)
    docker("start", workbench)
    port = int(docker("port", workbench, "3000/tcp").split(":")[-1])
    origin = f"http://127.0.0.1:{port}"
    print("Checking the Workbench connection and warehouse gauges...", flush=True)
    deadline = time.monotonic() + 90
    attempted_version_repair = False
    while True:
        try:
            readings = install_layout(origin, include_weather_case=True)
            break
        except (URLError, TimeoutError, ConnectionError):
            if time.monotonic() >= deadline:
                raise WorkbenchSetupError(origin, "Workbench startup exceeded 90 seconds. Check the Workbench setup page.")
            if docker("inspect", "--format", "{{.State.Running}}", workbench) != "true":
                raise RuntimeError("The SCO Workbench container exited during startup.")
            time.sleep(1)
        except RuntimeError as error:
            if not attempted_version_repair and "http-error HTTP 500" in str(error) and sco:
                from workbench_version import ensure_version
                attempted_version_repair = True
                try:
                    ensure_version(sco, workbench)
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as cause:
                    raise WorkbenchSetupError(origin, cause) from cause
                continue
            raise WorkbenchSetupError(origin, error) from error
    expected = {"HolidayExpiringInventory": 64569 / 122783 * 100,
                "HolidaySupplierOnTime": 994 / 1667 * 100, "HolidayWarehouseHumidity": 89}
    for name, raw in expected.items():
        if not math.floor(raw) <= readings[name] <= math.ceil(raw):
            raise RuntimeError(f"Unexpected Workbench gauge {name}: {readings[name]}%.")
    return origin


def locate_demo(sco):
    """Find the Workbench serving this disposable SCO instance."""
    from verify_rest import docker

    if not re.fullmatch(r"[a-f0-9]{12,64}", sco):
        raise ValueError("Supply the SCO container ID printed by the warehouse verifier.")
    networks = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", sco))
    network = next((name for name in networks if re.fullmatch(r"holiday-rest-[a-f0-9]{32}", name)), None)
    if not network:
        raise ValueError("This container is not on a running holiday demo network.")
    workbench = docker("ps", "-q", "--filter", "network=" + network, "--filter", "label=" + WORKBENCH_LABEL).split()
    if not workbench:
        # Older demo sessions were launched without a role label.
        workbench = docker("ps", "-q", "--filter", "network=" + network, "--filter", "ancestor=" + IMAGE).split()
    if len(workbench) != 1:
        raise RuntimeError("Could not identify a single running demo Workbench.")
    return workbench[0]


def repair_demo(sco):
    from verify_rest import docker
    from workbench_version import ensure_version

    workbench = locate_demo(sco)
    ensure_version(sco, workbench)
    port = int(docker("port", workbench, "3000/tcp").split(":")[-1])
    origin = f"http://127.0.0.1:{port}"
    install_layout(origin)
    print(f"Open {origin}/workbench?view=dashboard", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", nargs="?", help="Address of a running SCO Workbench connected to the three installed KPIs")
    parser.add_argument("--repair-version", metavar="SCO_CONTAINER",
                        help="Verify access to native SCO version metadata and finish Workbench installation")
    args = parser.parse_args()
    try:
        if bool(args.origin) == bool(args.repair_version):
            parser.error("Provide the Workbench address or --repair-version.")
        if args.repair_version:
            repair_demo(args.repair_version)
        else:
            install_layout(args.origin)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
