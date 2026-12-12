"""Read-only warehouse gauges and the B02 decision for the current practice shift."""
from datetime import datetime
from html import escape

if __package__:
    from .score_view import scores
    from .history import history_panel, STYLES
    from .dispatch_page import document, ship_day
else:
    from score_view import scores
    from history import history_panel, STYLES
    from dispatch_page import document, ship_day


def time_label(value, *, show_seconds=False):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    offset = stamp.strftime("%z")
    zone = {"": "", "+0000": " UTC"}.get(offset, " UTC" + offset[:3] + ":" + offset[3:])
    clock = stamp.strftime("%H:%M:%S" if show_seconds else "%H:%M")
    return (f'<time datetime="{escape(value, quote=True)}">{stamp:%b} {stamp.day}, '
            f'{stamp.year} at {clock}{zone}</time>')


def gauge(key, title, value, detail):
    if value is None:
        reading = '<p>Reading unavailable</p>'
    else:
        reading = (f'<p class="gauge-reading" aria-hidden="true">{value:g}%</p>'
                   f'<meter data-gauge="{key}" aria-labelledby="title-{key}" '
                   f'aria-valuetext="{value:g} percent" value="{value:g}" min="0" max="100">{value:g}%</meter>')
    return f'<section><h2 id="title-{key}">{title}</h2>{reading}{detail}</section>'


def dashboard_page(snapshot, dashboard_path, inspection=False):
    path, separator, query = dashboard_path.partition("?")
    context = separator + query
    dispatch_link = f'<a href="{escape(path.removesuffix("/dashboard") + context, quote=True)}">Back to dispatch record</a>'
    if inspection:
        back = f'<a href="{escape(dashboard_path, quote=True)}">Back to warehouse dashboard</a>'
        shift = '<a href="/">Return to Hilltop’s ticket</a>' if context == "?from=hilltop" else ""
        return document("A3 inspection", inspection_body(snapshot["inspection"]) +
                        f'<nav class="evidence-links" aria-label="Warehouse records">{shift}{back}{dispatch_link}</nav>', extra_style=STYLES)

    gauges = snapshot["gauges"]
    day = ship_day(snapshot["asOf"])
    expiry, supplier, humidity = (gauges[name] for name in ("expiry", "supplier", "humidity"))
    open_inspection = escape(path + "/a3" + context, quote=True)
    expiry_detail = (f'<p>On {day}, {expiry["numerator"]:,} of {expiry["denominator"]:,} '
                     'inventory units fell within the 21-day expiry window.</p>')
    supplier_detail = (f'<p>Through {day}, {supplier["numerator"]:,} of {supplier["denominator"]:,} '
                       'scored supplier receipts arrived on time.</p>')
    views = snapshot.get("supplierViews")
    if views and "unavailable" not in views:
        supplier_detail += '<a href="#delivery-score">Compare promises and estimates</a>'
    elif views:
        supplier_detail += '<p>Supplier comparison temporarily unavailable.</p>'
        views = None
    weather_detail = f'<p>Outdoor station {escape(humidity["stationId"])}'
    if humidity["observedAt"]:
        weather_detail += ' · ' + time_label(humidity["observedAt"])
    weather_detail += '</p>'
    if humidity["episodeStartedAt"] and humidity["episodeOpeningHumidityPct"] is not None and humidity["highThresholdPct"] is not None:
        weather_detail += (f'<p>The inspection opened at {humidity["episodeOpeningHumidityPct"]:g}% outdoors '
                           f'with a threshold of {humidity["highThresholdPct"]:g}%.</p>')
    counted = snapshot["inspection"].get("activeReport") == "counted"
    evidence = "B02 count and affected orders" if counted else "B02 crew reports"
    weather_detail += f'<a href="{open_inspection}">Open A3 inspection · {evidence}</a>'
    body = ('<p class="eyebrow">Your warehouse · Read only</p><h1>Warehouse dashboard</h1>'
            '<div class="gauge-grid">' +
            gauge("expiry", "Stock expiring within 21 days", expiry["value"], expiry_detail) +
            gauge("supplier", "Supplier on-time deliveries", supplier["value"], supplier_detail) +
            gauge("humidity", "Outdoor relative humidity", humidity["value"], weather_detail) +
            f'</div>{scores(views)}<nav class="evidence-links" aria-label="Warehouse records">{dispatch_link}</nav>')
    return document("Warehouse dashboard", body, extra_style=STYLES)


