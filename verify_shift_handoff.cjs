// Run with optional Playwright, a compatible Chromium, and pdfjs-dist installed.
// node verify_shift_handoff.cjs <challenge URL or HTML file> <PDF output directory>
// Set CHROME_PATH to use an existing Chromium executable.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

const tickets = [
  ['Hilltop General Store', 20, 'c9929157'],
  ['Evergreen Grocers', 21, '43e61343'],
  ['Northpoint Foods', 23, 'e7ffbddd'],
  ['Evergreen Grocers', 27, '5575a133'],
  ['Main Street Market', 28, 'fc4c3b97'],
];

function checkTickets(rows) {
  assert.equal(rows.length, tickets.length);
  for (const [i, [store, day, id]] of tickets.entries()) {
    const row = rows[i].toLowerCase();
    assert.ok(row.includes(store.toLowerCase()), `Missing store on ticket ${i + 1}`);
    assert.ok(row.includes(id), `Missing order ID on ticket ${i + 1}`);
    assert.match(row, new RegExp(`dec(?:ember)?\\.?\\s+${day}\\b`, 'i'));
  }
}

async function singlePageText(pdfjs, bytes, format) {
  const pdf = await pdfjs.getDocument({data: Uint8Array.from(bytes), useSystemFonts: true}).promise;
  try {
    assert.equal(pdf.numPages, 1, `Expected one printed ${format} page`);
    const page = await pdf.getPage(1);
    const {width, height} = page.getViewport({scale: 1});
    const [w, h] = format === 'Letter' ? [612, 792] : [595.28, 841.89];
    assert.ok(Math.abs(width - w) < 2 && Math.abs(height - h) < 2, `Unexpected ${format} page dimensions`);
    return (await page.getTextContent()).items.map(item => item.str).join(' ').replace(/\s+/g, ' ');
  } finally {
    await pdf.destroy();
  }
}

async function checkPDF(pdfjs, bytes, format) {
  const text = await singlePageText(pdfjs, bytes, format);
  for (const [store, , id] of tickets) {
    assert.ok(text.includes(store), `${format} missing ${store}`);
    assert.ok(text.toLowerCase().includes(id), `${format} missing ${id}`);
  }
  assert.match(text, /Cocoa Ridge/i);
  assert.match(text, /COCOA-JAN11/i);
  assert.match(text, /GO-JAN11/i);
  assert.match(text, /ready to ship/i);
  assert.match(text, /no outbound shipment recorded/i);
  assert.match(text, /200 of 200/);
  assert.match(text, /packs short:\s*1 to 0/i);
  assert.doesNotMatch(text, /Check my prediction|Try the rematch again|Trace the rescue/i);
}

async function checkDispatch(page, live) {
  await page.getByRole('button', {name: 'Check at dispatch', exact: true}).click();
  const form = page.locator('#dispatch-form');
  const labels = form.getByRole('radio');
  assert.equal(await labels.count(), 2);
  assert.equal(await form.locator(':checked').count(), 0);
  const lastPick = await page.locator('#handoff-tickets tr:last-child td').first().locator('.lot-ref').textContent();
  const choices = [
    {lotId: 'GO-JAN11', accepted: false, owner: 'Hilltop General Store', day: '2026-12-20'},
    {lotId: lastPick, accepted: true, owner: 'Main Street Market', day: '2026-12-28'},
  ];
  for (const {lotId, accepted, owner, day} of choices) {
    await form.locator(`input[value="${lotId}"]`).check();
    const response = live ? page.waitForResponse(r =>
      r.url().endsWith('/challenge/main-street/dispatch') && r.request().method() === 'POST') : null;
    await page.locator('#dispatch-submit').click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      assert.deepEqual(reply.request().postDataJSON(), {lotId});
      const verdict = await reply.json();
      assert.equal(verdict.accepted, accepted);
      assert.equal(verdict.assignedOrder.shipDate, day);
      assert.equal(verdict.assignedOrder.customer, owner);
    }
    const verdict = page.locator(`#dispatch-verdict[data-accepted="${accepted}"]`);
    await verdict.waitFor();
    const result = (await verdict.innerText()) + ' ' + (await page.locator('#dispatch-detail').innerText());
    assert.ok(result.includes(owner), `Missing ticket owner for ${lotId}`);
    assert.equal(await page.locator('#departure-open').isVisible(), accepted);
  }
}

