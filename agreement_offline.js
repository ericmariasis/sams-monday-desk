// The offline rehearsal keeps accepted supplier terms alongside this tab's receipt register.
let pageAgreements = null;

function readOfflineAgreements() {
  const store = offlineReceivingStore();
  const value = store ? store.getItem('holiday-agreements-v1:'+location.pathname) : pageAgreements;
  if (!value) return [];
  const agreements = JSON.parse(value);
  if (!Array.isArray(agreements)) throw new Error('Could not read the saved supplier agreements.');
  return agreements;
}

function writeOfflineAgreements(agreements) {
  const store = offlineReceivingStore();
  const value = JSON.stringify(agreements);
  if (store) store.setItem('holiday-agreements-v1:'+location.pathname,value);
  else pageAgreements = value;
}

function sameAgreementValue(a,b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every(key=>Object.hasOwn(b,key) && sameAgreementValue(a[key],b[key]));
}

function agreementReceiptLots(agreement,receipts) {
  const earlier = new Set(agreement.baselineLotIds);
  const lots = [];
  let received = 0;
  // Use register order. Once this delivery is complete, later lots belong to a subsequent delivery.
  for (const row of receipts) {
    if (row.shipmentId !== agreement.shipmentId || row.lineId !== agreement.lineId || earlier.has(row.lotId)) continue;
    const tier = row.expiry >= agreement.laterExpiry ? 'later' : row.expiry >= agreement.expiry ? 'printed' : 'shortDated';
    lots.push({lotId:row.lotId,qty:row.qty,expiry:row.expiry,receivedOn:row.receivedOn,tier,
      late:row.receivedOn > agreement.receivedOn});
    received += row.qty;
    if (received >= agreement.qty) break;
  }
  return lots;
}

function agreedOrderDispatch(source,agreement,outbound) {
  const order = source.orders.find(row=>row.id === agreement.order.id);
  const lines = order?.lines || agreement.expectedTicket.lines;
  const orderedQty = lines.reduce((sum,line)=>sum+line.qty,0);
  const remaining = lines.map(line=>line.qty);
  const shipments = new Map();
  let shippedQty = 0;
  const sorted = [...outbound].sort((a,b)=>compareKeys(a.shippedOn,b.shippedOn) || compareKeys(a.id,b.id));
  for (const row of sorted) {
    if (!Number.isFinite(row.qty) || row.qty <= 0 || row.lineNumber == null) continue;
    const matches = lines.filter(line=>line.lineNumber === row.lineNumber && line.product === row.product);
    if (matches.length !== 1) continue;
    const i = lines.indexOf(matches[0]);
    const take = Math.min(row.qty,remaining[i]);
    if (!take) continue;
    shippedQty += take;
    remaining[i] -= take;
    shipments.set(row.id,{id:row.id,shippedOn:row.shippedOn});
  }
  const status = shippedQty === 0 ? 'none' : shippedQty < orderedQty ? 'partial' : 'shipped';
  return {status,shippedQty,orderedQty,shipments:[...shipments.values()]};
}

function verifySupplierAgreement(source,receipts,promises,agreement,outbound=[]) {
  const physical = planWithPromises(source,receipts,promises,agreement.window);
  return compareAgreementReceipts(source,receipts,agreement,outbound,physical);
}

