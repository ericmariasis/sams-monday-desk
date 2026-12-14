// The standalone walkthrough keeps promises and receipts in the same browser tab.
let pagePromises = [];

function readOfflinePromises() {
  const store = offlineReceivingStore();
  if (!store) return pagePromises;
  const saved = store.getItem('holiday-promises-v1:' + location.pathname);
  if (!saved) return [];
  const entries = JSON.parse(saved);
  if (!Array.isArray(entries)) throw new Error('Could not read the saved store promises.');
  return entries;
}

function writeOfflinePromises(promises) {
  const store = offlineReceivingStore();
  if (store) store.setItem('holiday-promises-v1:' + location.pathname, JSON.stringify(promises));
  else pagePromises = promises;
}

function reservePromiseLots(source, promises) {
  const lots = new Map(source.lots.map(lot => [lot.id, {...lot}]));
  const deliveries = [...lots.values()].filter(lot => lot.shipmentId)
    .sort((a,b) => compareKeys(a.expiry,b.expiry) || compareKeys(a.id,b.id));
  const held = new Map();
  const pending = [];
  // All exact physical claims get first use, even for stores outside the visible window.
  for (const promise of promises) {
    const state = {shipDate:promise.shipDate, picks:[], shortages:[], unmetClaims:[]};
    const cutoff = firstPickExpiry(promise.shipDate);
    held.set(promise.orderId,state);
    for (const claim of promise.picks) {
      let need = claim.qty;
      const lot = lots.get(claim.lotId);
      if (!claim.simulated && lot && lot.part === claim.part && lot.expiry >= cutoff &&
          (!lot.arrival || lot.arrival <= promise.shipDate)) {
        const take = Math.min(need,Math.max(0,lot.qty));
        if (take) {
          state.picks.push(pickFromLot(lot,claim.name,take));
          lot.qty -= take;
          need -= take;
        }
      }
      if (need) pending.push({state, cutoff, claim, need});
    }
  }
  // For unresolved claims, prefer a physical receipt and then the named shipment line.
  for (const request of pending) {
    const {state, cutoff, claim} = request;
    let need = request.need;
    const candidates = deliveries.filter(lot => lot.part === claim.part && lot.qty > 0 &&
      lot.expiry >= cutoff && lot.arrival <= state.shipDate);
    candidates.sort((a,b) => Number(Boolean(a.projected)) - Number(Boolean(b.projected)) ||
      Number(a.lineId !== claim.lineId) - Number(b.lineId !== claim.lineId));
    for (const lot of candidates) {
      const take = Math.min(need,lot.qty);
      state.picks.push(pickFromLot(lot,claim.name,take));
      lot.qty -= take;
      need -= take;
      if (!need) break;
    }
    if (need) {
      state.unmetClaims.push(claim);
      const prior = state.shortages.find(s => s.part === claim.part);
      if (prior) prior.qty += need;
      else state.shortages.push({part:claim.part, name:claim.name, qty:need});
    }
  }
  return {remaining:{...source,lots:[...lots.values()]}, held};
}

function planHeldStock(source,promises,windowName='week',packs=0,protect='',earlier='') {
  if (!promises.length) return planRecovery(source,windowName,packs,protect,earlier);
  const {remaining,held} = reservePromiseLots(source,promises);
  return planRecovery(remaining,windowName,packs,protect,earlier,held);
}

function planWithPromises(source,receipts,promises,windowName='week',packs=0,protect='',earlier='') {
  return planHeldStock(receivingLotSource(source,receipts),promises,windowName,packs,protect,earlier);
}

function promiseOrderRef(order) {
  return {id:order.id,customer:order.customer,shipDate:order.shipDate};
}

function storeCommitment(order,windowName,shipmentId) {
  const picks = order.picks.map(pick => pick.simulated ? {...pick,lotId:''} : {...pick});
  return {orderId:order.id, customer:order.customer, shipDate:order.shipDate, window:windowName, shipmentId, picks};
}

