"""Prepare Sam's two offline browser exercises from the verified contest snapshot."""
import csv
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from sync_basket_demo import (ROOT, BOARD_START, BOARD_END, bounds, challenge_page,
                              embed_board, embed_desk, json_for_script, render)


def replace_block(page, start, end, replacement):
    left, right = bounds(page, start, end)
    return page[:left] + replacement + page[right:]


def desk_template(page):
    """Keep the presentation, omitting every generated board, report and inventory payload."""
    for start, end in ((BOARD_START, BOARD_END), ("<!-- Monday desk -->", "<!-- End Monday desk -->")):
        page = replace_block(page, start, end, "\n")
    for name in ("expiry-inventory", "basket-snapshot", "basket-incoming-snapshot"):
        page = replace_block(page, f'<script type="application/json" id="{name}">', "</script>", "{}")
    return page


def write_local(path, text):
    with NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(text)
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def build_verified_pages(*, check=False):
    """Caller has verified this installation's input files."""
    demo = ROOT / "demo"
    template = demo / "desk-template.html.in"
    text = (template.read_text(encoding="utf-8") if template.exists()
            else desk_template((demo / "Corner-Pantry-walkthrough.html").read_text(encoding="utf-8")))
    def rows(name):
        with (ROOT / "data" / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    expiry = {"asOf":"2026-12-11","through":"2027-01-01",
              "names":{r["uid"]:r["name"] for r in rows("incoming/Product.csv")},
              "lots":[{"productId":r["ProductId"],"id":r["id"],"expiresOn":r["ExpirationDate"][:10],
                       "quantity":float(r["Quantity"])} for r in rows("productInventory.csv")
                      if r["LocationId"]=="LOC-WARE-001" and float(r["Quantity"])>0]}
    text = replace_block(text, '<script type="application/json" id="expiry-inventory">', "</script>", json_for_script(expiry))
    board = "\n".join((ROOT / f).read_text(encoding="utf-8").strip() for f in ("order_board.html","promises.html","receiving_queue.html"))
    desk = (ROOT / "monday_desk.html").read_text(encoding="utf-8")
    live = embed_desk(embed_board((ROOT / "warehouse.html").read_text(encoding="utf-8"),board),desk)
    # Set readiness only after both exercise pages are complete.
    for filename, body in (("Corner-Pantry-walkthrough.local.html",embed_desk(render(live,text,board),desk,offline=True)),
                           ("Save-Main-Street.local.html",challenge_page(offline=True)),
                           ("replay-ready.local.js","window.openPreparedReplay();\n")):
        path = demo / filename
        if path.is_file() and path.read_text(encoding="utf-8")==body:
            continue
        if check:
            raise SystemExit(f"Run python -B prepare_replay.py to refresh {filename}.")
        write_local(path, body)
    print("Both local browser replays are ready in demo/.",flush=True)


if __name__=="__main__":
    from contest_fixtures import prepare_contest_data
    prepare_contest_data()
    build_verified_pages()