async function checkDeparture(page, live) {
  const manifest = page.locator('#departure-manifest');
  const state = page.locator('#departure-state');
  const record = page.locator('#departure-record');
  await page.getByRole('button', {name: 'Confirm truck departure', exact: true}).click();
  await manifest.waitFor();
  await state.filter({hasText: /ready to ship/i}).waitFor();
  assert.equal(await manifest.locator('#departure-lines tr').count(), 2);
  let shipmentId;
  for (const [index, lineNumber] of [10, 20].entries()) {
    const expected = index === 0 ? 'partial' : 'shipped';
    const label = index === 0 ? /partially shipped/i : /^shipped\b/i;
    const row = manifest.locator(`tr[data-line-number="${lineNumber}"]`);
    const response = live ? page.waitForResponse(r => r.url().endsWith('/departure/manifest') &&
      r.request().method() === 'POST' && r.request().postDataJSON()?.lineNumber === lineNumber) : null;
    await row.getByRole('button').click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      const outbound = await reply.json();
      assert.equal(outbound.status, expected);
      assert.equal(outbound.orderedQty, 2);
      assert.equal(outbound.shippedQty, index + 1);
      if (index === 0) shipmentId = outbound.shipmentId;
      assert.ok(shipmentId && outbound.shipmentId === shipmentId);
    }
    await state.filter({hasText: label}).waitFor();
    assert.equal(await page.locator('#delivery-open').isVisible(), expected === 'shipped');
    if (live) assert.ok((await record.innerText()).includes(shipmentId));
    await page.emulateMedia({media: 'print'});
    assert.match(await page.locator('#handoff-state').innerText(), label);
    assert.doesNotMatch(await page.locator('#handoff-dispatch').innerText(), /no outbound/i);
    await page.emulateMedia({media: 'screen'});
  }
  console.log(`${live ? 'Live IRIS' : 'Standalone'} departure UI: 1 of 2 partially shipped, 2 of 2 shipped. The printed handoff followed both changes.` +
    (live ? ` Outbound shipment ${shipmentId}.` : ''));
}

async function checkDelivery(page, live) {
  const shipment = page.locator('#delivery-shipment');
  const shipmentId = (await shipment.innerText()).trim();
  await shipment.click();
  const proof = page.locator('#delivery-proof');
  const state = proof.locator('#delivery-state');
  const missing = proof.locator('#delivery-missing');
  const receiver = proof.locator('#delivery-signer');
  const toggle = page.getByRole('button', {name: 'Verify delivery at Main Street', exact: true});
  await state.filter({hasText: /awaiting delivery/i}).waitFor();
  assert.equal(await page.locator('#case-open').isVisible(), false);
  assert.ok(shipmentId && (await proof.locator('#delivery-id').innerText()).includes(shipmentId));
  const chocolate = 'Chocolate Deluxe Basket';
  const gingerbread = 'Gingerbread House Kit Basket';
  for (const name of [chocolate, gingerbread]) assert.ok((await missing.innerText()).includes(name));

  for (const [index, number] of [20, 10].entries()) {
    const signer = index === 0 ? 'Morgan' : 'Jamie';
    await receiver.fill(signer);
    const row = proof.locator(`#delivery-lines tr[data-line-number="${number}"]`);
    const response = live ? page.waitForResponse(r => r.url().endsWith('/departure/delivery') &&
      r.request().method() === 'POST' && r.request().postDataJSON()?.lineNumber === number) : null;
    await row.getByRole('button').click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      const receipt = await reply.json();
      const line = receipt.lines.find(line => line.lineNumber === number);
      assert.equal(receipt.shipmentId, shipmentId);
      assert.equal(receipt.signedQty, index + 1);
      assert.equal(receipt.totalQty, 2);
      assert.equal(receipt.status, index === 0 ? 'partial' : 'delivered');
      assert.deepEqual(receipt.missingLines, index === 0 ? [10] : []);
      assert.equal(line.signedBy, signer);
      assert.ok(Number.isFinite(Date.parse(line.signedAt)));
    }
    const status = index === 0 ? /partially delivered/i : /^delivered\b/i;
    await state.filter({hasText: status}).waitFor();
    assert.equal(await page.locator('#case-open').isVisible(), index === 1);
    assert.ok((await row.innerText()).includes(signer));
    const remaining = await missing.innerText();
    assert.equal(remaining.includes(chocolate), index === 0);
    assert.equal(remaining.includes(gingerbread), false);
    if (index === 0) assert.match(remaining, /\b10\b/);
    await page.emulateMedia({media: 'print'});
    assert.match(await page.locator('#handoff-state').innerText(), /^shipped\b/i);
    assert.match(await page.locator('#handoff-delivery').innerText(), /deliver/i);
    await page.emulateMedia({media: 'screen'});
  }
  await toggle.click();
  await proof.waitFor({state: 'hidden'});
  await toggle.click();
  await state.filter({hasText: /^delivered\b/i}).waitFor();
  assert.equal(await proof.locator('#delivery-lines tr').count(), 2);
  assert.ok((await proof.innerText()).includes('Morgan'));
  assert.ok((await proof.innerText()).includes('Jamie'));
  console.log(`${live ? 'Live IRIS' : 'Standalone'} delivery UI verified shipment ${shipmentId}: signed line 20, named line 10 missing, signed line 10, and reopened both signed receipts.`);
  return shipmentId;
}

