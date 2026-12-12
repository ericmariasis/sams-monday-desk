// Used by verify_inspection_stock.py against its own two-issue SCO warehouse.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');

const [origin, workbench, current, earlier, evidence, mode] = process.argv.slice(2);
if (mode !== '--disposable' || [origin, workbench].some(url => new URL(url).hostname !== '127.0.0.1'))
  throw new Error('Use the private disposable warehouse launcher.');
const b01 = 'a19888ce-e9a9-4f0a-8783-a5829e81bd03';
const b02 = 'bc683e3b-468c-4cfb-856b-35bcf96d5adb';
const base = id => origin + '/csp/holiday/warehouse/inspections/' + id;
const lookup = day => origin + '/csp/holiday/items/PART002/next-lot?shipDate=2026-12-' + day;
const row = (page, lot) => page.locator('[data-inspection-lot="' + lot + '"]');
const getLot = (data, lot) => data.lots.find(r => r.lotId === lot);

async function read(request, url) {
  const reply = await request.get(url);
  assert.equal(reply.status(), 200, url);
  return reply.json();
}

async function save(request, issue, body, status) {
  const reply = await request.post(base(issue) + '/lots', {
    headers:{'X-Holiday-Inspection':'1'}, data:body
  });
  assert.equal(reply.status(), status, await reply.text());
  return reply.json();
}

async function decide(request, issue, lotId, decision) {
  const lot = getLot(await read(request, base(issue) + '/lots'), lotId);
  return save(request, issue, {lotId, decision, revision:lot.revision}, 200);
}

async function openDesk(page) {
  await page.goto(origin + '/warehouse');
  await page.locator('#monday-inspect[data-ready="true"]').waitFor();
  await page.locator('#monday-inspect details > summary').first().click();
  await row(page, b01).waitFor();
}

async function choose(page, lot, label) {
  const waiting = page.waitForResponse(r => r.url() === base(current) + '/lots' && r.request().method() === 'POST');
  await row(page, lot).getByRole('button', {name:label, exact:true}).click();
  const reply = await waiting;
  return {status:reply.status(), request:reply.request().postDataJSON(), data:await reply.json()};
}

async function effective(page, lot, available, held, onHand, sources) {
  const node = row(page, lot);
  const formatted = n => n.toLocaleString('en-US');
  const summary = node.locator('[data-effective-stock]');
  await summary.filter({hasText:formatted(available) + ' available to pick'}).waitFor();
  const text = await summary.innerText();
  assert.ok(text.includes(formatted(held) + ' held') && text.includes(formatted(onHand) + ' on hand'), text);
  const entries = node.locator('[data-hold-source]');
  const ids = await entries.evaluateAll(nodes => nodes.map(el => el.getAttribute('data-hold-source')));
  assert.deepEqual(ids.sort(), [...sources].sort());
  for (const id of sources) assert.ok((await entries.allInnerTexts()).some(s => s.includes(id)));
}