function saveOrderPromise(source,shipments,receipts,promises,input) {
  function reject(message,status=400) { throw Object.assign(new Error(message),{status}); }
  const fields = ['orderId','window','shipmentId'];
  if (!input || Object.keys(input).length !== fields.length || fields.some(key => typeof input[key] !== 'string') ||
      !input.orderId || !['week','extended'].includes(input.window)) {
    reject('Choose a store order, shipping window and source for the promise.');
  }
  const {orderId,window:windowName,shipmentId} = input;
  const prior = promises.find(p => p.orderId === orderId);
  if (prior) {
    if (prior.shipmentId !== shipmentId || prior.window !== windowName) reject('This order already has a saved promise with different details.',409);
    return {promise:prior,duplicate:true};
  }
  if (input.window==='week') throw Object.assign(new Error('Week only excludes earlier orders. Review this promise with the backlog included.'),{status:409});
  const stock = receivingLotSource(source,receipts);
  const physical = planHeldStock(stock,promises,windowName);
  let order = physical.orders.find(o => o.id === orderId);
  if (!order) reject('Choose an order in the selected shipping window.');
  if (shipmentId) {
    if (order.ready) reject('This order can already be promised from recorded stock.',409);
    const candidate = pendingShipments(shipments,receipts).find(entry => entry.shipment.id === shipmentId);
    if (!candidate) reject('This shipment has no remaining units to support the promise.',409);
    const forecast = planHeldStock({...stock,lots:stock.lots.concat(candidate.lots)},promises,windowName);
    order = forecast.orders.find(o => o.id === orderId);
    if (!order.ready || !order.picks.some(pick => pick.simulated)) reject('This order has no complete allocation backed by the selected shipment.',409);
  } else if (!order.ready) {
    reject('Recorded stock cannot cover every component of this order.',409);
  }
  return {promise:storeCommitment(order,windowName,shipmentId),duplicate:false};
}

function promiseChanges(report,before) {
  const covered = [], gained = [], lost = [];
  for (const order of report.orders) {
    const ref = promiseOrderRef(order);
    if (order.ready) {
      covered.push(ref);
      if (!before.has(order.id)) gained.push(ref);
    } else if (before.has(order.id)) {
      lost.push({...ref,shortages:order.shortages});
    }
  }
  return {ready:report.ready, covered, gained, lost};
}

function assessStorePromises(stock,receipts,promises,pending) {
  const {held} = reservePromiseLots(stock,promises);
  const inboundById = new Map(pending.map(entry => [entry.shipment.id,entry]));
  const forecasts = new Map();
  function canCover(shipment,lots,orderId) {
    if (!forecasts.has(shipment.id)) {
      forecasts.set(shipment.id,reservePromiseLots({...stock,lots:stock.lots.concat(lots)},promises).held);
    }
    return !forecasts.get(shipment.id).get(orderId).shortages.length;
  }
  const statuses = promises.map(saved => {
    const {picks,shortages,unmetClaims} = held.get(saved.orderId);
    let status = 'covered', reason = 'Recorded lots cover all components for the promised ship date.';
    if (shortages.length) {
      const inbound = inboundById.get(saved.shipmentId);
      const lines = new Set(unmetClaims.filter(p => p.simulated).map(p => p.lineId));
      const observed = receipts.filter(r => lines.has(r.lineId));
      const cutoff = firstPickExpiry(saved.shipDate);
      if (inbound && !observed.length && unmetClaims.every(p => p.simulated) && canCover(inbound.shipment,inbound.lots,saved.orderId)) {
        status = 'awaiting';
        reason = 'The supporting shipment still needs to be received.';
      } else {
        status = 'atRisk';
        reason = 'Recorded lots are short of eligible units for the promised ship date.';
        if (observed.length && observed.every(r => r.receivedOn > saved.shipDate)) {
          reason = 'The supporting delivery arrived after the promised ship date.';
        } else if (observed.length && observed.every(r => r.expiry < cutoff)) {
          reason = 'The received lots have fewer than 22 days of shelf life on the promised ship date.';
        } else if (observed.length) {
          reason = 'The received quantities do not cover all eligible units promised to this store.';
        } else if (inbound && inbound.shipment.availableOn > saved.shipDate) {
          reason = 'The remaining shipment is expected after the promised ship date.';
        }
      }
    }
    return {...saved,status,reason,shortages,picks,alternatives:[]};
  });
  const missing = statuses.filter(s => s.shortages.length);
  if (!missing.length) return statuses;
  const byArrival = [...pending].sort((a,b) => compareKeys(a.shipment.availableOn,b.shipment.availableOn) ||
    compareKeys(a.shipment.eta,b.shipment.eta) || compareKeys(a.shipment.id,b.shipment.id));
  for (const {shipment,lots} of byArrival) {
    const useful = missing.filter(s => s.shipmentId !== shipment.id && s.alternatives.length < 3 && shipment.availableOn <= s.shipDate);
    if (!useful.length) continue;
    for (const status of useful) {
      if (canCover(shipment,lots,status.orderId)) {
        const {id,supplier,eta,availableOn} = shipment;
        status.alternatives.push({id,supplier,eta,availableOn});
      }
    }
  }
  return statuses;
}

