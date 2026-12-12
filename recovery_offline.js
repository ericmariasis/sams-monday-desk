// Offline equivalent of order_recovery.plan for the single-file warehouse walkthrough.
// Dates in the pinned snapshot are ISO calendar dates at LOC-WARE-001.
// Call only at the operational view boundary, before receipts, promises or reservations.
// Historical case replays keep the original snapshot and never call this adapter.
function inspectionAdjustedStock(source) {
  const available = typeof window === 'undefined' ? null : window.inspectionAvailableQuantity;
  if (!available) return source;
  return {...source, lots:source.lots.map(lot=>({...lot, qty:available(lot.id,lot.qty)}))};
}
function firstPickExpiry(shipDate) {
  const day = new Date(shipDate + 'T00:00:00Z');
  day.setUTCDate(day.getUTCDate() + 22);
  return day.toISOString().slice(0, 10);
}

function pickFromLot(lot, name, qty) {
  const pick = {part:lot.part, name, lotId:lot.id, expiry:lot.expiry, qty, simulated:Boolean(lot.projected)};
  if (lot.shipmentId) Object.assign(pick, {shipmentId:lot.shipmentId, lineId:lot.lineId, receivedOn:lot.arrival});
  return pick;
}

function planRecovery(source, windowName = 'week', packs = 0, protect = '', earlier = '', held = new Map()) {
  if (!['week', 'extended'].includes(windowName)) throw new Error('Unknown shipping window.');
  if (!Number.isInteger(packs) || packs < 0 || packs > 90) throw new Error('Use 0–90 whole packs.');
  const snapshotDate = '2026-12-11';
  const week = windowName === 'week';
  const orders = source.orders
    .filter(order => week ? order.committed >= '2026-12-14' && order.committed <= '2026-12-20'
                          : order.committed <= '2026-12-28')
    .map(order => ({...order, shipDate: order.committed < snapshotDate ? snapshotDate : order.committed}));
  if (protect && !orders.some(order => order.id === protect)) throw new Error('Order outside this window.');
  if (earlier) {
    if (held.has(earlier)) throw new Error('This order has a saved ship date.');
    const moved = orders.find(order => order.id === earlier);
    if (!moved || moved.requested < snapshotDate || !(moved.requested < moved.committed)) {
      throw new Error('Requested dispatch date is unavailable.');
    }
    moved.shipDate = moved.requested;
  }
  orders.sort((a, b) => Number(b.id === protect) - Number(a.id === protect) ||
    a.shipDate.localeCompare(b.shipDate) || a.committed.localeCompare(b.committed) || a.id.localeCompare(b.id));

  const stock = new Map();
  for (const row of source.lots) {
    if (!row.expiry || row.qty <= 0) continue;
    if (!stock.has(row.part)) stock.set(row.part, []);
    stock.get(row.part).push({...row});
  }
  for (const lots of stock.values()) {
    lots.sort((a, b) => a.expiry.localeCompare(b.expiry) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  }

  let incoming = packs;
  let ready = 0;
  const reports = orders.map(order => {
    const quantities = new Map();
    const lines = order.lines.map(({product, qty}) => {
      for (const item of source.recipes[product]) {
        quantities.set(item.part, (quantities.get(item.part) || 0) + item.qty * qty);
      }
      return {product, name:source.names[product], qty};
    });
    const promised = held.get(order.id);
    if (promised) {
      const covered = !promised.shortages.length;
      if (covered) ready++;
      return {id:order.id, customer:order.customer, requested:order.requested, committed:order.committed,
        shipDate:promised.shipDate, promised:true, ready:covered, lines, shortages:promised.shortages, picks:covered ? promised.picks : []};
    }
    const firstEligible = firstPickExpiry(order.shipDate);
    const picks = [], shortages = [], allocations = [];
    let projected = 0;
    for (const part of [...quantities.keys()].sort()) {
      const name = source.names[part];
      let need = quantities.get(part);
      for (const lot of stock.get(part) || []) {
        if (need === 0) break;
        if (lot.qty <= 0 || lot.expiry < firstEligible || (lot.arrival && lot.arrival > order.shipDate)) continue;
        const qty = Math.min(need, lot.qty);
        picks.push(pickFromLot(lot, name, qty));
        allocations.push([lot, qty]);
        need -= qty;
      }
      if (need && part === 'PART001' && incoming > 0 && order.shipDate >= '2026-12-15') {
        projected = Math.min(need, incoming);
        picks.push({part, name, lotId:'', expiry:'', qty:projected, simulated:true});
        need -= projected;
      }
      if (need > 0) shortages.push({part, name, qty:need});
    }
    const covered = shortages.length === 0;
    if (covered) {
      ready++;
      for (const [lot, qty] of allocations) lot.qty -= qty;
      incoming -= projected;
    }
    return {id:order.id, customer:order.customer, requested:order.requested, committed:order.committed,
      shipDate:order.shipDate, ready:covered, lines, shortages, picks:covered ? picks : []};
  });
  return {window:windowName, packs, protect, earlier, total:orders.length, ready, orders:reports};
}