async function checkCaseSummary(page, live, shipmentId, pdfjs, output) {
  const open = page.getByRole('button', {name: 'Close the case', exact: true});
  const summary = page.locator('#case-summary');
  const reply = live ? page.waitForResponse(r =>
    r.url().endsWith('/departure/case-summary') && r.request().method() === 'POST') : null;
  await open.click();
  if (reply) {
    const response = await reply;
    assert.equal(response.status(), 200);
    const payload = await response.json();
    assert.equal(payload.delivery.shipmentId, shipmentId);
    assert.equal(payload.delivery.status, 'delivered');
    assert.equal(payload.supplier.status, 'variance');
  }
  await summary.waitFor();
  assert.equal(await summary.locator('#case-shipment').innerText(), shipmentId);
  assert.match(await summary.locator('#case-customer-verdict').innerText(), /2 of 2 baskets signed for/i);
  assert.match(await summary.locator('#case-supplier-verdict').innerText(), /split missed/i);
  assert.match(await summary.locator('#case-variance').innerText(), /1 later-dated pack short/i);
  const baskets = summary.locator('#case-baskets li');
  assert.equal(await baskets.count(), 2);
  for (const [line, product, signer] of [[10, 'Chocolate Deluxe Basket', 'Jamie'], [20, 'Gingerbread House Kit Basket', 'Morgan']]) {
    const basket = summary.locator(`#case-baskets li[data-line-number="${line}"]`);
    const row = await basket.innerText();
    assert.ok(row.includes(product) && row.includes(signer), `Missing signed basket on line ${line}`);
    assert.ok(Number.isFinite(Date.parse(await basket.locator('time').getAttribute('datetime'))));
  }
  const quantities = await summary.locator('#case-supplier-rows tr').evaluateAll(rows =>
    rows.map(row => Array.from(row.querySelectorAll('td')).map(cell => cell.textContent.trim())));
  assert.deepEqual(quantities, [['83', '84'], ['5', '4']]);
  const calls = await page.evaluate(() => window.printCalls);
  await page.locator('#case-print').click();
  assert.equal(await page.evaluate(() => window.printCalls), calls + 1);
  await page.emulateMedia({media: 'print'});
  assert.equal(await page.locator('#shift-handoff').isVisible(), false);
  for (const format of ['Letter', 'A4']) {
    const bytes = await page.pdf({format, printBackground: true, displayHeaderFooter: false});
    const text = await singlePageText(pdfjs, bytes, format);
    for (const item of [shipmentId, 'Main Street', 'Cocoa Ridge', 'Chocolate Deluxe Basket',
      'Gingerbread House Kit Basket', 'Jamie', 'Morgan']) assert.ok(text.includes(item), `Missing ${item} on ${format} summary`);
    assert.match(text, /\b83\b/);
    assert.match(text, /\b84\b/);
    assert.match(text, live ? /IRIS/i : /offline/i);
    assert.doesNotMatch(text, /Print shift handoff|Check my prediction|Back to shipment/i);
    await fs.writeFile(path.join(output, `case-summary-${format.toLowerCase()}.pdf`), bytes);
  }
  await page.emulateMedia({media: 'screen'});
  await page.locator('#case-back').click();
  await open.waitFor();
  assert.equal(await summary.isVisible(), false);
  await page.emulateMedia({media: 'print'});
  assert.equal(await page.locator('#shift-handoff').isVisible(), true);
  await page.emulateMedia({media: 'screen'});
  console.log(`${live ? 'Live IRIS' : 'Standalone'} case summary verified for shipment ${shipmentId}: both signed baskets, Cocoa Ridge agreed 83/5 and received 84/4, one page on Letter and A4.`);
}

async function checkRescueLink(page, url, live) {
  const readme = await fs.readFile(path.join(__dirname, 'README.md'), 'utf8');
  const filmParagraph = readme.split(/\r?\n\s*\r?\n/).find(p => p.includes('](demo/Save-Main-Street.mp4)'));
  assert.ok(filmParagraph, 'Missing contest film in README');
  const rescue = filmParagraph.match(/\[Try this rescue\]\(([^)]+)\)/);
  assert.equal(rescue?.[1], 'demo/Save-Main-Street.html#damaged-pack', 'README rescue link beside the film');
  const fragment = new URL(rescue[1], pathToFileURL(__dirname + path.sep)).hash;
  const deep = new URL(fragment, url).href;
  const receipt = page.locator('#damaged-pack:focus');
  const radios = page.getByRole('radio', {name: /^(Yes|No)$/});
  async function checkLanding() {
    await receipt.waitFor();
    assert.equal(page.url(), deep);
    assert.ok(await receipt.evaluate(el => {
      const rect = el.getBoundingClientRect();
      return rect.top >= 0 && rect.bottom <= window.innerHeight;
    }), 'The receipt heading must be on screen when the rescue opens');
    assert.match(await receipt.innerText(), /Cocoa Ridge/i);
    const split = await page.locator('#damage-receipt-split').innerText();
    assert.match(split, /Agreed\s+83\s*\/\s*5/i);
    assert.match(split, /Signed for\s+84\s*\/\s*4/i);
    const lots = await page.locator('#damage-counts tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.innerText)));
    assert.equal(lots.length, 2);
    assert.match(lots[0][0], /COCOA-JAN11/);
    assert.deepEqual(lots[0].slice(1), ['84', '1', '83']);
    assert.match(lots[1][0], /COCOA-JAN12/);
    assert.deepEqual(lots[1].slice(1), ['4', '0', '4']);
    assert.equal(await radios.count(), 2);
    assert.equal(await page.locator('input[name="rematch-prediction"]:checked').count(), 0);
    assert.equal(await page.locator('#rematch-check').isDisabled(), true);
    assert.equal(await page.locator('#rematch-result').isVisible(), false);
  }
  const intro = page.locator('#case-intro');
  const cta = intro.getByRole('link', {name: 'Try this rescue', exact: true});
  const film = intro.getByRole('link', {name: 'Watch the 75-second demo', exact: true});
  await cta.waitFor();
  await page.locator('#recover').waitFor();
  assert.equal(await film.getAttribute('href'), 'Save-Main-Street.mp4');
  assert.equal(await cta.getAttribute('href'), fragment);
  assert.equal(await page.locator('#rematch').isVisible(), false);
  const posts = [];
  const trackPost = request => {
    if (request.method() === 'POST' && request.url().includes('/challenge/main-street')) posts.push(request.url());
  };
  page.on('request', trackPost);
  await cta.click();
  await checkLanding();
  await page.goBack();
  await cta.waitFor();
  assert.equal(await page.locator('#rematch').isVisible(), false);
  await page.goto('about:blank');
  const start = live ? page.waitForResponse(r =>
    r.url().endsWith('/challenge/main-street') && r.request().method() === 'GET') : null;
  await page.goto(deep);
  if (start) {
    const response = await start;
    assert.equal(response.status(), 200);
    const {verification} = await response.json();
    assert.deepEqual([verification.agreement.printedQty, verification.agreement.laterQty], [83, 5]);
    assert.deepEqual([verification.printedQty, verification.laterQty], [84, 4]);
  }
  await checkLanding();
  await radios.first().check();
  await page.reload();
  await checkLanding();
  page.off('request', trackPost);
  assert.deepEqual(posts, [], 'Opening the rescue should require only the original case read');
  console.log(`${live ? 'Live IRIS' : 'Standalone'} Try this rescue verified beside the video and from a fresh direct link: focused Cocoa Ridge signed receipt 84/4 against agreed 83/5, one January 11 pack set aside, unanswered prediction on entry and reload.`);
}

