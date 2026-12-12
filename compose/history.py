"""Read-only shift history on the practice inspection. All rows refer to the saved event."""
from html import escape
from uuid import UUID

STYLES = """
.timeline summary {cursor:pointer; padding:.8rem .1rem; color:#194732; font-weight:650}
.timeline summary:focus-visible{outline:3px solid #835816; outline-offset:3px}
.timeline details{border-top:1px solid #bdc7b9}
.timeline summary small{display:block;margin-left:1.25rem;font-weight:400;color:#405446}
.timeline .change{border-left:3px solid #b18943;padding:.5rem 1rem;margin:0 0 1rem;background:#f4f4e8}
.timeline .change strong{display:block;font:600 1.3rem Georgia,serif}
.timeline a{font-weight:600;overflow-wrap:anywhere}
.timeline .tickets li{padding:.15rem 0}
.timeline .tickets a{display:flex;justify-content:space-between;gap:.25rem .75rem;flex-wrap:wrap}
.timeline .muted{color:#495e53;font-size:.94rem;margin-bottom:1rem}
@media print{.timeline .change,.timeline li{break-inside:avoid}}
"""
FIELDS = {"heldUnits": "Packs held", "availableUnits": "Packs available", "activeReport": "Report applied"}
REPORTS = {None: "No report", "precaution": "Wet carton", "counted": "Crew count"}


def ready_orders(impact, date_label):
    orders = impact["orders"]
    if not orders:
        return ""
    before, after, total = (impact[k] for k in ("beforeReady", "afterReady", "total"))
    rows = []
    for row in orders:
        order = str(UUID(row["orderId"]))
        rows.append(f'<li><a href="/store-tickets/{order}"><span>{escape(row["customer"])} · {order[-4:]}</span>'
                    f'<span>{date_label(row["shipDate"])}</span></a></li>')
    return (f'<details id="changed-orders"><summary>Which {len(rows)} orders became ready?'
            f'<small>{before} → {after} of {total} ready at the count</small></summary>'
            '<p>These orders gained coverage when the crew cleared the dry packs. '
            'Open a current ticket to check its picks and dispatch record. An assigned pick does not confirm departure.</p>'
            '<ul class="tickets">' + "".join(rows) + '</ul></details>')


def history_panel(lot, time_label, date_label):
    edits = lot.get("edits", [])
    if not edits:
        return ""
    parts = ['<section class="timeline"><p class="eyebrow">B02 · Shift handoff</p>',
             '<h2>Who changed the hold?</h2>',
             '<p class="muted">Choose a field to see its saved changes. Desk IDs identify practice browsers. '
             'They do not identify individual employees. Times below are actual saves in IRIS.</p>']
    missing = [e for e in edits if not e["actor"]]
    for e in missing:
        parts.append(f'<p>{REPORTS[e["reportId"]]} · {time_label(e["recordedAt"])}. '
                     'Earlier report. The operator and previous values were not recorded.</p>')
    for name, label in FIELDS.items():
        rows = []
        for event in reversed(edits):
            if name not in event["changes"]:
                continue
            pair = event["changes"][name]
            old, new = [REPORTS[v] if name == "activeReport" else f"{v:,}" for v in pair]
            rows.append(f'<div class="change"><strong>{old} → {new}</strong>'
                        f'<p>{escape(event["actor"])} · {time_label(event["recordedAt"], show_seconds=True)}</p>'
                        f'<p>{escape(event["finding"])}</p></div>')
        if rows:
            parts.append(f'<details data-field="{name}"><summary>{label}'
                         f'<small>{len(rows)} saved change{"s" if len(rows) != 1 else ""}</small></summary>'
                         + "".join(rows) + '</details>')
    if lot["activeReport"] == "counted" and edits[-1]["reportId"] == "counted" and edits[-1].get("impact"):
        parts.append(ready_orders(edits[-1]["impact"], date_label))
    parts.append("</section>")
    return "".join(parts)

