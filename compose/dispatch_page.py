"""Read-only dispatch record for a single pick ticket."""
from datetime import date
from html import escape


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f2e9;color:#1d3028;font:1rem/1.5 system-ui,sans-serif}
header{background:#193d31;color:#fffbed;border-bottom:3px solid #bf9c54;padding:15px 0;font:bold 1.2rem Georgia,serif}
header div,main{width:min(58rem,calc(100% - 2.2rem));margin:auto}
main{padding:2rem 0}h1,h2{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(2.1rem,6vw,3.75rem);margin:.4rem 0 1.2rem}
h2{font-size:1.5rem;margin:0 0 .65rem}.eyebrow,dt{font-size:.84rem;color:#47594e}.eyebrow{text-transform:uppercase;letter-spacing:.07em}
section{border:1px solid #bfc6b8;border-top:4px solid #375b49;padding:clamp(1rem,4vw,2rem);background:#fffdf5}
dl{display:flex;gap:1rem 3rem;flex-wrap:wrap;margin:0 0 1.6rem}dd{margin:0;font-weight:600}
p{margin:.5rem 0}a{display:inline-block;color:#20503b;padding:.7rem 0;text-underline-offset:.2em}
a:focus-visible{outline:3px solid #846826;outline-offset:3px}code{font-size:.9em;overflow-wrap:anywhere}
ul{margin:0;padding:0;list-style:none}li{border-top:1px solid #ccd2c6;padding:.75rem 0}li p{margin:.25rem 0}
section+section{margin-top:1rem}form{margin:1rem 0 1.5rem}.filters{display:flex;flex-wrap:wrap;align-items:end;gap:.8rem}
.filters label{display:grid;gap:.2rem;font-weight:650}.filters input,.filters button{font:inherit;border:1px solid #657668;border-radius:3px;min-height:44px;padding:.45rem .65rem;max-width:100%}
.filters button{background:#24533d;color:white;font-weight:650;cursor:pointer}.filters :focus-visible{outline:3px solid #846826;outline-offset:2px}
.ticket-result{display:block;text-decoration:none}.ticket-result strong{display:block;text-decoration:underline;text-underline-offset:.2em}
.ticket-result small{display:block;color:#47594e;margin-top:.2rem}
.ticket-result .pack-status,.ticket-result .missing-pack{display:block;color:#1d3028}
.ticket-result .pack-status{font-weight:650;margin-top:.3rem}.ticket-result .missing-pack{color:#71351d}
.order-identity{background:transparent;border:0;padding:0;margin-bottom:1.1rem}
.order-identity h2{font:600 .9rem/1.4 system-ui,sans-serif;color:#47594e;margin:0}
.order-identity li{border:0;padding:.12rem 0;font-size:1.2rem;font-weight:650;overflow-wrap:anywhere}
.order-identity dl{margin:.7rem 0 0;gap:.4rem 2rem}
.order-identity summary{width:fit-content;color:#20503b;cursor:pointer;padding:.65rem 0;min-height:44px}
.order-identity summary:focus-visible{outline:3px solid #846826;outline-offset:2px}
.evidence-links{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1.5rem;margin:1rem 0}
.evidence-links a:first-child{font-weight:650}.gauge-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(15rem,100%),1fr));gap:1rem}
.gauge-grid section{margin:0;padding:1.1rem}.gauge-grid meter{display:block;width:100%;height:1rem;accent-color:#345d49}
.gauge-reading{font:650 2.2rem/1.3 system-ui,sans-serif;font-variant-numeric:tabular-nums}
.gauge-grid h2{font-size:1.3rem}.gauge-grid a{font-weight:650}
.inspection-id summary{width:fit-content;color:#20503b;cursor:pointer;padding:.5rem 0}
.inspection-id summary:focus-visible{outline:3px solid #846826;outline-offset:2px}
"""


def document(title, body, *, extra_style=""):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)} · CrunchCo</title><style>{STYLE}{extra_style}</style></head>'
            f'<body><header><div>CrunchCo Distribution</div></header><main>{body}</main></body></html>').encode("utf-8")


def ship_day(iso):
    day = date.fromisoformat(iso)
    return f"{day:%B} {day.day}, {day.year}"


def basket_label(line):
    return f'{escape(str(line["qty"]))} × {escape(line["name"])}'


def order_identity(ticket):
    day = ticket["shipDate"]
    order_id = ticket["orderId"]
    lines = "".join(f'<li>{basket_label(line)}</li>' for line in ticket["lines"])
    return (f'<section class="order-identity" aria-labelledby="order-lines"><h2 id="order-lines">Order lines</h2>'
            f'<ul>{lines}</ul><dl><div><dt>Scheduled ship date</dt><dd>'
            f'<time datetime="{escape(day, quote=True)}">{ship_day(day)}</time></dd></div>'
            f'<div><dt>Order ending</dt><dd>{escape(order_id[-4:])}</dd></div></dl>'
            f'<details><summary>Full order ID</summary><code>{escape(order_id)}</code></details></section>')


def back_link(order_id, primary, from_lookup=False):
    if from_lookup:
        return f'<a href="/store-tickets/{escape(order_id, quote=True)}">Back to dated store ticket</a>'
    fragment = "dated-ticket" if primary else "order-" + order_id
    return f'<a href="/#{escape(fragment, quote=True)}">Back to dated pick ticket</a>'


def unavailable(order_id, primary, from_lookup=False):
    return document("Dispatch record unavailable",
                    '<h1>Dispatch record unavailable</h1><p>IRIS could not check this order. '
                    'Reload this page to try again.</p>' + back_link(order_id, primary, from_lookup))


def dispatch_page(ticket, record, primary, from_lookup=False):
    customer = escape(ticket["customer"])
    order_id = record["orderId"]
    body = f'<p class="eyebrow">Dispatch record</p><h1>{customer}</h1>{order_identity(ticket)}<section>'
    if record["departures"]:
        lines = []
        for line in record["departures"]:
            shipment = escape(line["shipmentId"])
            when = escape(line["departedAt"])
            product = escape(line.get("productName") or line["product"])
            quantity = escape(str(line["quantity"]))
            unit = escape(line["unit"])
            lines.append(f'<li><strong>{product}</strong><p>Quantity shipped · {quantity} {unit}</p>'
                         f'<p>Recorded departure · {when}</p><p>Shipment ID · <code>{shipment}</code></p></li>')
        body += '<h2>Recorded departure lines</h2><ul>' + "".join(lines) + '</ul>'
    else:
        body += ('<h2>No departure recorded for this order.</h2>'
                 '<p>Shipment is unconfirmed. This lookup checks outbound shipment lines '
                 'from CrunchCo Distribution Center in this warehouse’s IRIS database.</p>')
    context = "?from=lookup" if from_lookup else "?from=hilltop" if primary else ""
    body += (f'</section><nav class="evidence-links" aria-label="Warehouse records">'
             f'<a href="/dispatch/{escape(order_id, quote=True)}/dashboard{context}">Open warehouse dashboard</a>'
             + back_link(order_id, primary, from_lookup) + '</nav>')
    return document(f'Dispatch record · {ticket["customer"]} · {order_id[-4:]}', body)