async function checkRecoveryDeadline(page, live, originalId) {
  const open = page.getByRole('button', {name: 'Find the recovery deadline', exact: true});
  const response = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/receiving/counteroffer')
    && r.request().postDataJSON()?.action === 'deadline') : null;
  await open.click();
  if (response) {
    const reply = await response;
    assert.equal(reply.status(), 200);
    assert.equal(reply.request().postDataJSON().receiptId, originalId);
    assert.equal((await reply.json()).receipt.id, originalId);
  }
  const ask = page.locator('#golden-deadline-ask');
  await ask.filter({hasText: /Jan(?:uary)?\.? 12/i}).waitFor();
  const text = await ask.innerText();
  for (const fact of [/\b(?:one|1)\b.*pack/i, /or later/i, /before/i, /Evergreen/i, /Dec(?:ember)?\.? 21/i]) {
    assert.match(text, fact);
  }
  const tickets = await page.locator('#golden-deadline-tickets').innerText();
  assert.match(tickets, /Main Street[\s\S]*Evergreen[\s\S]*Northpoint[\s\S]*Evergreen/i);
  assert.match(await page.locator('#golden-deadline-coverage').innerText(), /200\s*(?:of|\/)\s*200/);
  await page.locator('#golden-deadline-checks > summary').click();
  const limits = await page.locator('#golden-deadline-limits').innerText();
  assert.match(limits, /Jan(?:uary)?\.? 11/i);
  assert.match(limits, /Dec(?:ember)?\.? 22/i);
  assert.match(limits, /199/);
  assert.equal(await page.locator('#golden-receiving-id').innerText(), originalId);
  assert.match(await page.locator('#golden-receiving-status').innerText(), /miss/i);
  assert.match(await page.locator('#golden-receiving-coverage').innerText(), /199\s*(?:of|\/)\s*200/);
  assert.equal(await page.locator('#golden-exception-proof').isVisible(), false);
}

async function checkLaterOffer(page, live, originalId) {
  await page.getByRole('button', {name: 'Check a later offer', exact: true}).click();
  const panel = page.locator('#golden-later-panel');
  const form = panel.locator('#golden-later-form');
  const submit = form.locator('#golden-later-check');
  const result = panel.locator('#golden-later-result');
  assert.equal(await form.locator('input:checked').count(), 0);
  assert.equal(await submit.isDisabled(), true);
  assert.equal(await result.isVisible(), false);
  for (const day of ['12', '13', '12']) {
    const expiry = '2027-01-' + day;
    const eligible = day === '13';
    await form.locator(`input[name="later-offer-expiry"][value="${expiry}"]`).check();
    assert.equal(await result.isVisible(), false);
    const response = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/receiving/counteroffer')
      && r.request().postDataJSON()?.action === 'later-offer') : null;
    await submit.click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      const request = reply.request().postDataJSON();
      assert.equal(request.receiptId, originalId);
      assert.equal(request.expiry, expiry);
      assert.equal((await reply.json()).laterOffer.arrivalDate, '2026-12-22');
    }
    await result.waitFor();
    const priorPickup = await result.locator('#golden-later-earlier').innerText();
    assert.match(priorPickup, /43e61343/);
    assert.match(priorPickup, /Jan(?:uary)?\.? 14/i);
    const pickup = await result.locator('#golden-later-pickup').innerText();
    assert.match(pickup, /2bd26664/);
    assert.match(pickup, eligible ? /GO-CORRECTION-JAN13/ : /Jan(?:uary)?\.? 14/i);
    assert.match(await result.locator('#golden-later-main').innerText(), eligible ? /Jan(?:uary)?\.? 27/i : /short/i);
    assert.match(await result.locator('#golden-later-coverage').innerText(),
      eligible ? /200\s*(?:of|\/)\s*200/i : /199\s*(?:of|\/)\s*200/i);
    const route = result.locator('#golden-later-route');
    assert.equal(await route.isVisible(), eligible);
    if (eligible) {
      assert.equal(await route.locator('li').count(), 4);
      assert.match(await route.innerText(), /Evergreen[\s\S]*Northpoint[\s\S]*Evergreen[\s\S]*Main Street/i);
    }
    assert.equal(await page.locator('#golden-receiving-id').innerText(), originalId);
    assert.match(await page.locator('#golden-receiving-coverage').innerText(), /199\s*(?:of|\/)\s*200/);
  }
  console.log(`${live ? 'Live IRIS' : 'Standalone'} Check a later offer UI verified: Jan 12, Jan 13, and back to Jan 12 on the same Dec 22 truck. Evergreen's two pickup IDs, the four-ticket route, Main Street's lot, 199/200 vs 200/200, and the original receipt matched.`);
}

