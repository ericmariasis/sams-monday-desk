"""Optional supplier arithmetic for the read-only dashboard."""
from html import escape


def scores(view):
    if not view:
        return ""
    suppliers = view["suppliers"]
    out = ['<section class="timeline" id="delivery-score"><p class="eyebrow">Peppermint bark · December 12</p>',
           '<h2>Who should Sam call first?</h2>',
           '<p>These trucks are expected December 12. Compare how many packs are unconfirmed with earlier deliveries across all products.</p>']
    for s in suppliers:
        out.append(f'<p><strong>{escape(s["name"])} · {s["packs"]:,} packs</strong></p>')
    for label,key in [("Who met the promised date?", "promised"), ("Who met the recorded estimate?", "estimated")]:
        out.append('<details><summary>'+label+'</summary><ul>')
        for s in suppliers:
            out.append(f'<li><strong>{escape(s["name"])}</strong><p>{s[key]:,} of {s["total"]:,} · {100*s[key]/s["total"]:.1f}%</p></li>')
        out.append('</ul>')
        if key=="promised":
            out.append('<p>The supplier gauge above uses this rule across all suppliers. Each scored shipment counts once.</p>')
        else:
            out.append('<p>Both comparisons use the same deliveries through December 11. '
                       'An estimate can change. This snapshot cannot tell us when a driver first gave that estimate.</p>')
        out.append('</details>')
    out.append('<details><summary>Check your call</summary>')
    a,b=sorted(suppliers,key=lambda x:x["packs"],reverse=True)
    if a["packs"]>b["packs"]:
        out.append(f'<p>For December 12, call <strong>{escape(a["name"])}</strong> about the larger unconfirmed quantity. '
                   'Ask whether the truck is still on schedule and which expiry dates are on the labels.</p>')
    else:
        out.append('<p>Both suppliers have the same quantity outstanding. Check the dates on the affected store orders before choosing.</p>')
    if (a["promised"]*b["total"] < b["promised"]*a["total"] and a["estimated"]*b["total"] > b["estimated"]*a["total"]):
        out.append(f'<p>{escape(b["name"])} met a greater share of promises. {escape(a["name"])} met a slightly higher share of recorded estimates. '
                   f'On {a["missedOnlyEstimate"]} deliveries, {escape(a["name"])} missed the estimate but still met its promise. '
                   'Neither rate tells us whether tomorrow’s truck will arrive.</p>')
    out.append('</details>')
    s=view.get("split")
    if s:
        late = s["days"]
        result = f'{late} days late' if late>0 else ('on time' if not late else f'{-late} days early')
        out.append(f'<details><summary>How should a split delivery count?</summary>'
                   f'<p>Prairie’s granola line · promised {s["promised"]} · completed {s["completed"]}</p>'
                   f'<p><strong>By shipment</strong> · {s["early"]} of 2 arrived on time.</p>'
                   f'<p><strong>By quantity</strong> · {s["onTimeQty"]} of {s["ordered"]} packs arrived on time ({100*s["onTimeQty"]/s["ordered"]:.1f}%).</p>'
                   f'<p><strong>By complete order line</strong> · {result}.</p>'
                   f'<p>Purchase order line <code>{escape(s["line"])}</code>. These packs are separate from the bark delivery.</p></details>')
    return "".join(out) + '</section>'

