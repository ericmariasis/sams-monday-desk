"""Present the native stock labels without revealing the assigned pick before a choice."""
from datetime import date


def ticket_view(raw, chosen):
    """Release the live pick and both date calculations only after this judge commits a label."""
    view = dict(raw, packChoice=None)
    if raw.get("activeReport") != "counted":
        return view
    if chosen is None:
        for key in ("ready", "readyOrders", "barkPick", "shortBarkUnits", "releaseImpact"):
            view.pop(key, None)
        return view
    labels = raw["packLabels"]
    minimum = raw["minimumShelfDays"]
    pick = raw["barkPick"]
    assigned = next((l for l in labels if pick and l["lotId"] == pick["lotId"] and l["expiry"] == pick["expiry"]), None)
    if not assigned or {l["bin"] for l in labels} != {"B01","B02"} or len(labels) != 2:
        raise RuntimeError("Could not reconcile the labels with the live IRIS ticket.")
    day = date.fromisoformat(raw["shipDate"])
    rows = []
    for label in labels:
        days = (date.fromisoformat(label["expiry"])-day).days
        rows.append(dict(label, daysRemaining=days, marginDays=days-minimum))
    view["packChoice"] = {"chosen":chosen, "assignedBin":assigned["bin"], "calculations":rows}
    return view
