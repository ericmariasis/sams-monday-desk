"""Render the current store ticket and its read-only order search."""
from collections import Counter
from datetime import date, datetime
from html import escape
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

if __package__:
    from .dispatch_page import basket_label, document, ship_day
else:
    from dispatch_page import basket_label, document, ship_day


def finder_page(tickets, store, ship_date):
    stores = sorted({t["customer"] for t in tickets})
    options = "".join(f'<option value="{escape(name, quote=True)}"></option>' for name in stores)
    body = (f'<a href="/">Back to Hilltop’s shift</a><h1>Find a store ticket</h1>'
            '<p>Search by store, scheduled ship date, or both.</p>'
            '<form method="get" action="/store-tickets"><div class="filters">'
            f'<label>Store<input type="search" name="store" list="stores" maxlength="100" '
            f'value="{escape(store, quote=True)}"></label><datalist id="stores">{options}</datalist>'
            f'<label>Ship date<input type="date" name="date" value="{escape(ship_date, quote=True)}"></label>'
            '<button type="submit">Find tickets</button></div></form>')
    if store or ship_date:
        matches = [t for t in tickets if store.casefold() in t["customer"].casefold()
                   and (not ship_date or t["shipDate"] == ship_date)]
        matches.sort(key=lambda t: (t["shipDate"], t["customer"], t["orderId"]))
        if matches:
            results = []
            for ticket in matches:
                baskets = ", ".join(basket_label(line) for line in ticket["lines"])
                order_id = ticket["orderId"]
                status = "Ready to ship" if ticket["ready"] else "Cannot pack yet"
                shortages = "".join(f'<span class="missing-pack">Short {basket_label(line)}</span> '
                                    for line in ticket["shortages"])
                results.append(
                    f'<li><a class="ticket-result" href="/store-tickets/{escape(order_id, quote=True)}">'
                    f'<strong>{baskets}</strong> '
                    f'<span class="pack-status">{status}</span> {shortages}'
                    f'<small>{escape(ticket["customer"])} · {ship_day(ticket["shipDate"])} · '
                    f'Order ending <code>{escape(order_id[-4:])}</code></small></a></li>')
            count = f'{len(matches)} matching ticket' + ('s' if len(matches) != 1 else '')
            body += f'<section><h2>{count}</h2><ul>{"".join(results)}</ul></section>'
        else:
            body += ('<section><h2>No matching tickets</h2>'
                     '<p>Try part of the store name or clear the ship date.</p></section>')
    return document("Find a store ticket", body)


TICKET_STYLE = """
main{padding:.65rem 0 2.5rem}
nav,.identity{display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;gap:.2rem 1.3rem}
nav{border-bottom:1px solid #bfc6b8;padding-bottom:.4rem;font-size:.94rem}
nav span,.label,small{color:#44594d}
.identity{padding:1.45rem 0;align-items:center;row-gap:1rem}
.identity li,details li{padding:0;border:none}
.identity li{font-weight:650;font-size:1.15rem}
h1{font-size:clamp(2rem,5.3vw,3rem);margin:.15rem 0 .4rem;letter-spacing:-.024em}
.label{font-size:.79rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;margin:0}
.label b{font-size:.95rem;letter-spacing:.02em;text-transform:none}
.ship{border-left:2px solid #b9aa83;padding-left:1.4rem}
.ship time{font:700 1.4rem/1.45 Georgia,serif}
small{display:block;font-size:.9rem;line-height:1.45}
.source{display:flex;flex-wrap:wrap;align-items:baseline;gap:.15rem .75rem;margin:0 0 .65rem;border-top:1px solid #bfc6b8;padding-top:.6rem;color:#314d40;font-size:.94rem}
.source strong{font-size:.8rem;text-transform:uppercase;letter-spacing:.07em;color:#16492f}
.reply{margin:0 0 1rem;padding:.35rem 1rem .45rem;border-left:4px solid #a07126;color:#193d31}
.reply h2{font:700 .82rem/1.4 system-ui,sans-serif;letter-spacing:.055em;text-transform:uppercase;margin:0 0 .25rem}
.reply p{margin:0;font:1.25rem/1.42 Georgia,serif;max-width:68ch}
section{padding:1.1rem 1.35rem}
.decision{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
.decision section{display:flex;flex-direction:column;align-items:flex-start;margin:0;min-width:0;padding-bottom:.45rem}
.decision h2{margin:.25rem 0 .5rem;font-size:clamp(1.48rem,4vw,1.82rem)}
.decision p{margin:0}
.decision a{margin-top:auto}
.green{background:#e7f0e5;border-top-color:#244d3b}
.rust{background:#fbefe3;border-top-color:#934017}
.rust h2,.unavailable h2{color:#823411}
.dispatch{border-top-color:#a07126}
.dispatch.full{border-top-color:#244d3b}
a,summary{font-weight:650;min-height:44px}
.change{margin-top:1rem;padding-bottom:.45rem;border-top:1px solid #bfc6b8;border-left:4px solid #375b49}
.change p{max-width:76ch;margin:.24rem 0}
.picks,.change{margin-top:1rem}
.picks li{display:grid;grid-template-columns:1.25fr 1fr;gap:.35rem 1.4rem}
.picks span{font-weight:600}
.picks b{color:#193d31}
.picks code{overflow-wrap:anywhere}
.picks li:last-child{padding-bottom:0}
details{border-bottom:1px solid #bfc6b8;padding:.5rem 0 .7rem}
summary{padding:.7rem 0;cursor:pointer;color:#20503b;width:fit-content}
summary:focus-visible,#picks:focus{outline:3px solid #846826;outline-offset:3px}
@media(max-width:44rem){
 main{padding-top:0}
 nav{padding-bottom:.7rem;gap:0}
 nav span{width:100%;font-size:.86rem}
 .identity{padding:1rem 0;row-gap:.6rem}
 .identity li{font-size:1rem}
 .ship{border:0;padding:0;display:flex;align-items:baseline;flex-wrap:wrap;gap:.1rem .5rem}
 .ship time{font:650 1rem/1.3 system-ui,sans-serif}
 .ship small{width:100%}
 .source{font-size:.895rem;line-height:1.36}
 .reply{padding:.1rem 0 .15rem .8rem;margin-bottom:.8rem}
 .reply p{font-size:1.12rem;line-height:1.35}
 .decision,.picks li{grid-template-columns:minmax(0,1fr)}
 .decision{gap:.65rem}
 section{padding:.85rem 1rem}
 .decision a,.change a{line-height:1.38}
}
@media print{nav a,main>a,section a{display:none}section,li{break-inside:avoid}body{background:white}header div{color:#193d31}}

.ticket-end{display:inline-flex;gap:.28rem;margin:0;align-items:baseline}
.ticket-end dt{font-size:inherit;font-weight:700;color:inherit}.ticket-end dd{font-size:.95rem;text-transform:none;letter-spacing:.02em}
.identity .label{display:flex;align-items:baseline;gap:.4rem;flex-wrap:wrap}
.changes li{padding:.3rem 0}
"""


