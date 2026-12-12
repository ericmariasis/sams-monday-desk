"""Read outdoor relative humidity at Harrisburg Capital City Airport (KCXY)."""

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen


WAREHOUSE = "LOC-WARE-001"
STATION_ID = "KCXY"
LATEST_URL = "https://tgftp.nws.noaa.gov/data/observations/metar/decoded/KCXY.TXT"
REPLAY_FILE = Path(__file__).resolve().parent / "data" / "weather" / "KCXY.csv"


def observation(observed_at, relative_humidity):
    if not 0 <= relative_humidity <= 100:
        raise ValueError("Relative humidity must be a percentage from 0 to 100.")
    return {
        "warehouse": WAREHOUSE,
        "stationId": STATION_ID,
        "observedAt": observed_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "relativeHumidityPct": relative_humidity,
    }


def load_replay():
    """Return the eight dated, archived weather observations in time order."""
    readings = []
    with REPLAY_FILE.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            stamp = datetime.strptime(row["observedAtUTC"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            reading = observation(stamp, int(row["relativeHumidityPct"]))
            if readings and reading["observedAt"] <= readings[-1]["observedAt"]:
                raise ValueError("Archived weather timestamps must be unique and increasing.")
            readings.append(reading)
    return readings


def parse_latest_report(report, *, now=None):
    """Extract the station's reported RH and observation time from a NOAA decoded METAR."""
    lines = report.strip().splitlines()
    if not lines or f"({STATION_ID})" not in lines[0]:
        raise ValueError(f"NOAA report does not identify station {STATION_ID}.")
    timestamp = re.search(r"/ (\d{4}\.\d{2}\.\d{2} \d{4}) UTC\s*$", report, re.MULTILINE)
    humidity = re.search(r"^Relative Humidity:[ \t]*(\d+(?:\.\d+)?)%[ \t\r]*$", report, re.MULTILINE)
    if not timestamp or not humidity:
        raise ValueError("NOAA report has no usable UTC observation time or relative humidity percentage.")
    observed_at = datetime.strptime(timestamp[1], "%Y.%m.%d %H%M").replace(tzinfo=timezone.utc)
    current = now if now is not None else datetime.now(timezone.utc)
    age = current - observed_at
    if age > timedelta(hours=3) or age < -timedelta(minutes=5):
        raise ValueError(f"NOAA observation {observed_at.isoformat()} is outside the live freshness window.")
    return observation(observed_at, float(humidity[1]))


def fetch_latest():
    """Fetch a single observation. A failed fetch never substitutes a fixture value."""
    request = Request(LATEST_URL, headers={"User-Agent": "CrunchCo-Holiday-Rush/1.0", "Accept": "text/plain"})
    with urlopen(request, timeout=15) as response:
        report = response.read(32769)
    if len(report) > 32768:
        raise ValueError("Unexpectedly long NOAA station report.")
    return parse_latest_report(report.decode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--latest", action="store_true", help="Fetch a current NOAA report instead of the offline replay.")
    args = parser.parse_args()
    try:
        result = fetch_latest() if args.latest else load_replay()
    except (OSError, ValueError) as error:
        sys.exit(f"Weather observation unavailable: {error}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
