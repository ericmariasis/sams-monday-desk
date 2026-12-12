"""Reconstruct Hilltop's shift locally from the verified contest snapshot."""
import csv
import hashlib
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

# Exact canonical projection used by the previously verified 200-order exercise.
# Only its digest is distributed. The bytes are rebuilt from organizer artifacts.
SHIFT_SHA256 = "80aa4cd60c4f0222887388cdbb1b2215d54637a943a1b1dd34b0d3c9d09787b4"
HERE = Path(__file__).resolve().parent


def shift_bytes(data, reports, order_snapshot):
    def rows(name):
        with (data / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    inventory = [[r[k] for k in ("id","ProductId","LocationId","Quantity","UoM","ExpirationDate")]
                 for r in rows("productInventory.csv") if r["LocationId"] == "LOC-WARE-001"]
    needed = {r[1] for r in inventory}
    shift = {"orderBook":order_snapshot(data), "reports":reports, "inventory":inventory,
             "products":[r for r in rows("incoming/Product.csv") if r["uid"] in needed],
             "location":next(r for r in rows("incoming/Location.csv") if r["uid"] == "LOC-WARE-001")}
    payload = json.dumps(shift, ensure_ascii=False, separators=(",",":")).encode("utf-8")
    if hashlib.sha256(payload).hexdigest() != SHIFT_SHA256:
        raise ValueError("Reconstructed Hilltop shift failed its pinned SHA-256. No shift was installed.")
    return payload


def install_shift(work, prepare_data, order_snapshot, reports_path, verify_receipts=False):
    work.mkdir(exist_ok=True, parents=True)
    dest = work / "shift.json"
    if dest.is_file():
        if hashlib.sha256(dest.read_bytes()).hexdigest() != SHIFT_SHA256:
            raise ValueError("Cached Hilltop shift failed its pinned SHA-256. Reset this practice installation.")
        if verify_receipts:
            prepare_data(work)
        print("Reopened the verified Hilltop shift.", flush=True)
    else:
        data = prepare_data(work)
        reports = json.loads(reports_path.read_text(encoding="utf-8"))
        payload = shift_bytes(data, reports, order_snapshot)
        with NamedTemporaryFile(dir=work, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(payload)
            except BaseException:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
        print("Reconstructed Hilltop's 120 inventory lots and 200 orders from verified inputs.", flush=True)
    print("HILLTOP-DATA-READY|" + SHIFT_SHA256, flush=True)


if __name__ == "__main__":
    # IPM installs this script together with the pinned fetcher, lock and pure
    # projection helpers. It never needs a path or a Python package on the host.
    from contest_fixtures import prepare_contest_data
    from order_book import order_snapshot
    install_shift(HERE.parent / "local-data", prepare_contest_data, order_snapshot, HERE / "crew-reports.json",
                  verify_receipts="--verify-receipts" in sys.argv[1:])