async function checkReceivingException(page, live, originalId, arrival) {
  const inTime = arrival === '2026-12-21';
  const open = page.locator('#golden-exception-open');
  const form = page.locator('#golden-exception-form');
  const record = page.locator('#golden-exception-record');
  const proof = page.locator('#golden-exception-proof');
  await checkRecoveryDeadline(page, live, originalId);
  if (inTime) await checkLaterOffer(page, live, originalId);
  await open.click();
  await form.waitFor();
  assert.equal(await form.locator('input:checked').count(), 0);
  assert.equal(await record.isDisabled(), true);
  assert.equal(await proof.isVisible(), false);
  assert.equal(await page.locator('#golden-receiving-id').innerText(), originalId);
  await form.locator(`input[name="correction-arrival"][value="${arrival}"]`).check();
  const response = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/receiving/counteroffer')
    && r.request().postDataJSON()?.action === 'resolve') : null;
  await record.click();
  if (response) {
    const reply = await response;
    assert.equal(reply.status(), 200);
    const request = reply.request().postDataJSON();
    assert.equal(request.receiptId, originalId);
    assert.equal(request.arrivalDate, arrival);
  }
  await proof.waitFor();
  const timing = await page.locator('#golden-exception-status').getAttribute('data-timing');
  assert.equal(timing, inTime ? 'before' : 'after');
  assert.equal(await page.locator('#golden-exception-original').innerText(), originalId);
  const id = await page.locator('#golden-exception-id').innerText();
  assert.ok(id.trim() && id !== originalId);
  assert.match(await page.locator('#golden-exception-carton').innerText(), /GO-CORRECTION-JAN12/);
  const evergreen = await page.locator('#golden-exception-evergreen').innerText();
  assert.match(evergreen, /43e61343/);
  assert.match(evergreen, inTime ? /GO-CORRECTION-JAN12/ : /Jan(?:uary)?\.? 14/i);
  const main = await page.locator('#golden-exception-main').innerText();
  assert.match(main, /fc4c3b97/);
  assert.match(main, inTime ? /Jan(?:uary)?\.? 27/i : /short/i);
  assert.match(await page.locator('#golden-exception-coverage').innerText(),
    inTime ? /200\s*(?:of|\/)\s*200/ : /199\s*(?:of|\/)\s*200/);
  assert.match(await page.locator('#golden-receiving-status').innerText(), /miss/i);
  return id;
}