function comparePromises(source,shipments,receipts,promises,windowName='extended',shipmentId='') {
  if (!['week','extended'].includes(windowName) || typeof shipmentId !== 'string') {
    throw new Error('Choose a valid shipping window and incoming shipment.');
  }
  const stock = receivingLotSource(source,receipts);
  const pending = pendingShipments(shipments,receipts);
  const original = shipments.find(s => s.id === shipmentId);
  if (shipmentId && !original && !receipts.some(r => r.shipmentId === shipmentId) &&
      !promises.some(p => p.shipmentId === shipmentId)) throw new Error('Choose a shipment in this warehouse.');
  if (!shipmentId && pending.length) shipmentId = rankReceivingQueue(source,shipments,receipts,windowName,promises).shipments[0].id;
  const selected = pending.find(entry => entry.shipment.id === shipmentId);
  const candidate = {...stock,lots:stock.lots.concat(selected?.lots || [])};
  const baseline = planHeldStock(stock,promises,windowName);
  const before = new Set(baseline.orders.filter(o => o.ready).map(o => o.id));
  const savedIds = new Set(promises.map(p => p.orderId));
  const physical = baseline.orders.filter(o => o.ready && !savedIds.has(o.id));
  const freeze = promises.concat(physical.map(o => storeCommitment(o,windowName,'')));
  const dispatch = planRecovery(candidate,windowName);
  const keepSaved = promises.length ? planHeldStock(candidate,promises,windowName) : dispatch;
  const keepAll = planHeldStock(candidate,freeze,windowName);
  const conditional = keepSaved.orders.filter(o => o.ready && !before.has(o.id) && !savedIds.has(o.id) && o.picks.some(p => p.simulated));
  const options = pending.map(({shipment:{id,supplier,eta}}) => ({id,supplier,eta}));
  if (shipmentId && !selected) {
    options.push({id:shipmentId,supplier:original?.supplier || 'Recorded shipment',eta:original?.eta || '',pending:false});
  }
  return {window:windowName,total:baseline.total,baselineReady:before.size,shipmentId,availableOn:selected?.shipment.availableOn || '',
    assumedExpiry:'2027-02-01',shipments:options,
    dispatch:promiseChanges(dispatch,before),keepAll:promiseChanges(keepAll,before),keepSaved:promiseChanges(keepSaved,before),
    promises:assessStorePromises(stock,receipts,promises,pending),
    eligible:{physical:physical.map(promiseOrderRef),conditional:conditional.map(promiseOrderRef)}};
}

function knownOfflineShipment(shipments,receipts,promises,id) {
  const shipment = shipments.find(s => s.id === id);
  if (shipment) return shipment;
  if (receipts.some(r => r.shipmentId === id) || promises.some(p => p.shipmentId === id)) {
    return {id,supplier:'Recorded shipment',eta:''};
  }
  throw new Error('Choose a shipment in this warehouse.');
}

function projectDeliveryLots(physical,promises,windowName,lots) {
  const {remaining,held} = reservePromiseLots({...physical,lots:physical.lots.concat(lots)},promises);
  return {plan:planRecovery(remaining,windowName,0,'','',held),held};
}

function promisedShortageLimits(held) {
  return new Map([...held].map(([id,state]) => [id,new Map(state.shortages.map(s => [s.part,s.qty]))]));
}

function preservesPromiseHolds(held,limits) {
  for (const [id,state] of held) {
    if (state.shortages.some(s => s.qty > (limits.get(id).get(s.part) || 0))) return false;
  }
  return true;
}

