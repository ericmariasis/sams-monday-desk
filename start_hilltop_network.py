"""Retry a new Compose install if Docker has exhausted its default address pools."""
import json
from pathlib import Path
import subprocess
import sys

from desk_session import FALLBACK_RANGE, FALLBACK_PREFIX, allocated_subnets


def choose_subnet(networks):
    used = [network for network in networks if network.version == 4]
    for candidate in FALLBACK_RANGE.subnets(new_prefix=FALLBACK_PREFIX):
        if all(not candidate.overlaps(network) for network in used):
            return str(candidate)
    raise RuntimeError("No unused practice subnet was found. No Docker resources were changed.")


def start():
    here = Path(__file__).resolve().parent
    compose = ["docker", "compose", "-f", "compose.yaml"]
    containers = subprocess.check_output([*compose, "ps", "-a", "-q"], cwd=here, text=True)
    if containers.strip():
        raise RuntimeError("This project already has a container. Check docker compose ps -a before retrying.")
    subnet = choose_subnet(allocated_subnets())
    override = {"networks": {"default": {"ipam": {"config": [{"subnet": subnet}]}}}}
    print("Starting this practice project on", subnet, "without changing Docker settings.", flush=True)
    subprocess.run([*compose, "-f", "-", "up", "-d", "--wait"],
                   input=json.dumps(override), text=True, cwd=here, check=True)


if __name__ == "__main__":
    try:
        start()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Hilltop startup failed. {exc}")