async function run() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || undefined});
  const result = {};
  try {
    const first = await browser.newPage();
    const second = await browser.newPage();
    const readOnly = await browser.newPage({viewport:{width:390, height:844}});
    const readOnlyWrites = [];
    readOnly.on('request', r => { if (r.url().startsWith(origin) && r.method() !== 'GET') readOnlyWrites.push(r.url()); });
    const request = first.request;
    await decide(request, earlier, b01, 'hold');
    await openDesk(first);
    assert.equal((await choose(first, b01, 'Can ship')).status, 200);
    await effective(first, b01, 0, 880, 880, [earlier]);
    await readOnly.goto(workbench + '/workbench?view=dashboard');
    await readOnly.getByRole('link', {name:'Open A3 inspection'}).click();
    await effective(readOnly, b01, 0, 880, 880, [earlier]);

    const dec14 = await read(request, lookup('14'));
    const corner = (await read(request, base(current) + '/ticket-impact')).spotlight;
    assert.equal(dec14.lotId, b02);
    assert.equal(+dec14.quantity, 1530);
    assert.equal(corner.customer, 'Corner Pantry');
    assert.equal(corner.shipDate, '2026-12-14');
    assert.ok(corner.after.picks.some(p => p.part === 'PART002' && p.lotId === b02));
    result.corner = {ticket:corner.orderId, date:corner.shipDate, lot:dec14.lotId, available:dec14.quantity};
    assert.equal((await choose(first, b01, 'Hold')).status, 200);
    await effective(first, b01, 0, 880, 880, [earlier, current]);
    await readOnly.reload();
    await effective(readOnly, b01, 0, 880, 880, [earlier, current]);
    await readOnly.locator('#lots').screenshot({path:path.join(evidence,'a3-overlapping-holds.png')});
    assert.equal((await choose(first, b01, 'Can ship')).status, 200);
    await effective(first, b01, 0, 880, 880, [earlier]);
    await decide(request, earlier, b01, 'can_ship');

    // Both operators make their choices from the same initial lot revision.
    await openDesk(second);
    const choices = await Promise.all([choose(first, b02, 'Hold'), choose(second, b02, 'Can ship')]);
    assert.deepEqual(choices.map(c => c.status).sort(), [200, 409]);
    assert.equal(choices[0].request.revision, choices[1].request.revision);
    const winner = choices.find(c => c.status === 200);
    const loser = choices.find(c => c.status === 409);
    assert.equal(loser.data.error, 'stale_inspection_decision');
    const conflictPage = choices[0].status === 409 ? first : second;
    const message = conflictPage.locator('#inspection-feedback');
    const savedDecision = winner.request.decision === 'hold' ? 'Hold' : 'Can ship';
    await message.filter({hasText:'Another shift saved '+savedDecision+' for B02. Corner Pantry picks'}).waitFor();
    await message.scrollIntoViewIfNeeded();
    await conflictPage.screenshot({path:path.join(evidence,'decision-conflict.png')});
    const retry = await save(request, current, winner.request, 200);
    assert.deepEqual(getLot(retry, b02), getLot(winner.data, b02));
    await readOnly.reload();
    await effective(readOnly, b02, winner.request.decision === 'hold' ? 0 : 1530,
                    winner.request.decision === 'hold' ? 1530 : 0, 1530,
                    winner.request.decision === 'hold' ? [current] : []);
    result.concurrent = {accepted:winner.request.decision, rejected:loser.request.decision,
      seenRevision:winner.request.revision, acceptedRevision:getLot(retry,b02).revision,
      retryRevision:getLot(retry,b02).revision, conflictText:await message.innerText()};

    if (winner.request.decision !== 'hold') await decide(request, current, b02, 'hold');
    await openDesk(first);
    await first.locator('[data-open-counted-hold]').click();
    async function report(label, quantity) {
      await first.locator('[data-crew-units]').fill(String(quantity));
      const waiting = first.waitForResponse(r => r.url().endsWith('/crew-report') && r.request().method() === 'POST');
      await first.getByRole('button', {name:label,exact:true}).click();
      const reply = await waiting;
      assert.equal(reply.status(), 200);
      return reply.json();
    }
    await report('Save precautionary hold',1530);
    const hilltopLink = readOnly.getByRole('link',{name:'View Hilltop’s December 19 pick ticket'});
    await readOnly.reload();
    await hilltopLink.click();
    await readOnly.locator('#ticket-record').waitFor();
    assert.match(await readOnly.locator('#shortages').innerText(), /Short 1 × Peppermint Bark/i);
    await first.locator('[data-crew-predict="no"]').click();
    const counted = await report('Save counted hold',1);
    result.crewHistory = counted.history.map(e => [e.eventId,e.reportId,e.heldUnits]);
    const blocked = await read(request, base(current) + '/lots');
    const denied = await save(request,current,{lotId:b02, decision:'can_ship',revision:getLot(blocked,b02).revision},409);
    assert.equal(denied.error,'damaged_pack_held');

    // A separate whole-lot hold must supersede this issue's successful counted release.
    await decide(request,earlier,b02,'hold');
    await readOnly.goto(origin + '/inspection/a3');
    await effective(readOnly,b02,0,1530,1530,[current,earlier]);
    const heldHilltop = (await read(request,base(current) + '/ticket-impact')).inspectionTickets
      .find(t => t.customer === 'Hilltop General Store' && t.shipDate === '2026-12-19');
    assert.equal(heldHilltop.after.ready,false);
    await decide(request,earlier,b02,'can_ship');

    const nextShift = await browser.newPage();
    await openDesk(nextShift);
    await effective(nextShift,b01,880,0,880,[]);
    await effective(nextShift,b02,1529,1,1530,[current]);
    await readOnly.reload();
    await effective(readOnly,b02,1529,1,1530,[current]);
    assert.ok(await readOnly.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await readOnly.locator('#lots').screenshot({path:path.join(evidence,'a3-counted-reopen.png')});
    await hilltopLink.click();
    await readOnly.locator('#ticket-record').waitFor();
    assert.match(await readOnly.locator('#ticket-record').innerText(),/Ready to ship/);
    assert.match(await readOnly.locator('#ticket-record').innerText(),/B02/);
    assert.match(await readOnly.locator('#ticket-record').innerText(),/January 27/i);
    const dec19 = await read(request,lookup('19'));
    assert.equal(dec19.lotId,b02);
    assert.equal(+dec19.quantity,1529);
    const finalImpact = await read(request,base(current) + '/ticket-impact');
    assert.equal(finalImpact.afterReady,92);
    result.hilltop = {ticket:heldHilltop.orderId, available:dec19.quantity, lot:dec19.lotId,
      blockedWithEarlierHold:!heldHilltop.after.ready, finalReadyOrders:finalImpact.afterReady};
    assert.deepEqual(readOnlyWrites,[]);
    result.readOnlyWrites = readOnlyWrites;
    await fs.writeFile(path.join(evidence,'inspection-browser.json'),JSON.stringify(result,null,2)+'\n');
    console.log('PASS. Two independent shifts: one saved, one conflict. Reopen and retry preserved the accepted decision. ' +
      'Both source holds were visible, Corner Pantry and Hilltop used the eligible lot, and read-only A3 issued no writes.');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode=1; });