def departure_state(ticket, record):
    """The pinned basket order and shipment lines use Each. Never guess a unit conversion."""
    if (not isinstance(record, dict) or record.get("orderId") != ticket["orderId"]
            or record.get("customer") != ticket["customer"]
            or not isinstance(record.get("departures"), list) or "error" in record):
        return "unavailable"
    if not record["departures"]:
        return "empty"
    ordered, sent = Counter(), Counter()
    for line in ticket["lines"]:
        ordered[line["product"]] += line["qty"]
    for line in record["departures"]:
        if (not isinstance(line, dict) or not isinstance(line.get("shipmentId"), str)
                or not line["shipmentId"].strip() or not isinstance(line.get("departedAt"), str)
                or not isinstance(line.get("product"), str) or line["product"] not in ordered):
            return "unavailable"
        try:
            datetime.fromisoformat(line["departedAt"].replace("Z", "+00:00"))
        except ValueError:
            return "unavailable"
        qty = line.get("quantity")
        if (not isinstance(line.get("unit"), str) or line["unit"].strip().casefold() != "each"
                or type(qty) not in (int, float) or not 0 < qty <= ordered[line["product"]] or int(qty) != qty):
            return "unreconciled"
        sent[line["product"]] += qty
    if any(sent[k] > n for k, n in ordered.items()):
        return "unreconciled"
    return "full" if ordered == sent else "partial"


DISPATCH = {
    "empty": ("Shipment unconfirmed", "No departure recorded for this order. Check with dispatch before saying it has left."),
    "unavailable": ("Dispatch check unavailable", "IRIS could not verify the shipment. Try the dispatch record again."),
    "partial": ("Partially shipped", "Departure lines cover only part of this order. Check the remaining quantities before packing."),
    "full": ("Shipped", "This warehouse recorded a departure for every basket on the order."),
    "unreconciled": ("Check shipment quantities", "IRIS recorded a departure. Match the units and quantities before promising the full order."),
}