async function checkCounterofferReceiving(page, live) {
  const panel = page.locator('#golden-receiving-panel');
  const show = page.locator('#golden-receiving-open');
  const status = panel.locator('#golden-receiving-status');
  const scan = panel.locator('#golden-receiving-scan');
  const proof = panel.locator('#golden-receiving-proof');
  const receiptIds = new Set();
  await show.click();
  const linkedIds = new Set();
  for (const [day, arrival] of [['11', '2026-12-21'], ['11', '2026-12-22'], ['12', null]]) {
    const matched = day === '12';
    if (receiptIds.size) await panel.locator('#golden-receiving-new').click();
    await panel.locator('[data-status="awaiting"]').waitFor();
    const terms = await panel.locator('#golden-receiving-terms').innerText();
    assert.match(terms, /Dec(?:ember)?\.? 21/i);
    assert.match(terms, /Jan(?:uary)?\.? 12/i);
    assert.equal(await panel.locator('input[name="golden-carton"]:checked').count(), 0);
    assert.equal(await scan.isDisabled(), true);
    assert.equal(await proof.isVisible(), false);
    assert.equal(await page.locator('#golden-deadline-open').isVisible(), false);
    assert.equal(await page.locator('#golden-later-open').isVisible(), false);
    const lotId = 'GO-REPLACEMENT-JAN' + day;
    await panel.locator(`input[name="golden-carton"][value="${lotId}"]`).check();
    const response = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/receiving/counteroffer')
      && r.request().postDataJSON()?.action === 'scan') : null;
    await scan.click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      assert.equal(reply.request().postDataJSON().lotId, lotId);
    }
    const verdict = matched ? 'matched' : 'missed';
    await panel.locator(`[data-status="${verdict}"]`).waitFor();
    assert.match(await status.innerText(), matched ? /met|match/i : /miss/i);
    const id = await proof.locator('#golden-receiving-id').innerText();
    assert.ok(id.trim() && !receiptIds.has(id));
    receiptIds.add(id);
    assert.ok((await proof.locator('#golden-receiving-carton').innerText()).includes(lotId));
    assert.match(await proof.locator('#golden-receiving-pick').innerText(),
      matched ? /Evergreen Grocers.*43e61343/is : /unused|unpicked|no .*pick|no .*ticket|unassigned/i);
    assert.match(await proof.locator('#golden-receiving-main').innerText(), matched ? /Jan(?:uary)?\.? 27/i : /short/i);
    assert.match(await proof.locator('#golden-receiving-coverage').innerText(),
      matched ? /200\s*(?:of|\/)\s*200/ : /199\s*(?:of|\/)\s*200/);
    const cocoa = await panel.locator('#golden-receiving-cocoa').innerText();
    assert.match(cocoa, /83\s*\/\s*5/);
    assert.match(cocoa, /84\s*\/\s*4/);
    let correctionId;
    if (matched) {
      assert.equal(await page.locator('#golden-later-open').isVisible(), false);
      assert.equal(await page.locator('#golden-exception-open').isVisible(), false);
      assert.equal(await page.locator('#golden-deadline-open').isVisible(), false);
    }
    else {
      correctionId = await checkReceivingException(page, live, id, arrival);
      assert.ok(!linkedIds.has(correctionId));
      linkedIds.add(correctionId);
    }
    await panel.locator('#golden-receiving-back').click();
    await show.click();
    await panel.locator(`[data-status="${verdict}"]`).waitFor();
    assert.equal(await proof.locator('#golden-receiving-id').innerText(), id);
    if (correctionId) {
      await page.locator('#golden-exception-proof').waitFor();
      assert.equal(await page.locator('#golden-later-panel').isVisible(), false);
      assert.equal(await page.locator('#golden-later-open').isVisible(), false);
      assert.equal(await page.locator('#golden-deadline-open').isVisible(), false);
      assert.equal(await page.locator('#golden-deadline-panel').isVisible(), false);
      assert.equal(await page.locator('#golden-exception-id').innerText(), correctionId);
      assert.equal(await page.locator('#golden-exception-original').innerText(), id);
    }
  }
  await panel.locator('#golden-receiving-back').click();
  console.log(`${live ? 'Live IRIS' : 'Standalone'} Find the recovery deadline UI verified: saved missed receipt at 199/200, supplier request for one Jan 12 or later pack before Evergreen on Dec 21, four reverse tickets, and projected 200/200. Both arrival records subsequently matched the preview.`);
  console.log(`${live ? 'Live IRIS' : 'Standalone'} Resolve the receiving exception verified: both linked receipt IDs reopened; Dec 21 correction picked by Evergreen (200/200), Dec 22 correction missed pickup, Evergreen used Jan 14 and Main Street stayed short (199/200).`);
  console.log(`${live ? 'Live IRIS' : 'Standalone'} Golden Oven receiving UI verified: promise saved before scanning; Jan 11 missed, Main Street short (199/200); Jan 12 matched, Evergreen picks, Main Street ready (200/200). Both receipts reopened.`);
}

async function checkLateCounteroffer(page, live) {
  const action = page.locator('#supplier-counteroffer');
  const original = page.locator('#supplier-original-offer');
  const pick = page.locator('#supplier-call-pick');
  assert.equal(await original.isVisible(), false);
  for (const fresh of [true, false]) {
    assert.equal(await action.innerText(), fresh ? 'Ask for a January 12 expiry' : 'Recheck the January 11 offer');
    const response = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/rematch')
      && r.request().method() === 'POST') : null;
    await action.click();
    if (response) {
      const reply = await response;
      assert.equal(reply.status(), 200);
      assert.deepEqual(reply.request().postDataJSON(), {scenario: 'supplier-call', arrivalDate: '2026-12-21',
        replacementExpiry: fresh ? '2027-01-12' : '2027-01-11'});
    }
    await pick.filter({hasText: fresh ? /GO-REPLACEMENT-JAN12/ : /unused/i}).waitFor();
    assert.equal(await page.locator('input[name="supplier-arrival"]:checked').inputValue(), '2026-12-21');
    const life = await page.locator('#supplier-call-life').innerText();
    assert.match(life, /Dec(?:ember)?\.? 21/i);
    assert.match(life, fresh ? /Jan(?:uary)?\.? 12/i : /Jan(?:uary)?\.? 11/i);
    if (fresh) {
      const terms = await original.innerText();
      assert.match(terms, /Jan(?:uary)?\.? 11/i);
      assert.match(terms, /199/);
      assert.match(await pick.innerText(), /Evergreen Grocers/);
      assert.match(await pick.innerText(), /43e61343/);
    }
    const main = await page.locator('#supplier-call-main').innerText();
    assert.match(main, fresh ? /Jan(?:uary)?\.? 27/i : /no cookie pack assigned/i);
    const coverage = await page.locator('#supplier-call-coverage').innerText();
    assert.deepEqual(coverage.match(/\b\d+ of 200\b/g), ['199 of 200', fresh ? '200 of 200' : '199 of 200']);
    assert.match(await page.locator('#supplier-call-receipt').innerText(), /83\s*\/\s*5.*84\s*\/\s*4/);
    if (fresh) await checkCounterofferReceiving(page, live);
  }
  console.log(`${live ? 'Live IRIS' : 'Standalone'} counteroffer UI verified: same Dec 21 truck, Jan 12 replacement picked by Evergreen, Main Street ready, 200/200. Rechecking the original Jan 11 offer returned 199/200.`);
}

