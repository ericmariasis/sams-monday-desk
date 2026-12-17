// Local rehearsal of the receiving queue. Both ranking and confirmed picks use the shipping allocator.
function receivingLotSource(source, receipts) {
  return {...source,lots:source.lots.concat(receipts.map(r => ({
    id:r.lotId,part:r.part,qty:r.onHand ?? r.qty,expiry:r.expiry,arrival:r.receivedOn,
    shipmentId:r.shipmentId,lineId:r.lineId
  })))};
}

function compareKeys(a,b) { return a < b ? -1 : a > b ? 1 : 0; }

function receivingFloor(receipts) {
  return receipts.reduce((latest,r) => r.receivedOn > latest ? r.receivedOn : latest, '2026-12-15');
}

function sortedReceipts(receipts) {
  return [...receipts].sort((a,b) => compareKeys(a.receivedOn,b.receivedOn) || compareKeys(a.lotId,b.lotId));
}

function pendingShipments(shipments, receipts) {
  const floor = receivingFloor(receipts);
  const history = sortedReceipts(receipts);
  const pending = [];
  for (const shipment of shipments) {
    const entries = history.filter(r => r.shipmentId === shipment.id);
    const lines = shipment.lines.map(line => {
      const received = entries.filter(r => r.lineId === line.id).reduce((sum,r) => sum+r.qty,0);
      return {...line,received,remaining:line.qty-received};
    });
    const remaining = lines.filter(line => line.remaining > 0 && line.unit.toLowerCase() === 'each');
    if (!remaining.length) continue;
    const availableOn = shipment.eta > floor ? shipment.eta : floor;
    const lots = remaining.map(line => ({id:'projected:'+line.id, part:line.part, qty:line.remaining,
      expiry:'2027-02-01', arrival:availableOn, projected:true, shipmentId:shipment.id,lineId:line.id}));
    pending.push({shipment:{...shipment, availableOn, lines, receipts:entries},lots});
  }
  return pending;
}

function rankReceivingQueue(source, shipments, receipts, windowName = 'week', promises = []) {
  const stock = receivingLotSource(source,receipts);
  const allocate = data => promises.length ? planHeldStock(data,promises,windowName) : planRecovery(data,windowName);
  const baseline = allocate(stock);
  const before = new Map(baseline.orders.map(order => [order.id,order.ready]));
  const ranked = [];
  for (const {shipment,lots} of pendingShipments(shipments,receipts)) {
    const after = allocate({...stock,lots:stock.lots.concat(lots)});
    const gained = [], lost = [];
    for (const order of after.orders) {
      if (order.ready !== before.get(order.id)) {
        (order.ready ? gained : lost).push({id:order.id,customer:order.customer,shipDate:order.shipDate});
      }
    }
    ranked.push({...shipment,gain:after.ready-baseline.ready,gained,lost});
  }
  ranked.sort((a,b) => b.gain-a.gain || compareKeys(a.eta,b.eta) || compareKeys(a.id,b.id));
  return {window:windowName,ready:baseline.ready,total:baseline.total,improving:ranked.filter(s => s.gain>0).length,
    assumedReceiptFloor:receivingFloor(receipts),assumedExpiry:'2027-02-01',receipts:sortedReceipts(receipts),shipments:ranked};
}

function confirmOfflineReceipt(source, shipments, receipts, input, preview=false) {
  function reject(message,status=400) { throw Object.assign(new Error(message),{status}); }
  const keys = ['shipmentId','lineId','lotId','qty','receivedOn','expiry'];
  const acknowledged=input?.confirmReceivedOn;
  if (acknowledged!==undefined) {
    if (typeof acknowledged!=='string' || acknowledged!==input.receivedOn) reject('The receipt date changed. Check it again before saving.');
    input={...input}; delete input.confirmReceivedOn;
  }
  if (!input || typeof input !== 'object' || Array.isArray(input) || Object.keys(input).length !== keys.length ||
      keys.some(key => !Object.hasOwn(input,key))) reject('Provide the shipment, line, lot ID, quantity, receipt date and expiry.');
  if (typeof input.lotId !== 'string' || !/^[a-zA-Z0-9]/.test(input.lotId) || input.lotId.length > 64 || /[^A-Za-z0-9._-]/.test(input.lotId)) {
    reject('Use a lot ID of up to 64 letters, digits, dots, underscores or hyphens, starting with a letter or digit.');
  }
  if (!Number.isSafeInteger(input.qty) || input.qty < 1) reject('Enter a positive whole quantity.');
  function validDate(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000')) return false;
    const day = new Date(value+'T00:00:00Z');
    return Number.isFinite(day.getTime()) && day.toISOString().slice(0,10) === value;
  }
  if (!validDate(input.receivedOn) || !validDate(input.expiry)) reject('Enter the receipt date and expiry printed on the lot.');
  const id = input.lotId.toLowerCase();
  const existing = receipts.find(r => r.lotId.toLowerCase() === id);
  if (existing && keys.every(key => existing[key] === input[key])) return {receipt:{...input,part:existing.part},duplicate:true};
  if (existing) reject('This lot ID is already recorded with different details.',409);
  const shipment = shipments.find(s => s.id === input.shipmentId);
  const line = shipment?.lines.find(l => l.id === input.lineId);
  if (!line || line.unit.toLowerCase() !== 'each') reject('Choose a shipment line measured in units.');
  if (input.receivedOn <= '2026-12-11' || input.receivedOn < shipment.shippedOn) {
    reject('Enter a receipt date after December 11 and on or after the shipment’s ship date.');
  }
  if (source.lots.some(lot => lot.id.toLowerCase() === id)) reject('This lot ID already exists in warehouse inventory.',409);
  const received = receipts.filter(r => r.shipmentId === shipment.id && r.lineId === line.id).reduce((sum,r) => sum+r.qty,0);
  if (input.qty > line.qty-received) reject('The quantity exceeds the outstanding units on this shipment line.',409);
  if (!preview && input.receivedOn>'2026-12-28' && !acknowledged) reject('Confirm the date after December 28. It puts every pending truck outside the plan.');
  return {receipt:{...input,part:line.part},duplicate:false};
}

// The replay keeps receipts per tab and file. Live receipts are stored by SCO.
let receivingReplayStore;
let pageReceipts = [];
function offlineReceivingStore() {
  if (receivingReplayStore === undefined) {
    try { receivingReplayStore = window.sessionStorage; }
    catch { receivingReplayStore = null; }
  }
  return receivingReplayStore;
}
function readOfflineReceipts() {
  const store = offlineReceivingStore();
  const value = store ? store.getItem('holiday-receiving-v1:'+location.pathname) : null;
  if (!value) return store ? [] : pageReceipts;
  const entries = JSON.parse(value);
  if (!Array.isArray(entries)) throw new Error('Could not read the saved rehearsal receipts.');
  return entries;
}
// Apply the forecast check only when saving to the receiving ledger. Independent
// practice scenarios also calculate receipts but never move this desk's dates.
function writeOfflineReceipts(receipts, confirmedDate) {
  const day=receipts.at(-1).receivedOn;
  if (day>'2026-12-17' && day>receivingFloor(receipts.slice(0,-1)) && day!==confirmedDate) {
    throw new Error('Confirm the date before moving the forecast past December 17.');
  }
  const store = offlineReceivingStore();
  if (store) store.setItem('holiday-receiving-v1:'+location.pathname,JSON.stringify(receipts));
  else pageReceipts = receipts;
}