def customer_reply(ticket, status):
    """Give only the assurances supported by this order's allocation and dispatch lines."""
    if status == "full":
        return "Our warehouse recorded a shipment for every basket in your order."
    if status == "partial":
        return "Part of your order has shipped. I’ll check with dispatch about the rest."
    if status == "unreconciled":
        return "Our warehouse recorded a departure. I need to check which quantities shipped."

    one = sum(line["qty"] for line in ticket["lines"]) == 1
    item = "basket" if one else "order"
    if ticket["ready"]:
        packing = f"We can pack your {item} now."
    else:
        shortages = ticket["shortages"]
        if (len(shortages) == 1 and shortages[0]["qty"] == 1
                and shortages[0]["name"] == "Peppermint Bark (8 oz)"):
            packing = f"We’re short one 8 oz pack of peppermint bark, so we can’t pack your {item} yet."
        else:
            packing = f"We’re missing some items, so we can’t pack your {item} yet."
    if status == "empty":
        return packing + " I can’t confirm shipment because our warehouse has no departure on file."
    return packing + " I can’t confirm shipment right now. I’ll check with dispatch."


def callout(ticket, status):
    return ('<aside class="reply" aria-labelledby="reply-title"><h2 id="reply-title">What to tell the store</h2>'
            f'<p>“{escape(customer_reply(ticket, status))}”</p></aside>')


def heading(ticket, practice):
    query = urlencode({"store": ticket["customer"], "date": ticket["shipDate"]})
    ship = date.fromisoformat(ticket["shipDate"])
    days = (ship - practice).days
    difference = ("Practice day" if not days else
                  f'{abs(days)} day{"s" if abs(days) != 1 else ""} {"after" if days > 0 else "before"} the practice shift')
    lines = "".join(f"<li>{basket_label(line)}</li>" for line in ticket["lines"])
    return (f'<nav><a href="/store-tickets?{escape(query)}">Back to store tickets</a>'
            f'<span>Practice shift · <time datetime="{practice}">{practice:%A}, {ship_day(practice.isoformat())}</time></span></nav>'
            f'<div class="identity"><div><div class="label">Dated pick ticket · <dl class="ticket-end"><dt>Order ending</dt><dd>{escape(ticket["orderId"][-4:])}</dd></dl></div>'
            f'<h1>{escape(ticket["customer"])}</h1><ul aria-label="Order lines">{lines}</ul></div>'
            f'<div class="ship"><p class="label">Scheduled ship date</p>'
            f'<time datetime="{ship}">{ship_day(ship.isoformat())}</time><small>{difference}</small></div></div>')


def decision(ticket, state, status):
    title, note = DISPATCH[status]
    ready = ticket["ready"]
    order = escape(ticket["orderId"])
    customer = escape(ticket["customer"])
    dispatch = f'/dispatch/{order}?from=lookup'
    heading = "Ready to ship" if ready else "Cannot pack yet"
    tone = "green" if ready else "rust"
    if status in ("partial", "full", "unreconciled"):
        tone = "green" if status == "full" else "rust"
        heading = "Packing complete" if status == "full" else "Check before packing"
        details = ("All ordered baskets have a recorded departure." if status == "full"
                   else "Match the departure lines to the order to avoid packing a basket twice.")
    elif ready:
        details = "IRIS assigned every pack this order needs."
        bark = next((p for p in ticket["picks"] if p.get("bin") == "B02" and p.get("expiry")), None)
        if bark:
            details = f'<strong>Bin B02</strong> · {escape(bark["name"])}<br>Expires {ship_day(bark["expiry"])}'
    else:
        details = "<br>".join("Short " + basket_label(short) for short in ticket["shortages"])
        details += "<br>Missing packs have no assigned lot."
    action = ""
    if ticket["picks"] and status in ("empty","unavailable"):
        action = '<a href="#picks">See assigned picks</a>'
    if (status in ("empty", "unavailable") and state["activeReport"] != "counted"
            and any(s.get("part") == "PART002" for s in ticket["shortages"])):
        action = '<a href="/">Review the wet carton in B02</a>'
    return ('<div role="group" aria-label="Packing and dispatch">'
            '<p class="source"><strong>Live IRIS</strong> <span>Both checks use this order in your IRIS practice warehouse.</span></p>'
            f'<div class="decision"><section class="{tone}" aria-labelledby="pack"><p class="label">Packing</p>'
            f'<h2 id="pack">{heading}</h2><p>{details}</p>{action}</section>'
            f'<section class="dispatch {status}" aria-labelledby="depart"><p class="label">Dispatch</p>'
            f'<h2 id="depart">{title}</h2><p>{note}</p>'
            f'<a href="{dispatch}">Check the dispatch record for {customer} · {ship_day(ticket["shipDate"])}</a></section></div></div>')