async function checkSupplierCall(page, live) {
  await page.getByRole('button', {name: 'Call Golden Oven', exact: true}).click();
  const result = page.locator('#supplier-call-result');
  const submit = page.locator('#supplier-call-check');
  assert.equal(await result.isVisible(), false);
  assert.equal(await submit.isDisabled(), true);
  for (const day of ['2026-12-20', '2026-12-21', '2026-12-20']) {
    await page.locator(`input[name="supplier-arrival"][value="${day}"]`).check();
    assert.equal(await result.isVisible(), false);
    const liveResponse = live ? page.waitForResponse(r => r.url().endsWith('/challenge/main-street/rematch')
      && r.request().method() === 'POST') : null;
    await submit.click();
    if (liveResponse) {
      const response = await liveResponse;
      assert.equal(response.status(), 200);
      assert.deepEqual(response.request().postDataJSON(), {scenario: 'supplier-call', arrivalDate: day});
    }
    await result.waitFor();
    const early = day === '2026-12-20';
    const life = await page.locator('#supplier-call-life').innerText();
    assert.match(life, early ? /\b22\b/ : /\b21\b/);
    assert.match(life, /\b22\b/);
    const pick = await page.locator('#supplier-call-pick').innerText();
    assert.match(pick, early ? /Hilltop General Store/i : /unused|unpicked|no (?:pick )?ticket/i);
    const coverage = await page.locator('#supplier-call-coverage').innerText();
    assert.deepEqual(coverage.match(/\b\d+ of 200\b/g), ['199 of 200', early ? '200 of 200' : '199 of 200']);
    assert.match(await page.locator('#supplier-call-verdict').innerText(), early ? /ready to ship/i : /1 pack short/i);
    const main = await page.locator('#supplier-call-main').innerText();
    assert.match(main, early ? /Jan(?:uary)?\.? 27/i : /no cookie pack assigned/i);
    const receipt = await page.locator('#supplier-call-receipt').innerText();
    assert.match(receipt, /84\s*\/\s*4/);
    assert.match(receipt, /83\s*\/\s*5/);
    if (early) assert.equal(await page.locator('#supplier-counteroffer').isVisible(), false);
    else await checkLateCounteroffer(page, live);
  }
  console.log(`${live ? 'Live IRIS' : 'Standalone'} supplier call UI verified for Dec 20, Dec 21 and Dec 20 again: distinct outcomes, no preselected date, and the original receipt preserved.`);
}

async function checkSecondDamage(page, live, checkPrediction, assertInactive) {
  const call = page.getByRole('button', {name: 'Call Golden Oven', exact: true});
  assert.equal(await call.isVisible(), false);
  const toggle = page.getByRole('button', {name: 'What if a second pack is damaged?', exact: true});
  await toggle.click();
  await assertInactive();
  const dock = page.locator('#damage-counts tr').first().locator('td');
  assert.deepEqual(await dock.allTextContents(), ['84', '2', '82']);
  assert.match(await page.locator('#damage-receipt-split').innerText(), /Agreed 83 \/ 5.*Signed for 84 \/ 4/);
  assert.equal(await page.locator('#rematch-check').isDisabled(), true);
  assert.equal(await call.isVisible(), false);
  assert.equal(await page.locator('input[name="rematch-prediction"]:checked').count(), 0);
  for (const choice of ['yes', 'no']) {
    await checkPrediction(choice);
    await assertInactive();
    const verdict = await page.locator('#rematch-outcome').innerText();
    assert.match(verdict, /Main Street is still 1 pack short/i);
    assert.match(verdict, choice === 'no' ? /prediction matches/i : /predicted yes/i);
    const plans = await page.locator('#rematch-plans tr').allInnerTexts();
    assert.equal(plans.length, 3);
    for (const [i, count] of [200, 199, 198].entries()) assert.ok(plans[i].includes(count + ' of 200'));
    const rows = page.locator('#damage-tickets tr');
    assert.equal(await rows.count(), 6);
    assert.match(await rows.first().innerText(), /Lakeview Supermarket/);
    assert.match(await rows.first().locator('td').last().innerText(), /GO-JAN11/);
    checkTickets((await rows.allInnerTexts()).slice(1));
    assert.match(await rows.last().locator('td').last().innerText(), /Short 1/i);
    assert.equal(await page.locator('#rescue-trace-open').isVisible(), false);
  }
  await checkSupplierCall(page, live);
  await page.getByRole('button', {name: 'Return to one damaged pack', exact: true}).click();
  await assertInactive();
  assert.equal(await page.locator('#supplier-call-panel').isVisible(), false);
  assert.deepEqual(await dock.allTextContents(), ['84', '1', '83']);
  assert.equal(await page.locator('#damage-changes').isVisible(), false);
  assert.equal(await page.locator('#rematch-check').isDisabled(), true);
  await checkPrediction('yes');
  await page.locator('#dispatch-open').waitFor();
  console.log(`${live ? 'Live IRIS' : 'Standalone'} second-damage UI verified: 84 signed, 2 set aside, 82 usable; both predictions, six dated tickets, one pack short at Main Street, and a return to the one-pack rescue.`);
}

