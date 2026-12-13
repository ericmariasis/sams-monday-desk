"""Assemble the live shipping board and the self-contained, offline warehouse walkthrough."""

import argparse
import json
from itertools import combinations
from pathlib import Path

from basket_capacity import snapshot
from inspection_impact import build_impact
from main_street_challenge import build_main_street_case
from recovery_data import inbound_shipments, source as recovery_source
from supplier_fixtures import incoming_snapshot


ROOT = Path(__file__).resolve().parent
LIVE = ROOT / "warehouse.html"
WALKTHROUGH = ROOT / "demo" / "Corner-Pantry-walkthrough.html"
CHALLENGE = ROOT / "demo" / "Save-Main-Street.html"
ENGINES = ("recovery_offline.js", "receiving_offline.js", "promises_offline.js", "agreement_offline.js")
BLOCKS = (
    ("/* Basket planner styles */", "/* End basket planner styles */"),
    ("<!-- Basket planner -->", "<!-- End basket planner -->"),
    ("<!-- Basket planner script -->", "<!-- End basket planner script -->"),
)
BOARD_START = "<!-- Order recovery board -->"
BOARD_END = "<!-- End order recovery board -->"


def bounds(page, start, end):
    if page.count(start) != 1:
        raise ValueError(f"Expected one {start} marker")
    left = page.index(start) + len(start)
    return left, page.index(end, left)


def json_for_script(data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")


def embed_script(filename):
    script = (ROOT / filename).read_text(encoding="utf-8").rstrip()
    return f"<script>\n{script}\n</script>"


def challenge_page(offline=False):
    template = (ROOT / "main_street_challenge.html").read_text(encoding="utf-8")
    scripts = []
    if offline:
        stock, inbound = recovery_source(), inbound_shipments()
        case = build_main_street_case(stock, inbound)
        fixture = json_for_script({"source": stock, "shipments": inbound, **case})
        scripts.append(f'<script id="main-street-case" type="application/json">{fixture}</script>')
        scripts.extend(embed_script(filename) for filename in ENGINES)
    else:
        template = template.replace('href="Corner-Pantry-walkthrough.html"', 'href="/warehouse"')
    scripts.append(embed_script("main_street_runtime.js"))
    marker = "<!-- Challenge runtime -->"
    if template.count(marker) != 1:
        raise ValueError("Expected one challenge runtime marker")
    return template.replace(marker, "\n".join(scripts))


def embed_board(page, board):
    left, right = bounds(page, BOARD_START, BOARD_END)
    return page[:left] + "\n" + board.strip() + "\n    " + page[right:]


def embed_desk(page, desk, *, offline=False):
    left, right = bounds(page, "<!-- Monday desk -->", "<!-- End Monday desk -->")
    if not offline:
        grid = '  <div class="md-grid">'
        if desk.count(grid) != 1:
            raise ValueError("Expected one warehouse decision grid")
        panels = ("monday_recheck.html", "ticket_finder.html")
        desk = desk.replace(grid, "".join((ROOT / name).read_text(encoding="utf-8") + "\n" for name in panels) + grid)
        desk += "\n" + (ROOT / "supplier_call.html").read_text(encoding="utf-8")
    if offline:
        locations = json.loads((ROOT / "data/inspection/lots.json").read_text(encoding="utf-8"))
        # This two-bin rehearsal has four possible hold combinations. Use the live planning
        # function for each, preserving the full before/after tickets without a network call.
        ids = sorted(row["lotId"] for row in locations)
        stock = recovery_source()
        quantities = {lot["id"]: lot["qty"] for lot in stock["lots"]}
        locations = [{**row, "physicalUnits": quantities[row["lotId"]]} for row in locations]
        reports = {json_for_script(held): build_impact(stock, [], [], set(held), set())
                   for n in range(len(ids) + 1) for held in combinations(ids, n)}
        crew = json.loads((ROOT / "data/inspection/crew-reports.json").read_text(encoding="utf-8"))
        counted = next(r for r in crew if r["reportId"] == "counted")
        lot = counted["lotId"]
        counted_states = {
            json_for_script(sorted([lot, *others])): build_impact(
                stock, [], [], {lot: counted["heldUnits"], **{other: None for other in others}}, {})
            for n in range(len(ids)) for others in combinations([i for i in ids if i != lot], n)
        }
        desk = (f'<script type="application/json" id="inspection-locations">{json_for_script(locations)}</script>\n'
                f'<script type="application/json" id="inspection-impact-replay">{json_for_script(reports)}</script>\n'
                f'<script type="application/json" id="crew-report-replay">{json_for_script({"reports": crew, "countedStates": counted_states})}</script>\n'
                + desk)
    return page[:left] + "\n" + desk.strip() + "\n    " + page[right:]


def render(live, walkthrough, board):
    for start, end in BLOCKS:
        first, last = bounds(live, start, end)
        left, right = bounds(walkthrough, start, end)
        walkthrough = walkthrough[:left] + live[first:last] + walkthrough[right:]
    basket = snapshot()
    # Generate the bark response from the same verified inputs and dated query as the live desk.
    left, right = bounds(walkthrough, "const recordedResponses = ", ";")
    recorded = json.loads(walkthrough[left:right])
    bark_route = "/csp/holiday/items/PART002/incoming-stock?warehouse=" + basket["warehouse"]
    recorded[bark_route] = {"status": 200, "body": incoming_snapshot("PART002", basket["warehouse"], basket["asOf"])}
    walkthrough = walkthrough[:left] + json_for_script(recorded) + walkthrough[right:]
    incoming = incoming_snapshot("PART001", basket["warehouse"], basket["asOf"])
    for script_id, data in (("basket-snapshot", basket), ("basket-incoming-snapshot", incoming)):
        start = f'<script type="application/json" id="{script_id}">'
        left, right = bounds(walkthrough, start, "</script>")
        payload = json_for_script(data)
        walkthrough = walkthrough[:left] + payload + walkthrough[right:]
    sources = (("recovery-source", recovery_source()), ("receiving-source", inbound_shipments()))
    scripts = [f'<script type="application/json" id="{name}">{json_for_script(data)}</script>'
               for name, data in sources]
    scripts.extend(embed_script(filename) for filename in ENGINES)
    offline = "\n".join([*scripts, board])
    return embed_board(walkthrough, offline)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the embedded panel and data without editing.")
    args = parser.parse_args()
    if (ROOT / "demo/desk-template.html.in").is_file():
        from contest_fixtures import prepare_contest_data
        from prepare_replay import build_verified_pages
        prepare_contest_data()
        build_verified_pages(check=args.check)
        return
    board = "\n".join((ROOT / name).read_text(encoding="utf-8").strip()
                      for name in ("order_board.html", "promises.html", "receiving_queue.html"))
    desk = (ROOT / "monday_desk.html").read_text(encoding="utf-8")
    live = embed_desk(embed_board(LIVE.read_text(encoding="utf-8"), board), desk)
    offline = embed_desk(render(live, WALKTHROUGH.read_text(encoding="utf-8"), board), desk, offline=True)
    for path, output in ((LIVE, live), (WALKTHROUGH, offline), (CHALLENGE, challenge_page(offline=True))):
        if path.is_file() and path.read_text(encoding="utf-8") == output:
            continue
        if args.check:
            raise SystemExit(f"{path.name} is stale. Run python -B sync_basket_demo.py.")
        path.write_text(output, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
