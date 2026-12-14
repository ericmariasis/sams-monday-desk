'use strict';

// node verify_supplier_call.cjs <private live /warehouse URL> [result screenshot]
const assert = require('node:assert/strict');
const path = require('node:path');
const os = require('node:os');
const runtime = path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules');
const {chromium} = require(require.resolve('playwright', {paths:[__dirname, runtime]}));

async function verify(browser, url, screenshot) {
  const page = await browser.newPage({viewport:{width:1180, height:900}});
  page.setDefaultTimeout(60000);
  const endpoint = '/csp/holiday/receiving/call-comparison';
  const reads = [];
  const errors = [];
  const writes = [];
  page.on('pageerror', err => errors.push(err.message));
  page.on('request', req => {
    if (req.method() !== 'GET') writes.push(req.method() + ' ' + req.url());
    if (new URL(req.url()).pathname === endpoint) reads.push(req.url());
  });
  await page.goto(url.href);
  const desk = page.locator('#monday-desk');
  const title = 'Compare Golden Oven’s truck dates';
  const entry = desk.getByRole('link', {name:title, exact:true});
  const card = desk.getByRole('article', {name:title, exact:true});
  const overdue = desk.locator('#monday-call');
  const panel = page.locator('#supplier-call-comparison');
  const results = panel.locator('#sc-results');
  await overdue.getByRole('heading', {name:'Check the dock log first',exact:true}).waitFor();
  assert.equal(await card.getByRole('heading', {level:2, name:title}).count(), 1);
  assert.equal(await entry.getAttribute('href'), '#supplier-call-comparison');
  assert.ok(await card.evaluate(el => el.previousElementSibling.id === 'monday-call'));
  // The order book above the cards loads separately. Measure a single rendered frame
  // so the cards cannot shift between the three geometry reads.
  await page.locator('#mr-ready').filter({hasText:/\d+ ready/}).waitFor();
  for (const viewport of [{width:390, height:844}, {width:1180, height:900}]) {
    await page.setViewportSize(viewport);
    await page.waitForFunction(width=>innerWidth===width, viewport.width);
    const [linkBox,truckBox,overdueBox] = await page.evaluate(() =>
      ['monday-truck-dates','monday-call-entry','monday-call'].map(id =>
        document.getElementById(id).getBoundingClientRect().toJSON()));
    assert.ok(linkBox.y >= 0 && linkBox.y + linkBox.height <= viewport.height);
    assert.ok(linkBox.height >= 44);
    assert.ok(Math.abs(truckBox.width - overdueBox.width) <= 1);
    if (viewport.width > 720) assert.equal(truckBox.y, overdueBox.y);
    else assert.ok(truckBox.y >= overdueBox.y + overdueBox.height - 1);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  assert.equal(await panel.isVisible(), false);
  assert.equal(reads.length, 0);
  const response = page.waitForResponse(r => new URL(r.url()).pathname === endpoint);
  await entry.focus();
  await page.keyboard.press('Enter');
  const dateChoices = panel.locator('#sc-dates label');
  const guess = panel.getByLabel('Who would you call first?');
  await guess.waitFor();
  async function checkDecisionInView() {
    for (const control of [dateChoices.nth(0), dateChoices.nth(1), guess, panel.locator('#sc-reveal')]) {
      const inView = await control.evaluate(element => {
        const box = element.getBoundingClientRect();
        return box.height > 0 && box.width > 0 && box.top >= 0 && box.left >= 0 &&
          box.bottom <= innerHeight && box.right <= innerWidth;
      });
      assert.ok(inView, 'The dates and prediction must fit onscreen before the reviewer scrolls.');
    }
  }
  await checkDecisionInView();
  const data = await (await response).json();
  assert.equal(data.status, 'available');
  await page.waitForFunction(() => !document.querySelector('#sc-guess').disabled);
  await checkDecisionInView();
  assert.equal(await panel.locator('#sc-title').evaluate(el => el === document.activeElement), true);
  await guess.selectOption({label:'Golden Oven Bakery'});
  assert.equal(await results.isVisible(), false);
  await panel.getByRole('button',{name:'Check my call'}).click();
  assert.match(await panel.locator('#sc-decision').innerText(), /Call Golden Oven Bakery/);
  assert.match(await panel.locator('#sc-finding').innerText(), /156 of 200.*\+64 net orders/);
  await panel.getByRole('radio',{name:'December 18'}).check();
  assert.equal(await results.isVisible(), false);
  assert.equal(await guess.inputValue(), '');
  const offers = panel.locator('#sc-offers');
  const hideOffers = panel.getByText('Hide competing offers', {exact:true});
  const showOffers = panel.getByText('Show competing offers', {exact:true});
  await hideOffers.waitFor();
  assert.equal(await offers.isVisible(), true);
  assert.equal(await offers.locator('li').count(), 6);
  await hideOffers.click();
  await showOffers.waitFor();
  assert.equal(await offers.isVisible(), false);
  await showOffers.press('Enter');
  await hideOffers.waitFor();
  assert.equal(await offers.isVisible(), true);
  assert.equal(await results.isVisible(), false);
  console.log('December 18 disclosure passed: Hide competing offers with six offers visible; Show competing offers when collapsed; Enter reopened the offers before prediction.');
  await guess.selectOption({label:'Several suppliers tie'});
  await panel.getByRole('button',{name:'Check my call'}).click();
  assert.match(await panel.locator('#sc-decision').innerText(), /6 shipments tie/);
  assert.match(await panel.locator('#sc-finding').innerText(), /155 of 200.*\+63 net orders.*Golden Oven covers 152/);
  const leaders = data.dates['2026-12-18'].ranking.filter(r => r.gain === 63).map(r => r.id);
  const tieRows = panel.locator('#sc-ranked tr').filter({has:page.getByRole('cell',{name:'+63',exact:true})});
  assert.equal(leaders.length, 6);
  assert.deepEqual((await tieRows.locator('button').evaluateAll(items=>items.map(b=>b.value))).sort(), leaders.sort());
  assert.match(await panel.locator('#sc-counts').innerText(), /13 lose coverage · 9 gain coverage/);
  const dates = ['2026-12-17', '2026-12-18'];
  const expected = Object.keys(data.tickets).filter(id =>
    Boolean(data.states[dates[0]][id].length) !== Boolean(data.states[dates[1]][id].length));
  const list = panel.getByLabel('Open a dated ticket');
  assert.equal(expected.length, 22);
  assert.deepEqual((await list.locator('option').evaluateAll(items=>items.map(o=>o.value))).sort(), expected.sort());
  for (const id of expected) {
    await list.selectOption(id);
    assert.equal(await panel.locator('#sc-ticket-id').innerText(), 'Order ' + id);
    assert.equal(await panel.locator('#sc-store').innerText(), data.tickets[id].customer);
    assert.equal(await panel.locator('#sc-ticket-date').innerText(), 'Ship date · December ' + Number(data.tickets[id].shipDate.slice(-2)));
    const shortages = dates.map(day => data.states[day][id]);
    assert.deepEqual(await panel.locator('#sc-outcomes dd').allTextContents(), shortages.map(items =>
      items.length ? 'Short ' + items.map(s=>s.qty + ' × ' + s.name).join(', ') : 'Ready to pick'));
  }
  const pantry = expected.find(id=>id.endsWith('76a43b96'));
  await list.selectOption(pantry);
  assert.match(await panel.locator('#sc-ticket-slip').innerText(), /Short 1 × Candy Canes/);
  if (screenshot) await panel.locator('#sc-results').screenshot({path:screenshot});
  for (const id of leaders) {
    await panel.locator('#sc-ranked button[value="' + id + '"]').click();
    assert.ok((await panel.locator('#sc-selected').innerText()).includes(id));
    assert.match(await panel.locator('#sc-basis option:checked').innerText(), /Switch from Golden Oven/);
  }
  await panel.getByRole('link', {name:'Back to Golden Oven’s truck dates'}).click();
  await panel.waitFor({state:'hidden'});
  assert.equal(await entry.evaluate(el => el === document.activeElement), true);
  assert.equal(reads.length, 1);
  assert.deepEqual(errors, []);
  assert.deepEqual(writes, []);
  console.log('Live Monday desk passed: prediction before reveal, 156/155/152 ready, six tied trucks, all 22 dated tickets and shortages, one comparison GET, and zero write requests.');
}

(async () => {
  const url = new URL(process.argv[2]);
  if (!['127.0.0.1','localhost'].includes(url.hostname)) throw new Error('Supply the private local warehouse URL.');
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try { await verify(browser, url, process.argv[3]); }
  finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode=1; });