async function main() {
  const [target, output] = process.argv.slice(2);
  assert.ok(target && output, 'Usage: node verify_shift_handoff.cjs <challenge URL or HTML file> <PDF output directory>');
  const live = /^https?:/i.test(target);
  const url = live || target.startsWith('file:') ? target : pathToFileURL(path.resolve(target)).href;
  const {chromium} = require('playwright');
  const pdfjs = await import(pathToFileURL(require.resolve('pdfjs-dist/legacy/build/pdf.mjs')).href);
  await fs.mkdir(output, {recursive: true});
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH, headless: true});
  try {
    const page = await browser.newPage({offline: !live, viewport: {width: 1024, height: 768}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      window.printCalls = 0;
      window.print = () => { window.printCalls++; };
    });
    await page.goto(url);
    const find = id => page.locator('#' + id);
    const button = page.getByRole('button', {name: 'Print shift handoff', exact: true});
    const sheet = find('shift-handoff');
    async function assertInactive() {
      assert.equal(await button.isVisible(), false);
      assert.equal(await find('dispatch-open').isVisible(), false);
      assert.equal(await find('dispatch-form').isVisible(), false);
      assert.equal(await find('departure-manifest').isVisible(), false);
      assert.equal(await find('delivery-proof').isVisible(), false);
      assert.equal(await find('case-summary').isVisible(), false);
      await page.emulateMedia({media: 'print'});
      assert.equal(await sheet.isVisible(), false, 'A stale handoff is available to print');
      await page.emulateMedia({media: 'screen'});
    }
    async function checkPrediction(choice) {
      await page.locator(`input[name="rematch-prediction"][value="${choice}"]`).check();
      await assertInactive();
      const response = live ? page.waitForResponse(r =>
        r.url().endsWith('/challenge/main-street/rematch') && r.request().method() === 'POST') : null;
      await find('rematch-check').click();
      if (response) assert.equal((await response).status(), 200);
      await find('rematch-result').waitFor();
    }
    await checkRescueLink(page, url, live);
    await assertInactive();
    for (const [index, choice] of ['no', 'yes'].entries()) {
      await checkPrediction(choice);
      if (index === 0) await checkDispatch(page, live);
      await find('rescue-trace-open').click();
      await find('rescue-trace-stops').locator('button').nth(3).click();
      const position = await find('rescue-trace-position').innerText();
      const calls = await page.evaluate(() => window.printCalls);
      await button.click();
      assert.equal(await page.evaluate(() => window.printCalls), calls + 1);
      assert.equal(await sheet.isVisible(), false);
      await page.emulateMedia({media: 'print'});
      assert.equal(await sheet.isVisible(), true);
      assert.equal(await find('rematch-form').isVisible(), false);
      assert.match(await find('handoff-source').innerText(), live ? /IRIS/i : /offline|standalone/i);
      assert.match(await find('handoff-state').innerText(), /ready to ship/i);
      const receiptRows = await find('handoff-receipts').locator('tr').evaluateAll(rows =>
        rows.map(row => Array.from(row.cells).slice(1).map(cell => cell.textContent)));
      assert.deepEqual(receiptRows, [['84', '1', '83'], ['4', '0', '4']]);
      checkTickets(await find('handoff-tickets').locator('tr').allInnerTexts());
      if (choice === 'yes') {
        for (const format of ['Letter', 'A4']) {
          const bytes = await page.pdf({format, printBackground: true, displayHeaderFooter: false});
          await checkPDF(pdfjs, bytes, format);
          await fs.writeFile(path.join(output, `shift-handoff-${format.toLowerCase()}.pdf`), bytes);
        }
      }
      await page.emulateMedia({media: 'screen'});
      assert.equal(await find('rescue-trace-position').innerText(), position);
      assert.equal(await page.locator('input[name="rematch-prediction"]:checked').inputValue(), choice);
      if (index === 0) {
        await checkDeparture(page, live);
        const shipmentId = await checkDelivery(page, live);
        await checkCaseSummary(page, live, shipmentId, pdfjs, output);
      } else await checkSecondDamage(page, live, checkPrediction, assertInactive);
      await find('rematch-again').click();
      await assertInactive();
    }
    await find('rematch-back').click();
    await find('rematch-open').click();
    await checkPrediction('no');
    await assertInactive();
    assert.deepEqual(errors, []);
    console.log(`${live ? 'Live IRIS' : 'Standalone'} dispatch UI checked both labels directly from the damaged result: Golden Oven flagged for Hilltop, January 27 warehouse lot accepted for Main Street.`);
    console.log(`${live ? 'Live IRIS' : 'Standalone'} handoff verified for both predictions, distinct tickets, receipt, damage, shipping status, and one-page Letter/A4 output.`);
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