function compareAgreementReceipts(source,receipts,agreement,outbound,physical) {
  const lots = agreementReceiptLots(agreement,receipts);
  let receivedQty = 0, printedQty = 0, laterQty = 0, shortDatedQty = 0, lateQty = 0;
  let onTimeUsable = 0, onTimeLater = 0;
  for (const lot of lots) {
    receivedQty += lot.qty;
    if (lot.tier === 'later') laterQty += lot.qty;
    else if (lot.tier === 'printed') printedQty += lot.qty;
    else shortDatedQty += lot.qty;
    if (lot.late) lateQty += lot.qty;
    else {
      if (lot.tier !== 'shortDated') onTimeUsable += lot.qty;
      if (lot.tier === 'later') onTimeLater += lot.qty;
    }
  }
  const missingQty = Math.max(0,agreement.qty-receivedQty);
  const excessQty = Math.max(0,receivedQty-agreement.qty);
  const laterShort = Math.max(0,agreement.laterQty-onTimeLater);
  let status;
  if (!receivedQty) status = 'awaiting';
  else if (missingQty) status = 'partial';
  else if (excessQty || laterShort || onTimeUsable < agreement.qty) status = 'variance';
  else status = 'met';
  const actualOrder = agreement.order ? physical.orders.find(order=>order.id === agreement.order.id) || null : null;
  const picked = new Set(actualOrder?.picks.map(p=>p.lotId) || []);
  const recoveryReceipts = receipts.filter(r=>r.recovery?.agreementId === agreement.id).map(r=>{
    const {supplier,readyBefore,readyAfter,orderRecovered} = r.recovery;
    const {lotId,shipmentId,lineId,qty,expiry,receivedOn} = r;
    return {lotId,shipmentId,lineId,qty,expiry,receivedOn,supplier,readyBefore,readyAfter,orderRecovered,directPick:picked.has(lotId)};
  });
  return {agreement,status,receivedQty,printedQty,laterQty,shortDatedQty,lateQty,missingQty,excessQty,laterShort,
    receipts:lots,actualReady:physical.ready,total:physical.total,actualOrder,
    dispatch:agreedOrderDispatch(source,agreement,outbound),recoveryReceipts};
}

function findAgreementRecovery(source,shipments,receipts,promises,agreement,outbound=[]) {
  const stock = receivingLotSource(source,receipts);
  const {plan,held} = projectDeliveryLots(stock,promises,agreement.window,[]);
  const comparison = compareAgreementReceipts(source,receipts,agreement,outbound,plan);
  const order = comparison.actualOrder;
  const options = [];
  const result = {agreementId:agreement.id,agreementStatus:comparison.status,laterShort:comparison.laterShort,
    order:agreement.order,part:agreement.part,name:agreement.name,stockReady:plan.ready,total:plan.total,
    options,evidence:comparison.recoveryReceipts};
  if (comparison.status !== 'variance') return {...result,status:'awaitingVariance'};
  if (comparison.dispatch.status === 'shipped') return {...result,status:'shipped'};
  if (comparison.dispatch.status === 'partial') return {...result,status:'partialDispatch'};
  if (order?.ready) return {...result,status:'alreadyCovered'};
  if (!order || order.shortages.length !== 1 || order.shortages[0].part !== agreement.part || order.shortages[0].qty !== 1) {
    return {...result,status:'notOnePackShort'};
  }
  const required = new Set(plan.orders.filter(o=>o.ready).map(o=>o.id));
  required.add(order.id);
  const limits = promisedShortageLimits(held);
  const lotId = nextPreviewLotId(source,receipts,promises);
  for (const {shipment,lots} of pendingShipments(shipments,receipts)) {
    if (shipment.id === agreement.shipmentId || shipment.supplier.trim().toLowerCase() === agreement.supplier.trim().toLowerCase()) continue;
    for (const lot of lots) {
      if (lot.part !== agreement.part || lot.qty < 1 || lot.arrival > order.shipDate) continue;
      const pack = {lotId,part:lot.part,qty:1,shipmentId:shipment.id,lineId:lot.lineId,receivedOn:lot.arrival,expiry:lot.expiry};
      const next = projectDeliveryLots(receivingLotSource(stock,[pack]),promises,agreement.window,[]);
      if (next.plan.orders.some(o=>required.has(o.id) && !o.ready) || !preservesPromiseHolds(next.held,limits)) continue;
      options.push({shipmentId:shipment.id,lineId:lot.lineId,supplier:shipment.supplier,eta:shipment.eta,
        availableOn:lot.arrival,expiry:lot.expiry,qty:1,remaining:lot.qty,part:lot.part,name:agreement.name,
        projectedReady:next.plan.ready,order:agreement.order});
    }
  }
  options.sort((a,b)=>compareKeys(a.availableOn,b.availableOn) || compareKeys(a.supplier,b.supplier) ||
    compareKeys(a.eta,b.eta) || compareKeys(a.shipmentId,b.shipmentId) || compareKeys(a.lineId,b.lineId));
  return {...result,status:options.length?'options':'noOptions'};
}