function worsenedPromiseRefs(promises,held,limits) {
  return promises.filter(p => held.get(p.orderId).shortages.some(s => s.qty > (limits.get(p.orderId).get(s.part) || 0)))
    .map(p => ({id:p.orderId,customer:p.customer,shipDate:p.shipDate}));
}

function findOrderRecovery(source,shipments,receipts,promises,windowName,shipmentId,orderId) {
  if (!['week','extended'].includes(windowName) || typeof shipmentId !== 'string' || !shipmentId ||
      typeof orderId !== 'string' || !orderId) {
    throw new Error('Choose a shipping window, incoming shipment and store order.');
  }
  const original = knownOfflineShipment(shipments,receipts,promises,shipmentId);
  const physical = receivingLotSource(source,receipts);
  const stock = planHeldStock(physical,promises,windowName);
  const stockOrder = stock.orders.find(o => o.id === orderId);
  if (!stockOrder) throw new Error('Choose an order in the selected shipping window.');

  const pending = pendingShipments(shipments,receipts);
  const first = pending.find(entry => entry.shipment.id === shipmentId);
  function remainingLines(shipment) {
    return shipment.lines.filter(line => line.remaining > 0 && line.unit.toLowerCase() === 'each')
      .map(({id,part,name,remaining}) => ({id,part,name,remaining}));
  }
  const firstLots = first?.lots || [];
  const primary = {id:shipmentId,supplier:original.supplier,availableOn:first?.shipment.availableOn || '',
    pending:Boolean(first),lines:first ? remainingLines(first.shipment) : []};
  const initial = projectDeliveryLots(physical,promises,windowName,firstLots);
  const order = initial.plan.orders.find(o => o.id === orderId);
  const result = {window:windowName,order:promiseOrderRef(order),total:stock.total,
    stockReady:stock.ready,stockCovered:stockOrder.ready,primary,primaryReady:initial.plan.ready,
    primaryCovered:order.ready,shortages:order.shortages,assumedExpiry:'2027-02-01',options:[]};
  if (order.ready) return result;

  const before = new Set(initial.plan.orders.filter(o => o.ready).map(o => o.id));
  // Covers all promises, including commitments outside the displayed date range.
  const heldShortages = promisedShortageLimits(initial.held);
  const candidates = [];
  for (const {shipment,lots} of pending) {
    if (shipment.id === shipmentId || shipment.availableOn > order.shipDate) continue;
    const combined = projectDeliveryLots(physical,promises,windowName,firstLots.concat(lots));
    if (!combined.plan.orders.some(o => o.id === orderId && o.ready)) continue;
    if (!preservesPromiseHolds(combined.held,heldShortages)) continue;
    const {gained,lost} = promiseChanges(combined.plan,before);
    candidates.push({shipment,lots,combinedReady:combined.plan.ready,gained,lost:lost.map(promiseOrderRef)});
  }
  candidates.sort((a,b) => a.lost.length-b.lost.length || b.combinedReady-a.combinedReady ||
    compareKeys(a.shipment.availableOn,b.shipment.availableOn) || compareKeys(a.shipment.supplier,b.shipment.supplier) ||
    compareKeys(a.shipment.id,b.shipment.id));
  result.options = candidates.slice(0,3).map(({shipment,lots,combinedReady,gained,lost}) => {
    const alone = planHeldStock({...physical,lots:physical.lots.concat(lots)},promises,windowName);
    return {id:shipment.id,supplier:shipment.supplier,availableOn:shipment.availableOn,lines:remainingLines(shipment),
      aloneReady:alone.ready,aloneCovered:alone.orders.some(o => o.id === orderId && o.ready),combinedReady,gained,lost};
  });
  return result;
}

