// A new attempt always starts from the four receipts in the challenge.
(() => {
  const replacementLabels = [
    {lotId:'GO-REPLACEMENT-JAN11',expiry:'2027-01-11'},
    {lotId:'GO-REPLACEMENT-JAN12',expiry:'2027-01-12'}
  ];
  const correctiveLabel = {lotId:'GO-CORRECTION-JAN12',expiry:'2027-01-12'};
  const laterOfferLabels = [correctiveLabel,{lotId:'GO-CORRECTION-JAN13',expiry:'2027-01-13'}];
  const laterTruck = '2026-12-22';
  const evergreenPickupIds = ['43e61343-38eb-4295-8bc8-62b2f82bbb4a','2bd26664-35ec-440a-9db9-e65e31628121'];
  const correctionArrivals = ['2026-12-21','2026-12-22'];
  const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  function rematchInput(prediction,scenario,damageCount) {
    if (typeof prediction !== 'boolean') throw new Error('Choose a prediction for the rematch.');
    if (scenario === undefined && damageCount === undefined) return {prediction};
    if (scenario !== 'damaged-pack') throw new Error('Choose a valid rematch.');
    if (damageCount === undefined) return {prediction,scenario};
    if (damageCount !== 1 && damageCount !== 2) throw new Error('Set aside one or two damaged packs.');
    return {prediction,scenario,damageCount};
  }
  function supplierCallInput(arrivalDate,replacementExpiry) {
    if (arrivalDate !== '2026-12-20' && arrivalDate !== '2026-12-21')
      throw new Error('Choose December 20 or December 21 for the replacement delivery.');
    const offer = {scenario:'supplier-call',arrivalDate};
    if (replacementExpiry === undefined) return offer;
    if (arrivalDate !== '2026-12-21' || !replacementLabels.some(label => label.expiry === replacementExpiry))
      throw new Error('Choose a January 11 or January 12 expiry for the December 21 truck.');
    return {...offer,replacementExpiry};
  }
  function counterofferInput(input,offline=false) {
    if (!input || !['save','read','scan','deadline','later-offer','resolve'].includes(input.action))
      throw new Error('Choose a counteroffer receiving action.');
    const fields = ['action','attemptId'];
    const linked = ['deadline','later-offer','resolve'].includes(input.action);
    if (input.action === 'scan') fields.push('lotId');
    if (linked) fields.push('receiptId');
    if (input.action === 'later-offer') fields.push('expiry');
    if (input.action === 'resolve') fields.push('arrivalDate');
    if (Object.keys(input).length !== fields.length || !fields.every(field => Object.hasOwn(input,field)))
      throw new Error('Use the saved counteroffer and the label on the carton.');
    if (typeof input.attemptId !== 'string' || input.attemptId.length !== 36 || !uuidPattern.test(input.attemptId))
      throw new Error('Use a valid rehearsal ID.');
    if (input.action === 'scan' && !replacementLabels.some(label => label.lotId === input.lotId))
      throw new Error('Scan one of the two Golden Oven replacement labels.');
    if (linked) {
      const validLink = offline ? input.receiptId === 'OFFLINE-'+input.attemptId :
        typeof input.receiptId === 'string' && input.receiptId.length === 36 && uuidPattern.test(input.receiptId);
      if (!validLink) throw new Error('Open the missed receipt for this carton.');
      if (input.action === 'resolve' && !correctionArrivals.includes(input.arrivalDate))
        throw new Error('Choose the December 21 or December 22 arrival.');
      if (input.action === 'later-offer' && !laterOfferLabels.some(label => label.expiry === input.expiry))
        throw new Error('Choose the January 12 or January 13 label for the December 22 truck.');
    }
    return input;
  }
  const fixture = document.getElementById('main-street-case');
  if (fixture) {
    const {source, shipments, agreement, promises, receipts, packChoices} = JSON.parse(fixture.textContent);
    function linkedMainStreetTrace(before,after,addedLot) {
      const trace = traceCounterofferPart(before,after,agreement.part,agreement.name,null,addedLot,false);
      return trace.status === 'linked' && trace.steps.at(-1)?.order.id === agreement.order.id ? trace : null;
    }
    function compactTrace(trace) {
      const lot = pick => pick && {lotId:pick.lotId,expiry:pick.expiry,qty:pick.qty};
      return trace.steps.map(({order,takes,releases}) => ({order,takes:lot(takes),releases:lot(releases)}));
    }
    function traceWinningPack(confirmed) {
      const [first, second] = packChoices;
      if (!confirmed?.recovery.orderRecovered || !Object.keys(second).every(k=>confirmed[k] === second[k])) return null;
      const earlier = confirmRecoveryReceipt(source, shipments, receipts, promises, agreement, first).receipt;
      if (earlier.recovery.orderRecovered) return null;
      const [before, after] = [earlier, confirmed].map(pack =>
        projectDeliveryLots(receivingLotSource(source, [...receipts, pack]), promises, agreement.window, []));
      return linkedMainStreetTrace(before,after,second.lotId);
    }
    function evaluate(input) {
      const confirmed = input === undefined ? null :
        confirmRecoveryReceipt(source, shipments, receipts, promises, agreement, input).receipt;
      const ledger = confirmed ? [...receipts, confirmed] : receipts;
      return {
        verification: verifySupplierAgreement(source, ledger, promises, agreement),
        recovery: findAgreementRecovery(source, shipments, ledger, promises, agreement),
        confirmed, packChoices, packTrace:traceWinningPack(confirmed)
      };
    }
    function findRecoveryDeadline(baseline, missed, project) {
      const mainTicket = board => board.plan.orders.find(order => order.id === agreement.order.id);
      let latestArrival = agreement.order.shipDate;
      if (mainTicket(baseline).ready || latestArrival < missed.receivedOn) return null;
      const qty = packChoices[0].qty;
      const lotId = correctiveLabel.lotId;
      const dayAfter = (date, offset) => new Date(Date.parse(date) + offset * 86400000).toISOString().slice(0,10);
      const trials = new Map();
      function trial(arrivalDate,expiry) {
        const key = arrivalDate+'/'+expiry;
        if (!trials.has(key)) trials.set(key,project({qty,lotId,receivedOn:arrivalDate,expiry}));
        return trials.get(key);
      }
      const coversOrders = board => mainTicket(board).ready && board.plan.ready === board.plan.total;
      const expiries = [...new Set(packChoices.map(pack => pack.expiry))].sort();
      const minimumExpiry = expiries.find(expiry => coversOrders(trial(missed.receivedOn,expiry)));
      if (!minimumExpiry) return null;
      while (latestArrival > missed.receivedOn && !coversOrders(trial(latestArrival,minimumExpiry))) {
        latestArrival = dayAfter(latestArrival,-1);
      }
      const onTime = trial(latestArrival,minimumExpiry);
      const trace = linkedMainStreetTrace(baseline,onTime,lotId);
      if (!trace) return null;
      const backwardTrace = compactTrace(trace).reverse();
      function evidence(board,arrivalDate,expiry,packs) {
        return {arrivalDate,expiry,qty:packs,ready:board.plan.ready,total:board.plan.total,mainStreetReady:mainTicket(board).ready};
      }
      const earlierExpiry = dayAfter(minimumExpiry,-1);
      const laterArrival = dayAfter(latestArrival,1);
      return {qty,minimumExpiry,latestArrival,backwardTrace,
        minimumDays:(Date.parse(firstPickExpiry(latestArrival))-Date.parse(latestArrival))/86400000,
        tests:{withoutPack:evidence(baseline,null,null,0),
          earlierExpiry:evidence(trial(latestArrival,earlierExpiry),latestArrival,earlierExpiry,qty),
          laterArrival:evidence(trial(laterArrival,minimumExpiry),laterArrival,minimumExpiry,qty),
          onTime:evidence(onTime,latestArrival,minimumExpiry,qty)}};
    }
    function evaluateRematch({prediction,scenario,arrivalDate,replacementExpiry,damageCount=scenario === 'supplier-call' ? 2 : 1},
      {correction,findDeadline=false,laterExpiry}={}) {
      const lakeviewId = '95043434-89e2-4c7c-8ab4-4c76c5d72501';
      const originalOrder = source.orders.find(o => o.id === lakeviewId);
      const earlierDate = '2026-12-20';
      const rescheduled = {...source, orders:source.orders.map(o =>
        o.id === lakeviewId ? {...o, committed:earlierDate} : o)};
      const pack = confirmOfflineReceipt(source, shipments, receipts, packChoices[0]).receipt;
      function cookiePicks(order) {
        return {ready:order.ready,
          shortQty:order.shortages.filter(s => s.part === pack.part).reduce((sum,s) => sum+s.qty,0),
          picks:order.picks.filter(p => p.part === pack.part).map(({lotId,qty,expiry}) => ({lotId,qty,expiry}))};
      }
      function ticket(order) {
        return {...promiseOrderRef(order),...cookiePicks(order)};
      }
      function allocate(schedule,ledger) {
        return projectDeliveryLots(receivingLotSource(schedule,ledger),promises,agreement.window,[]);
      }
      function supplierSplit(ledger) {
        const comparison = verifySupplierAgreement(rescheduled,ledger,promises,agreement);
        return {agreedPrinted:agreement.printedQty,agreedLater:agreement.laterQty,
          receivedPrinted:comparison.printedQty,receivedLater:comparison.laterQty};
      }
      function summarize({plan:board},lot=pack) {
        const recipient = board.orders.find(o => o.picks.some(p => p.lotId === lot.lotId));
        return {ready:board.ready, total:board.total,
          lakeview:ticket(board.orders.find(o => o.id === lakeviewId)),
          mainStreet:ticket(board.orders.find(o => o.id === agreement.order.id)),
          packRecipient:recipient ? promiseOrderRef(recipient) : null};
      }
      function withDamage(lot,count) {
        return receipts.map(row => row === lot ? {...lot,onHand:(lot.onHand ?? lot.qty)-count} : row);
      }
      let usableReceipts=receipts;
      let damagedLot;
      let damage;
      if (scenario === 'damaged-pack' || scenario === 'supplier-call') {
        damagedLot=receipts.find(r => r.lotId === 'COCOA-JAN11');
        if (!damagedLot || (damagedLot.onHand ?? damagedLot.qty)<damageCount)
          throw new Error('Too few January 11 packs are available to set aside.');
        usableReceipts=withDamage(damagedLot,damageCount);
        damage={lotId:damagedLot.lotId,expiry:damagedLot.expiry,receivedQty:damagedLot.qty,
          unavailableQty:damageCount,availableQty:(damagedLot.onHand ?? damagedLot.qty)-damageCount};
      }
      const withBackup = [...usableReceipts,pack];
      const after = allocate(rescheduled,withBackup);
      const withPack = summarize(after);
      const daysBetween = (start,end) => (Date.parse(end)-Date.parse(start))/86400000;
      if (scenario === 'supplier-call') {
        const labelOnCarton = replacementLabels.find(label => label.expiry === (replacementExpiry ?? pack.expiry));
        const input = {...packChoices[0],...labelOnCarton,receivedOn:arrivalDate};
        const extra = confirmOfflineReceipt(source,shipments,withBackup,input).receipt;
        const ledger = [...withBackup,extra];
        const originalScan = allocate(rescheduled,ledger);
        const outcome = summarize(originalScan,extra);
        const label = ({lotId,qty,expiry,receivedOn}) => ({lotId,qty,expiry,receivedOn});
        const report = {originalBackup:label(pack),replacement:label(extra),baseline:withPack,outcome,damage,supplier:supplierSplit(ledger),
          shelfLifeDays:daysBetween(extra.receivedOn,extra.expiry),minimumDays:daysBetween(arrivalDate,firstPickExpiry(arrivalDate))};
        function projectCarton(terms) {
          const carton = confirmOfflineReceipt(source,shipments,ledger,{...packChoices[0],...terms}).receipt;
          return allocate(rescheduled,[...ledger,carton]);
        }
        if (findDeadline) report.deadline = findRecoveryDeadline(originalScan,extra,projectCarton);
        if (laterExpiry) {
          const offer = laterOfferLabels.find(label => label.expiry === laterExpiry);
          const carton = {...offer,qty:1,receivedOn:laterTruck};
          const projected = projectCarton(carton);
          const evergreenTickets = evergreenPickupIds.map(id => ticket(projected.plan.orders.find(order => order.id === id)));
          const trace = linkedMainStreetTrace(originalScan,projected,offer.lotId);
          report.laterOffer = {...offer,qty:carton.qty,arrivalDate:laterTruck,minimumDays:report.minimumDays,
            shelfLifeDays:daysBetween(laterTruck,offer.expiry),evergreenTickets,outcome:summarize(projected,carton),
            trace:trace ? compactTrace(trace) : []};
        }
        if (correction) {
          const corrected = projectCarton(label(correction));
          const evergreen = ticket(corrected.plan.orders.find(order => order.id === evergreenPickupIds[0]));
          report.resolution = {receipt:{...correction},evergreen,inTime:correction.receivedOn <= evergreen.shipDate,
            outcome:summarize(corrected,correction)};
        }
        return report;
      }
      const before = allocate(rescheduled,usableReceipts);
      const withoutPack = summarize(before);
      const packSavedOrder = !withoutPack.mainStreet.ready && withPack.mainStreet.ready;
      const report = {prediction,correct:prediction === packSavedOrder,packSavedOrder,
        pack:{lotId:pack.lotId,expiry:pack.expiry},withPack,supplier:supplierSplit(withBackup)};
      if (damage) {
        const rescueTrace = packSavedOrder ? linkedMainStreetTrace(before,after,pack.lotId) : null;
        if (damageCount === 2) {
          const onePackDamaged=allocate(rescheduled,[...withDamage(damagedLot,1),pack]);
          const earlierTickets=new Map(onePackDamaged.plan.orders.map(order => [order.id,cookiePicks(order)]));
          const changedTickets=[];
          for (const order of after.plan.orders) {
            const oneDamaged=earlierTickets.get(order.id);
            const twoDamaged=cookiePicks(order);
            if (oneDamaged.shortQty!==twoDamaged.shortQty ||
                JSON.stringify(oneDamaged.picks)!==JSON.stringify(twoDamaged.picks)) {
              changedTickets.push({order:promiseOrderRef(order),oneDamaged,twoDamaged});
            }
          }
          report.damageComparison={oneDamagedWithPack:summarize(onePackDamaged),changedTickets};
        }
        return {...report,scenario,damage,intact:summarize(allocate(rescheduled,receipts)),withoutPack,rescueTrace};
      }
      return {...report, original:summarize(allocate(source,withBackup)), dateOnly:withoutPack,
        minimumDays:daysBetween(earlierDate,firstPickExpiry(earlierDate)),
        originalDays:daysBetween(originalOrder.committed,pack.expiry), rematchDays:daysBetween(earlierDate,pack.expiry),
      };
    }
    function checkDispatch(lotId) {
      const {rescueTrace} = evaluateRematch({prediction:true,scenario:'damaged-pack'});
      if (!rescueTrace) throw new Error('The damaged-pack handoff has no linked pick tickets.');
      const first = rescueTrace.steps[0], last = rescueTrace.steps.at(-1);
      const match = [first,last].find(step => step.takes.lotId === lotId);
      if (!match) throw new Error('Choose one of the two dispatch labels.');
      return {accepted:match.order.id === last.order.id, lot:{lotId,expiry:match.takes.expiry},
        assignedOrder:match.order, targetOrder:last.order};
    }
    const receivingAttempts = new Map();
    function counterofferReceiving(input) {
      const {attemptId,action,lotId,arrivalDate,receiptId,expiry} = counterofferInput(input,true);
      const key = 'golden-oven-receiving:'+attemptId;
      let saved = receivingAttempts.get(key);
      if (!saved) {
        let stored;
        try { stored = window.sessionStorage?.getItem(key); } catch { /* File previews can disable storage. */ }
        if (stored) saved = JSON.parse(stored);
      }
      if (!saved && action !== 'save') throw new Error('Save the Golden Oven counteroffer before checking a carton.');
      const commitment = saved?.commitment ?? {supplier:'Golden Oven Bakery',arrivalDate:'2026-12-21',
        minimumExpiry:'2027-01-12',qty:1};
      let receipt = saved?.receipt ?? null;
      let correction = saved?.correction ?? null;
      if (action === 'scan') {
        if (receipt && receipt.lotId !== lotId) throw new Error('This receiving attempt already has a different carton.');
        if (!receipt) {
          const label = replacementLabels.find(candidate => candidate.lotId === lotId);
          receipt = {id:'OFFLINE-'+attemptId,...label,qty:1,receivedOn:'2026-12-21'};
        }
      }
      let status = 'awaiting';
      let allocation = null, resolution, deadline, laterOffer;
      if (receipt) {
        const matched = receipt.receivedOn === commitment.arrivalDate && receipt.qty === commitment.qty &&
          receipt.expiry >= commitment.minimumExpiry;
        status = matched ? 'matched' : 'missed';
      }
      const preview = action === 'deadline' || action === 'later-offer';
      if (action === 'resolve' || preview) {
        if (status !== 'missed' || receipt.id !== receiptId) throw new Error('Open the missed receipt for this carton.');
      }
      if (preview && correction) throw new Error('This receipt already has a recorded replacement.');
      if (action === 'resolve') {
        if (correction && correction.receivedOn !== arrivalDate) throw new Error('The corrective arrival is already recorded.');
        if (!correction) correction = {id:'OFFLINE-CORRECTION-'+attemptId,originalReceiptId:receipt.id,
          ...correctiveLabel,qty:1,receivedOn:arrivalDate};
      }
      if (receipt) {
        ({resolution,deadline,laterOffer,...allocation} = evaluateRematch(supplierCallInput(receipt.receivedOn,receipt.expiry),
          {correction,findDeadline:action === 'deadline',laterExpiry:action === 'later-offer' ? expiry : undefined}));
      }
      if (!saved || receipt !== saved.receipt || correction !== (saved.correction ?? null)) {
        saved = {commitment,receipt,correction};
        try { window.sessionStorage?.setItem(key,JSON.stringify(saved)); } catch { /* Keep the receipt in this page. */ }
      }
      receivingAttempts.set(key,saved);
      const result = {attemptId,commitment:{...commitment},status,receipt:receipt ? {...receipt} : null,allocation};
      if (action === 'deadline') result.deadline = deadline;
      if (action === 'later-offer') result.laterOffer = laterOffer;
      if (resolution) result.resolution = resolution;
      return result;
    }
    const departures = new Map();
    function departureManifest(input) {
      const {attemptId,lotId,lineNumber} = input;
      if (typeof attemptId!=='string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(attemptId) ||
          Object.keys(input).some(key => !['attemptId','lotId','lineNumber'].includes(key)))
        throw new Error('Open the departure manifest for this attempt.');
      const dispatch = checkDispatch(lotId);
      if (!dispatch.accepted) throw new Error('Use the label accepted for Main Street.');
      const order = dispatch.targetOrder;
      const orderLines = source.orders.find(o => o.id === order.id).lines;
      const departure = departures.get(attemptId) || {recorded:new Set(), signatures:new Map()};
      const {recorded} = departure;
      if ('lineNumber' in input) {
        if (!orderLines.some(line => line.lineNumber === lineNumber)) throw new Error('Choose a line on this manifest.');
        recorded.add(lineNumber);
        departures.set(attemptId,departure);
      }
      const lines = orderLines.map(({lineNumber,product,qty}) =>
        ({lineNumber,product,name:source.names[product],qty,shippedQty:recorded.has(lineNumber)?qty:0}));
      const shippedQty = lines.reduce((sum,line) => sum+line.shippedQty,0);
      const orderedQty = lines.reduce((sum,line) => sum+line.qty,0);
      const manifest = {attemptId,order,lotId,shipmentId:shippedQty?'OFFLINE-'+attemptId:null,
        status:!shippedQty?'ready':shippedQty===orderedQty?'shipped':'partial',shippedQty,orderedQty,lines};
      departure.manifest = manifest;
      return manifest;
    }
    function deliveryProof(input) {
      const {attemptId, shipmentId, lineNumber, signedBy} = input;
      const signing = 'lineNumber' in input || 'signedBy' in input;
      const fields = signing ? ['attemptId','shipmentId','lineNumber','signedBy'] : ['attemptId','shipmentId'];
      if (Object.keys(input).length !== fields.length || !fields.every(key => key in input))
        throw new Error('Open the shipment, then sign for one manifest line.');
      const departure = departures.get(attemptId);
      const manifest = departure?.manifest;
      if (!manifest || manifest.shipmentId !== shipmentId || manifest.status !== 'shipped')
        throw new Error('Open a completed shipment from this attempt.');
      const {signatures} = departure;
      if (signing) {
        const name = typeof signedBy === 'string' ? signedBy.trim() : '';
        if (!name || [...name].length > 80 || /[\p{C}\p{Z}]/u.test(name.replaceAll(' ','')))
          throw new Error('Enter a receiver name or initials of up to 80 characters.');
        if (!manifest.lines.some(line => line.lineNumber === lineNumber))
          throw new Error('Choose a line on this shipment.');
        const previous = signatures.get(lineNumber);
        if (previous && previous.signedBy !== name) throw new Error('A receiver has already signed for this basket.');
        if (!previous) signatures.set(lineNumber,{signedBy:name,signedAt:new Date().toISOString()});
      }
      const lines = manifest.lines.map(({lineNumber,product,name,qty}) =>
        ({lineNumber,product,name,qty,...(signatures.get(lineNumber) || {signedBy:null,signedAt:null})}));
      const missingLines = lines.filter(line => !line.signedBy).map(line => line.lineNumber);
      return {attemptId,shipmentId,order:manifest.order,
        status:!missingLines.length?'delivered':signatures.size?'partial':'awaiting',
        signedQty:lines.reduce((sum,line) => sum+(line.signedBy?line.qty:0),0),totalQty:manifest.shippedQty,
        lines,missingLines};
    }
    function caseSummary(input) {
      if (Object.keys(input).length !== 2 || !('attemptId' in input) || !('shipmentId' in input))
        throw new Error('Open the case from its shipment ID.');
      const delivery = deliveryProof(input);
      if (delivery.status !== 'delivered') throw new Error('Sign for both baskets before closing this case.');
      const original = verifySupplierAgreement(source,receipts,promises,agreement);
      return {delivery,supplier:{supplier:agreement.supplier,agreementId:agreement.id,shipmentId:agreement.shipmentId,
        status:original.status,expiry:agreement.expiry,laterExpiry:agreement.laterExpiry,
        agreedPrinted:agreement.printedQty,agreedLater:agreement.laterQty,receivedPrinted:original.printedQty,
        receivedLater:original.laterQty,laterShort:original.laterShort}};
    }
    window.mainStreetChallenge = {mode:'offline', load:async () => evaluate(), receive:async input => evaluate(input),
      rematch:async (prediction,scenario,damageCount) => evaluateRematch(rematchInput(prediction,scenario,damageCount)),
      supplierCall:async (arrivalDate,replacementExpiry) => evaluateRematch(supplierCallInput(arrivalDate,replacementExpiry)),
      counterofferReceiving:async input => counterofferReceiving(input),
      dispatch:async lotId => checkDispatch(lotId), departure:async input => departureManifest(input),
      delivery:async input => deliveryProof(input), caseSummary:async input => caseSummary(input)};
    return;
  }

  async function request(input,path='',headers={}) {
    const options = {cache:'no-store'};
    if (input !== undefined) {
      options.method = 'POST';
      options.headers = {'Content-Type':'application/json',...headers};
      options.body = JSON.stringify(input);
    }
    const response = await fetch('/csp/holiday/challenge/main-street'+path, options);
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.message || 'The warehouse could not open this challenge. Please try again.');
    }
    return response.json();
  }
  window.mainStreetChallenge = {mode:'iris', load:() => request(), receive:input => request(input),
    rematch:async (prediction,scenario,damageCount) => request(rematchInput(prediction,scenario,damageCount),'/rematch'),
    supplierCall:async (arrivalDate,replacementExpiry) => request(supplierCallInput(arrivalDate,replacementExpiry),'/rematch'),
    counterofferReceiving:async input => request(counterofferInput(input),'/receiving/counteroffer',{'X-Holiday-Receiving':'1'}),
    dispatch:lotId => request({lotId},'/dispatch'),
    departure:input => request(input,'/departure/manifest',{'X-Holiday-Departure':'1'}),
    delivery:input => request(input,'/departure/delivery',{'X-Holiday-Departure':'1'}),
    caseSummary:input => request(input,'/departure/case-summary',{'X-Holiday-Departure':'1'})};
})();