function confirmRecoveryReceipt(source,shipments,receipts,promises,agreement,input,outbound=[]) {
  const {receipt,duplicate} = confirmOfflineReceipt(source,shipments,receipts,input);
  function conflict(message) { throw Object.assign(new Error(message),{status:409}); }
  if (duplicate) {
    const original = receipts.find(r=>r.lotId === receipt.lotId);
    if (original.recovery?.agreementId !== agreement.id) conflict('That lot is already recorded outside this agreement’s recovery.');
    return {receipt:{...receipt,recovery:original.recovery},duplicate:true};
  }
  if (receipt.qty !== 1) conflict('This recovery calls for one pack. Check the received quantity.');
  const report = findAgreementRecovery(source,shipments,receipts,promises,agreement,outbound);
  const option = report.options.find(o=>o.shipmentId === receipt.shipmentId && o.lineId === receipt.lineId);
  if (!option) conflict('This line is no longer a one-pack recovery for the order. Verify the agreement again.');
  const after = planWithPromises(source,[...receipts,receipt],promises,agreement.window);
  const target = after.orders.find(o=>o.id === agreement.order.id);
  const recovery = {agreementId:agreement.id,supplier:option.supplier,readyBefore:report.stockReady,
    readyAfter:after.ready,orderRecovered:target.ready};
  return {receipt:{...receipt,recovery},duplicate:false};
}

function saveSupplierAgreement(source,shipments,receipts,promises,agreements,input) {
  function reject(message,status=400) { throw Object.assign(new Error(message),{status}); }
  function hasFields(value,keys) {
    return value && typeof value === 'object' && !Array.isArray(value) &&
      Object.keys(value).length === keys.length && keys.every(key=>Object.hasOwn(value,key));
  }
  if (!hasFields(input,['id','draft','expected'])) reject('Choose a current counteroffer to save.');
  const {id,draft,expected} = input;
  if (typeof id !== 'string' || id.length !== 36 || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)) {
    reject('Supply a valid agreement ID.');
  }
  const quantities = ['printedQty','laterQty','ready'];
  if (!draft || typeof draft !== 'object' || Array.isArray(draft) ||
      !hasFields(expected,[...quantities,'orderId','ticket','baselineLotIds','otherLines']) ||
      !quantities.every(key=>Number.isInteger(expected[key]))) {
    reject('Include the split, order and ticket shown in the counteroffer.');
  }
  const sameTerms = prior=>sameAgreementValue(prior.draft,draft) && sameAgreementValue(prior.expected,expected);
  const prior = agreements.find(row=>row.id === id);
  if (prior) {
    if (!sameTerms(prior)) reject('This agreement ID has already been used for different terms.',409);
    return {agreement:prior,duplicate:true};
  }
  for (const existing of agreements) {
    if (existing.shipmentId !== draft.shipmentId || existing.lineId !== draft.lineId) continue;
    const observed = agreementReceiptLots(existing,receipts);
    if (observed.reduce((total,lot)=>total+lot.qty,0) >= existing.qty) continue;
    if (sameTerms(existing)) return {agreement:existing,duplicate:true};
    reject('This shipment line already has an agreement awaiting receipts.',409);
  }
  const report = previewCounteroffer(source,shipments,receipts,promises,draft);
  if (report.status !== 'possible' || report.trace?.status !== 'linked') {
    reject('Calculate a current split with a traced order before saving.',409);
  }
  const {ticket,order} = report.trace.steps.at(-1);
  const {printedQty,laterQty,ready} = report.split;
  const current = {printedQty,laterQty,ready,orderId:order.id,ticket,baselineLotIds:report.baselineLotIds,otherLines:report.otherLines};
  if (!sameAgreementValue(expected,current)) reject('The receiving plan has changed. Calculate the counteroffer again.',409);
  const shipment = shipments.find(s=>s.id === draft.shipmentId);
  const agreement = {id,shipmentId:shipment.id,lineId:draft.lineId,supplier:shipment.supplier,part:report.trace.part,name:report.trace.name,
    window:report.window,qty:report.qty,printedQty,laterQty,expiry:report.expiry,laterExpiry:report.laterExpiry,
    receivedOn:report.receivedOn,order,expectedTicket:ticket,expectedReady:ready,total:report.total,
    otherLines:report.otherLines,baselineLotIds:report.baselineLotIds,draft,expected:current};
  return {agreement:JSON.parse(JSON.stringify(agreement)),duplicate:false};
}