function findDeliveryTargets(source,shipments,receipts,promises,windowName,shipmentId,additionalId,orderId) {
  if (!['week','extended'].includes(windowName) || shipmentId === additionalId ||
      [shipmentId,additionalId,orderId].some(id => typeof id !== 'string' || !id)) {
    throw new Error('Choose a shipping window, two different shipments and a store order.');
  }
  const pair = [shipmentId,additionalId];
  for (const id of pair) knownOfflineShipment(shipments,receipts,promises,id);
  const physical = receivingLotSource(source,receipts);
  const stock = planHeldStock(physical,promises,windowName);
  const store = stock.orders.find(o => o.id === orderId);
  if (!store) throw new Error('Choose an order in the selected shipping window.');

  const pending = pendingShipments(shipments,receipts);
  const lines = [], lots = [];
  for (const id of pair) {
    const entry = pending.find(e => e.shipment.id === id);
    if (!entry) continue;
    const {supplier,availableOn} = entry.shipment;
    for (const lot of entry.lots) {
      const item = entry.shipment.lines.find(l => l.id === lot.lineId);
      lines.push({shipmentId:id,supplier,availableOn,id:item.id,part:item.part,name:item.name,remaining:item.remaining});
      lots.push(lot);
    }
  }
  function replay(quantities) {
    const forecast = lots.map((lot,i) => ({...lot,qty:quantities[i]}));
    return projectDeliveryLots(physical,promises,windowName,forecast);
  }
  const fullAmounts = lots.map(lot => lot.qty);
  const full = replay(fullAmounts);
  const readyIds = new Set(full.plan.orders.filter(o => o.ready).map(o => o.id));
  const limits = promisedShortageLimits(full.held);
  function matchesFull(result) {
    return result.plan.orders.every(o => !readyIds.has(o.id) || o.ready) &&
      preservesPromiseHolds(result.held,limits);
  }

  // Capture projected use and dated component demand, counting saved lots once even outside this window.
  const used = new Map(), demand = new Map();
  function countPicks(shipDate,picks) {
    for (const pick of picks) {
      if (!demand.has(pick.part)) demand.set(pick.part,new Map());
      const dates = demand.get(pick.part);
      dates.set(shipDate,(dates.get(shipDate) || 0)+pick.qty);
      if (pick.simulated) used.set(pick.lineId,(used.get(pick.lineId) || 0)+pick.qty);
    }
  }
  for (const order of full.plan.orders) {
    if (order.ready && !full.held.has(order.id)) countPicks(order.shipDate,order.picks);
  }
  for (const state of full.held.values()) countPicks(state.shipDate,state.picks);
  let amounts = lots.map(lot => Math.min(lot.qty,Math.ceil(used.get(lot.lineId) || 0)));
  if (!matchesFull(replay(amounts))) amounts = [...fullAmounts];

  // Every covered order still needs its components. Count *all* alternative stock that
  // could serve the suffix of ship dates to safely skip impossible quantities.
  function lowerBound(i) {
    const dates = [...(demand.get(lots[i].part) || [])].sort(([a],[b]) => compareKeys(b,a));
    if (!dates.length) return 0;
    const latest = dates[0][0];
    const other = physical.lots.filter(lot => lot.part === lots[i].part && lot.qty > 0 &&
      (!lot.arrival || lot.arrival <= latest));
    for (let j=0; j<lots.length; j++) {
      if (j !== i && amounts[j] > 0 && lots[j].part === lots[i].part && lots[j].arrival <= latest) {
        other.push({...lots[j],qty:amounts[j]});
      }
    }
    let bound = 0, required = 0;
    for (const [date,quantity] of dates) {
      required += quantity;
      const cutoff = firstPickExpiry(date);
      const available = other.reduce((sum,lot) => sum + (lot.expiry >= cutoff ? lot.qty : 0), 0);
      bound = Math.max(bound,Math.ceil(required-available));
    }
    return bound;
  }
  // Complete-order counts can dip as a partial delivery changes allocations. Check
  // quantities in order and revisit other lines after a successful reduction.
  let changed;
  do {
    changed = false;
    for (let i=0; i<lots.length; i++) {
      const prior = amounts[i];
      for (let qty=lowerBound(i); qty<prior; qty++) {
        amounts[i] = qty;
        if (matchesFull(replay(amounts))) {
          changed = true;
          break;
        }
        amounts[i] = prior;
      }
    }
  } while (changed);
  const targetResult = replay(amounts);
  const target = targetResult.plan;
  const targetIds = new Set(target.orders.filter(o => o.ready).map(o => o.id));
  const targetLimits = promisedShortageLimits(targetResult.held);
  lines.forEach((line,i) => {
    line.required = amounts[i];
    line.oneLessReady = null;
    line.oneLessLost = [];
    line.oneLessAffectedPromises = [];
    if (!line.required) return;
    const oneLess = [...amounts];
    oneLess[i]--;
    const {plan,held} = replay(oneLess);
    line.oneLessReady = plan.ready;
    line.oneLessLost = plan.orders.filter(o => targetIds.has(o.id) && !o.ready).map(promiseOrderRef);
    line.oneLessAffectedPromises = worsenedPromiseRefs(promises,held,targetLimits);
  });
  return {window:windowName,order:promiseOrderRef(store),total:stock.total,
    stockReady:stock.ready,stockCovered:store.ready,fullReady:full.plan.ready,fullCovered:readyIds.has(orderId),
    targetReady:target.ready,targetCovered:target.orders.find(o=>o.id===orderId).ready,assumedExpiry:'2027-02-01',lines};
}

