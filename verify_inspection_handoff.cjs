// Optional Playwright acceptance test. Writes only to a disposable live fixture or a fresh offline browser profile.
// Offline: node verify_inspection_handoff.cjs demo/Corner-Pantry-walkthrough.html [screenshot-directory]
// Live: run via HOLIDAY_HANDOFF_BROWSER=1 and python -B verify_rest.py --workbench, which restores the fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const lots = [
  {id:'a19888ce-e9a9-4f0a-8783-a5829e81bd03', bin:'B01', decision:'Can ship'},
  {id:'bc683e3b-468c-4cfb-856b-35bcf96d5adb', bin:'B02', decision:'Hold'},
];
const row = (page, lot) => page.locator('#inspection-handoff [data-inspection-lot="'+lot.id+'"]');

async function openIssue(page) {
  const disclosure=page.locator('#monday-inspect details').first();
  await page.locator('#monday-inspect[data-ready="true"]').waitFor();
  if (!await disclosure.evaluate(d=>d.open)) {
    await disclosure.getByLabel('Open inspection and shift handoff',{exact:true}).and(disclosure.locator('summary')).click();
  }
  await row(page,lots[0]).waitFor({state:'visible'});
}

async function expectVerdict(page, lot, text) {
  const verdict=row(page,lot).locator('[data-verdict]');
  await verdict.filter({hasText:new RegExp('^'+text+'$','i')}).waitFor({state:'visible'});
  assert.equal((await verdict.textContent()).trim().toLowerCase(),text.toLowerCase());
}

async function verifyRows(page, final) {
  for (const lot of lots) {
    await expectVerdict(page,lot,final ? lot.decision : 'Awaiting inspection');
    const record=await row(page,lot).innerText();
    for (const part of [lot.id,lot.bin]) assert.ok(record.includes(part),'Missing '+part+' beside its decision');
    assert.match(await page.locator('#inspection-handoff').innerText(), /\bA3\b/);
  }
}

async function main() {
  const input=process.argv[2];
  if (!input) throw new Error('Supply an offline walkthrough HTML file or the disposable test desk URL.');
  const live=/^https?:/i.test(input);
  const target=live ? new URL(input) : pathToFileURL(path.resolve(input));
  if (live && (!['localhost','127.0.0.1'].includes(target.hostname) || !process.argv.includes('--disposable')))
    throw new Error('Only a disposable loopback desk may be changed. Use the live verifier to start it.');
  const out=process.argv[3] && !process.argv[3].startsWith('--') ? path.resolve(process.argv[3]) : null;
  const browser=await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || undefined});
  const errors=[];
  const viewport={width:1280,height:920};
  async function load(context) {
    const page=await context.newPage();
    page.on('pageerror',e=>errors.push(String(e)));
    await page.route(/^https?:\/\//, async route=>{
      if (live && new URL(route.request().url()).origin===target.origin) return route.continue();
      errors.push('External request '+route.request().url());
      return route.abort();
    });
    await page.goto(target.href,{waitUntil:'load'});
    await openIssue(page);
    return page;
  }
  try {
    const first=await browser.newContext({viewport});
    const firstPage=await load(first);
    await verifyRows(firstPage,false);
    for (const lot of lots) {
      const button=row(firstPage,lot).getByRole('button',{name:lot.decision,exact:true});
      await button.focus();
      await firstPage.keyboard.press('Enter');
      await expectVerdict(firstPage,lot,lot.decision);
      assert.equal(await button.getAttribute('aria-pressed'),'true');
      if (lot===lots[0]) await expectVerdict(firstPage,lots[1],'Awaiting inspection');
    }
    await firstPage.close();
    // On live IRIS a completely new browser context has no Friday-shift cookies or local storage.
    // The offline rehearsal is explicitly device-local, so reopen the same file in the same profile.
    const second=live ? await browser.newContext({viewport}) : first;
    if (live) await first.close();
    const secondPage=await load(second);
    await verifyRows(secondPage,true);
    for (const size of [viewport,{width:390,height:844}]) {
      await secondPage.setViewportSize(size);
      await verifyRows(secondPage,true);
      assert.ok(await secondPage.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),
                'Page overflows the '+size.width+'px viewport');
      if (out) {
        await fs.mkdir(out,{recursive:true});
        const shot=(live?'iris':'offline')+'-inspection-'+size.width+'.png';
        await secondPage.locator('#monday-inspect').screenshot({path:path.join(out,shot)});
      }
    }
    assert.deepEqual(errors,[],'Browser errors during the shift handoff');
    console.log((live?'IRIS in a new browser session':'Offline rehearsal reopened in the same browser profile')+
      ': aisle A3, B01 '+lots[0].id+' Can ship; B02 '+lots[1].id+' Hold. Desktop and phone layouts passed.');
  } finally { await browser.close(); }
}

main().catch(error=>{console.error(error);process.exitCode=1;});