def packs(units):
    return f'{units:,} pack' + ('' if units == 1 else 's')


def saved_events(lot):
    """Crew reports Sam saved for this inspection's lot, latest last, keyed by report."""
    saved = {}
    for event in lot["history"]:
        if event.get("lotId", lot["lotId"]) == lot["lotId"]:
            saved[event["reportId"]] = event
    return saved


def inspection_body(lot):
    issue = escape(lot["issueUid"], quote=True)
    decision = {"hold":"Hold", "can_ship":"Can ship", "pending":"Awaiting decision"}[lot["decision"]]
    held, available = lot["heldUnits"], lot["availableUnits"]
    reports = {"precaution":"Wet-carton inspection", "counted":"Crew count"}
    # Reveal the count only after Sam saved it for this inspection. The decision label and
    # stock alone cannot show that, because a fresh warehouse already holds the whole lot.
    saved = saved_events(lot)
    stage = "counted" if "counted" in saved else "precaution" if "precaution" in saved else None
    if stage == "counted":
        saved_report = "Crew count"
        summary = f'{packs(held)} on hold · {available:,} available to pick.'
    elif stage == "precaution":
        saved_report = "Precautionary hold"
        summary = (f'Saved hold: {packs(saved["precaution"]["heldUnits"])}. '
                   'The crew count is pending.')
    else:
        saved_report = "No crew report saved yet"
        summary = 'Sam has yet to record a crew report.'
    body = (f'<p class="eyebrow">Your warehouse · Read-only handoff</p><h1>A3 inspection</h1>'
            f'<section id="saved-b02" data-issue-uid="{issue}" data-saved-report="{stage or ""}" '
            f'data-active-report="{escape(lot["activeReport"] or "")}" '
            f'data-held="{held:g}" data-available="{available:g}">'
            f'<h2>Saved decision for aisle {escape(lot["aisle"])}, bin {escape(lot["bin"])}</h2>'
            f'<p>Peppermint Bark (8 oz) · Expires {ship_day(lot["expiry"])}</p>'
            f'<p>Lot <code>{escape(lot["lotId"])}</code></p>'
            f'<p class="saved-decision"><strong>{summary}</strong></p><dl>'
            f'<div><dt>Decision</dt><dd>{decision}</dd></div>'
            f'<div><dt>Report applied</dt><dd>{saved_report}</dd></div>'
            f'<div><dt>Packs on hand</dt><dd>{lot["physicalUnits"]:,}</dd></div>'
            f'<div><dt>Packs held</dt><dd>{held:,}</dd></div>'
            f'<div><dt>Packs available</dt><dd>{available:,}</dd></div></dl>'
            f'<details class="inspection-id"><summary>IRIS inspection ID</summary><code>{issue}</code></details></section>')

    records = []
    for report in lot["reports"]:
        report_id = report["reportId"]
        if report_id == "counted" and stage != "counted":
            continue
        event = saved.get(report_id)
        entry = (f'<li><strong>{reports[report_id]}</strong><p>Practice inspection · {time_label(report["inspectedAt"])}</p>'
                 f'<p>{escape(report["finding"])}</p>')
        if event:
            entry += f'<p>Saved in IRIS · {time_label(event["recordedAt"], show_seconds=True)} · {event["heldUnits"]:,} held</p>'
        records.append(entry + '</li>')
    if stage != "counted":
        records.append('<li><strong>Crew count</strong><p>Pending. The handoff shows the count after Sam saves it.</p></li>')
    return body + history_panel(lot, time_label, ship_day) + '<section><h2>Indoor crew reports</h2><ul>' + "".join(records) + '</ul></section>'