function nextPreviewLotId(source,receipts,promises,reservedId = '') {
  const ids = new Set(source.lots.map(lot => lot.id.toLowerCase()));
  for (const entry of receipts) ids.add(entry.lotId.toLowerCase());
  for (const promise of promises) {
    for (const pick of promise.picks) if (pick.lotId) ids.add(pick.lotId.toLowerCase());
  }
  ids.add(reservedId.toLowerCase());
  let i = 1;
  while (ids.has('preview-'+i)) i++;
  return 'PREVIEW-'+i;
}

function preparePalletPreview(source,shipments,receipts,promises,input) {
  const required = ['window','shipmentId','lineId','qty','receivedOn','expiry'];
  const context = ['primaryId','additionalId','orderId'];
  const allowed = new Set([...required,...context,'lotId']);
  if (!input || typeof input !== 'object' || Array.isArray(input) ||
      required.some(key => !Object.hasOwn(input,key)) || Object.keys(input).some(key => !allowed.has(key)) ||
      !['week','extended'].includes(input.window)) throw new Error('Enter the pallet details and a valid shipping window.');
  const checklist = context.some(key => Object.hasOwn(input,key));
  if (checklist && (context.some(key => typeof input[key] !== 'string' || !input[key]) ||
      ![input.primaryId,input.additionalId].includes(input.shipmentId))) {
    throw new Error('Choose a pallet from one of the two shipments on this checklist.');
  }
  const {window:windowName,shipmentId,lineId,qty,receivedOn,expiry} = input;
  let lotId = input.lotId;
  if (!Object.hasOwn(input,'lotId') || lotId === '') {
    lotId = nextPreviewLotId(source,receipts,promises);
  }
  const draft = {shipmentId,lineId,lotId,qty,receivedOn,expiry};
  const checked = confirmOfflineReceipt(source,shipments,receipts,draft,true);
  if (checked.duplicate) throw Object.assign(new Error('This lot has already been recorded.'),{status:409});

  const referenceExpiry = '2027-02-01';
  // Freeze the other targets before adding the offered pallet. Recomputing them
  // afterwards could offset an expiry loss using more units from another truck.
  const targets = checklist ? findDeliveryTargets(source,shipments,receipts,promises,windowName,
    input.primaryId,input.additionalId,input.orderId) : null;
  const otherLines = (targets?.lines || []).filter(line => line.required > 0 &&
    (line.shipmentId !== shipmentId || line.id !== lineId))
    .map(line => ({shipmentId:line.shipmentId,supplier:line.supplier,lineId:line.id,part:line.part,name:line.name,
      qty:line.required,availableOn:line.availableOn}));
  const otherLots = otherLines.map(line => ({id:'projected:'+line.lineId,shipmentId:line.shipmentId,lineId:line.lineId,
    part:line.part,qty:line.qty,expiry:referenceExpiry,arrival:line.availableOn,projected:true}));
  return {receipt:checked.receipt,referenceExpiry,targets,otherLines,otherLots};
}