def count_result(ticket, state):
    before = ticket.get("beforeCount")
    if before is None or state["activeReport"] != "counted":
        return ""
    old = {r["part"]: r["qty"] for r in before["shortages"]}
    now = {r["part"]: r["qty"] for r in ticket["shortages"]}
    cleared = old.get("PART002", 0) - now.get("PART002", 0)
    if cleared > 0 and any(p.get("bin") == "B02" and p["part"] == "PART002" for p in ticket["picks"]):
        effect = (f'IRIS filled the shortage of {cleared:,} peppermint bark pack{"s" if cleared != 1 else ""} '
                  'from B02 after the crew cleared the dry packs.')
    elif old == now:
        effect = "This order’s packing status and shortages stayed the same."
    else:
        effect = "This order became ready." if ticket["ready"] else "The allocation changed. Check the remaining shortage above."
    count = (f'{state["availableUnits"]:,} packs cleared for picking · {state["heldUnits"]:,} still on hold')
    # Preserve the per-item comparison for orders with multiple shortages.
    changes = []
    names = {row["part"]: row["name"] for row in before["shortages"] + ticket["shortages"]}
    for part, name in sorted(names.items(), key=lambda kv: kv[1]):
        was, left = old.get(part, 0), now.get(part, 0)
        if was == left:
            result = f"Still short {left:,}."
        elif not left:
            result = f"Shortage cleared. Before the count, {was:,} missing."
        else:
            result = f"Now short {left:,}. Before the count, {was:,} missing."
        changes.append(f"<li><strong>{escape(name)}</strong> · {result}</li>")
    items = ('<ul class="changes">' + ''.join(changes) + '</ul>') if changes else ""
    destination = f'/dispatch/{escape(ticket["orderId"])}/dashboard/a3?from=lookup'
    return ('<section class="change" aria-labelledby="change"><h2 id="change">What changed after the B02 count?</h2>'
            f'<p><strong>{count}</strong></p><p>{effect}</p>{items}<a href="{destination}">View saved B02 decision</a></section>')


def assigned(ticket, minimum):
    if not ticket["picks"]:
        return ""
    result = []
    ship = date.fromisoformat(ticket["shipDate"])
    for item in sorted(ticket["picks"], key=lambda p: p.get("bin") != "B02"):
        bin_id = f' · Bin {escape(item["bin"])}' if item.get("bin") else ""
        life = ""
        if item.get("expiry"):
            days = (date.fromisoformat(item["expiry"]) - ship).days
            if days == minimum:
                label = "Meets the minimum exactly"
            elif days > minimum:
                label = f'{days - minimum} day{"s" if days - minimum != 1 else ""} above minimum'
            else:
                label = "Below minimum · Recheck this pick"
            life = (f'<div><span>Expires {ship_day(item["expiry"])}</span>'
                    f'<small><b>{days} days left</b> · {label}</small></div>')
        result.append(f'<li><div><strong>{basket_label(item)}{bin_id}</strong>'
                      f'<small>Lot <code>{escape(item["lotId"])}</code></small></div>{life}</li>')
    return (f'<section class="picks" aria-labelledby="picks"><h2 id="picks" tabindex="-1">Assigned picks</h2>'
            f'<p>Each pack needs at least {minimum} days of shelf life on {ship_day(ticket["shipDate"])}, the scheduled ship date.</p>'
            f'<ul>{"".join(result)}</ul></section>')


def audit(ticket, state):
    times = []
    for row in state["history"]:
        stamp = datetime.fromisoformat(row["recordedAt"].replace("Z", "+00:00"))
        name = {"precaution": "Precautionary hold", "counted": "Counted hold"}[row["reportId"]]
        if not stamp.tzinfo:
            times.append(f'<li>{name} · Save time unavailable</li>')
            continue
        stamp = stamp.astimezone(ZoneInfo("America/New_York"))
        times.append(f'<li>{name} · <time datetime="{stamp.isoformat()}">{stamp:%b} {stamp.day}, '
                     f'{stamp.year}, {stamp.hour % 12 or 12}:{stamp:%M %p} Eastern</time></li>')
    saved = ('<p>These are actual IRIS save times. The practice shift follows its own calendar.</p>'
             f'<ul>{"".join(times)}</ul>') if times else ""
    return ('<details><summary>Full order ID</summary>'
            f'<code>{escape(ticket["orderId"])}</code></details><details><summary>IRIS save times</summary>{saved or "<p>No crew reports saved yet.</p>"}</details>')


def dated_ticket_page(ticket, state, record):
    """Render a single read of a dated allocation and its independently checked outbound record."""
    report = next(r for r in state["reports"] if r["reportId"] == "precaution")
    practice = datetime.fromisoformat(report["inspectedAt"]).date()
    status = departure_state(ticket, record)
    body = (heading(ticket, practice) + callout(ticket, status) + decision(ticket, state, status)
            + count_result(ticket, state) + assigned(ticket, state["minimumShelfDays"]) + audit(ticket, state)
            + ('<a href="/">Return to Hilltop’s shift</a>' if ticket["orderId"] == state.get("orderId")
               else '<a href="/">Return to the B02 inspection shift</a>'))
    title = f'Pick ticket · {ticket["customer"]} · {ship_day(ticket["shipDate"])} · {ticket["orderId"][-4:]}'
    return document(title, body, extra_style=TICKET_STYLE)