function previewPalletExpiry(source,shipments,receipts,promises,input) {
  const {receipt,referenceExpiry,targets,otherLines,otherLots} = preparePalletPreview(source,shipments,receipts,promises,input);
  const {window:windowName,qty,receivedOn,expiry} = input;
  const checklist = Boolean(targets);
  const candidate = receivingLotSource(source,receipts.concat(receipt));
  const offered = projectDeliveryLots(candidate,promises,windowName,otherLots);
  const reference = expiry === referenceExpiry ? offered : projectDeliveryLots(
    receivingLotSource(source,receipts.concat({...receipt,expiry:referenceExpiry})),promises,windowName,otherLots);
  const before = new Set(reference.plan.orders.filter(o => o.ready).map(o => o.id));
  const changes = promiseChanges(offered.plan,before);
  return {window:windowName,mode:checklist?'checklist':'pallet',total:offered.plan.total,
    stockReady:targets?.stockReady ?? planWithPromises(source,receipts,promises,windowName).ready,
    afterReceiptReady:otherLots.length ? planHeldStock(candidate,promises,windowName).ready : offered.plan.ready,
    referenceReady:reference.plan.ready,offeredReady:offered.plan.ready,referenceExpiry,expiry,qty,receivedOn,
    order:targets?.order || null,referenceCovered:checklist ? before.has(input.orderId) : null,
    offeredCovered:checklist ? offered.plan.orders.some(o => o.id===input.orderId && o.ready) : null,
    lost:changes.lost.map(promiseOrderRef),gained:changes.gained,
    affectedPromises:worsenedPromiseRefs(promises,offered.held,promisedShortageLimits(reference.held)),otherLines};
}

function traceCounterofferPart(before,after,part,name,printedId,laterId,markOffers=true) {
  function unlinked(reason) {
    return {part,name,status:'unlinked',reason,steps:[]};
  }
  // A saved hold can move stock before dispatch, even for an order outside the window.
  for (const [id,state] of before.held) {
    const next = after.held.get(id);
    if (JSON.stringify(state.picks) !== JSON.stringify(next.picks) ||
        JSON.stringify(state.shortages) !== JSON.stringify(next.shortages)) return unlinked('savedHoldsChanged');
  }
  function pickSource(pick) {
    if (markOffers && pick.lotId === laterId) return 'laterOffer';
    if (markOffers && pick.lotId === printedId) return 'printedOffer';
    return pick.simulated ? 'checklist' : 'warehouse';
  }
  function snapshot(order) {
    const lots = new Map();
    for (const pick of order.picks) {
      if (pick.part !== part) continue;
      const prior = lots.get(pick.lotId);
      if (prior) prior.qty += pick.qty;
      else lots.set(pick.lotId,{lotId:pick.lotId,expiry:pick.expiry,qty:pick.qty,source:pickSource(pick)});
    }
    const shortages = order.shortages.reduce((sum,row)=>sum+(row.part === part ? row.qty : 0),0);
    return {ready:order.ready,picks:[...lots.values()],shortages};
  }
  function ticketPick(pick) {
    const {simulated,...fields} = pick;
    return {...fields,source:pickSource(pick)};
  }
  const steps = [];
  let carry = laterId, recovered = false;
  for (let i = 0; i < after.plan.orders.length; i++) {
    const prior = before.plan.orders[i], next = after.plan.orders[i];
    const first = snapshot(prior), second = snapshot(next);
    const priorQty = new Map(first.picks.map(p=>[p.lotId,p.qty]));
    const nextQty = new Map(second.picks.map(p=>[p.lotId,p.qty]));
    const gains = second.picks.filter(p=>p.qty > (priorQty.get(p.lotId) || 0));
    const freed = first.picks.filter(p=>p.qty > (nextQty.get(p.lotId) || 0));
    if (first.ready === second.ready && !gains.length && !freed.length) continue;
    if (recovered || !next.ready || gains.length !== 1 || gains[0].lotId !== carry ||
        gains[0].qty - (priorQty.get(carry) || 0) !== 1) return unlinked('noSinglePath');
    let releases = null;
    if (prior.ready) {
      if (freed.length !== 1 || freed[0].qty - (nextQty.get(freed[0].lotId) || 0) !== 1) return unlinked('noSinglePath');
      releases = {...freed[0],qty:1};
      carry = releases.lotId;
    } else {
      if (freed.length || prior.shortages.length !== 1 || first.shortages !== 1) return unlinked('noSinglePath');
      recovered = true;
    }
    steps.push({order:promiseOrderRef(next),before:first,after:second,takes:{...gains[0],qty:1},releases,
      ticket:{promised:Boolean(next.promised),lines:next.lines,picks:next.picks.map(ticketPick)}});
  }
  return recovered ? {part,name,status:'linked',reason:null,steps} : unlinked('noSinglePath');
}

function previewCounteroffer(source,shipments,receipts,promises,input) {
  const {laterExpiry,...draft} = input || {};
  const day = typeof laterExpiry === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(laterExpiry)
    ? new Date(laterExpiry+'T00:00:00Z') : null;
  if (!day || !Number.isFinite(day.getTime()) || day.toISOString().slice(0,10) !== laterExpiry ||
      laterExpiry.startsWith('0000') || typeof draft.expiry !== 'string' || laterExpiry <= draft.expiry) {
    throw new Error('Enter a second expiry later than the printed expiry.');
  }
  const {receipt,referenceExpiry,targets,otherLines,otherLots} = preparePalletPreview(source,shipments,receipts,promises,draft);
  const {window:windowName,qty,receivedOn,expiry} = draft;
  const laterLotId = nextPreviewLotId(source,receipts,promises,receipt.lotId);
  const stock = receivingLotSource(source,receipts);
  function project(parts) {
    return projectDeliveryLots(receivingLotSource(stock,parts),promises,windowName,otherLots);
  }
  const reference = project([{...receipt,expiry:referenceExpiry}]);
  const before = new Set(reference.plan.orders.filter(o => o.ready).map(o => o.id));
  const limits = promisedShortageLimits(reference.held);
  function trial(laterQty) {
    const parts = [], printedQty = qty-laterQty;
    if (printedQty) parts.push({...receipt,qty:printedQty});
    if (laterQty) parts.push({...receipt,qty:laterQty,lotId:laterLotId,expiry:laterExpiry});
    const projection = project(parts);
    const {plan,held} = projection;
    const {lost,gained} = promiseChanges(plan,before);
    const offer = {printedQty,laterQty,ready:plan.ready,lost:lost.map(promiseOrderRef),gained,
      affectedPromises:worsenedPromiseRefs(promises,held,limits)};
    return {offer,projection};
  }
  function preservesReference(result) {
    return !result.lost.length && !result.affectedPromises.length;
  }
  const first = trial(0), last = trial(qty);
  const printed = first.offer, allLater = last.offer;
  let split = preservesReference(printed) ? printed : null;
  let oneFewer = null, trace = null;
  if (!split) {
    // No allocation can use more of either lot than all orders and saved claims combined.
    // If both lots meet that bound, moving units between them cannot change any pick.
    let demand = 0;
    for (const order of reference.plan.orders) {
      if (reference.held.has(order.id)) continue;
      for (const line of order.lines) {
        for (const item of source.recipes[line.product]) if (item.part === receipt.part) demand += line.qty*item.qty;
      }
    }
    for (const promise of promises) {
      for (const pick of promise.picks) if (pick.part === receipt.part) demand += pick.qty;
    }
    const cap = Math.ceil(demand), intervals = [[1,Math.min(qty,cap)],[Math.max(cap+1,qty-cap+1),qty]];
    let previous = first;
    for (const [start,end] of intervals) {
      for (let laterQty=start; laterQty<=end; laterQty++) {
        const current = laterQty === qty ? last : trial(laterQty);
        if (preservesReference(current.offer)) {
          if (previous.offer.laterQty !== laterQty-1) previous = trial(laterQty-1);
          split = current.offer;
          oneFewer = previous.offer;
          trace = traceCounterofferPart(previous.projection,current.projection,receipt.part,
            source.names[receipt.part],receipt.lotId,laterLotId);
          break;
        }
        previous = current;
      }
      if (split) break;
    }
  }
  const savedOrders = promises.map(p => ({id:p.orderId,customer:p.customer,shipDate:p.shipDate}));
  const baselineLotIds = receipts.filter(r=>r.shipmentId === receipt.shipmentId && r.lineId === receipt.lineId)
    .map(r=>r.lotId).sort();
  return {window:windowName,mode:targets?'checklist':'pallet',total:reference.plan.total,
    stockReady:targets?.stockReady ?? planHeldStock(stock,promises,windowName).ready,
    referenceReady:reference.plan.ready,referenceExpiry,qty,receivedOn,expiry,laterExpiry,
    order:targets?.order || null,otherLines,savedOrders,baselineLotIds,status:!split ? 'unavailable' : split.laterQty ? 'possible' : 'alreadyCovered',
    printed,split,oneFewer,allLater,trace};
}
