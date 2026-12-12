// Optional local browser proof. Live mode changes two lots and is for a disposable verifier only.
// node verify_ticket_comparison.cjs <offline HTML file or local /warehouse URL> [screenshot directory] [--disposable]
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const first = 'a19888ce-e9a9-4f0a-8783-a5829e81bd03', second = 'bc683e3b-468c-4cfb-856b-35bcf96d5adb';
const order = '953db1af-53fc-4d23-820d-e4f49c054027';
const args = process.argv.slice(2), live = /^https?:/i.test(args[0] || '');

async function main() {
  if (!args[0]) throw Error('Supply the walkthrough file or a disposable local warehouse URL.');
  const target = live ? new URL(args[0]) : pathToFileURL(path.resolve(args[0]));
  if (live && (!args.includes('--disposable') || !['127.0.0.1','localhost'].includes(target.hostname)))
    throw Error('Live checks can only change the disposable local verifier warehouse.');
  const out = args[1] && !args[1].startsWith('--') ? path.resolve(args[1]) : null;
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || undefined});
  const errors = [];
  async function show(context) {
    const p = await context.newPage();
    p.on('pageerror', err => errors.push(err.message));
    await p.route(/^https?:\/\//, route => {
      if (live && new URL(route.request().url()).origin===target.origin) return route.continue();
      errors.push('Unexpected external request '+route.request().url()); return route.abort();
    });
    await p.goto(target.href);
    await p.getByLabel('Open inspection and shift handoff',{exact:true}).and(p.locator('#monday-inspect summary')).click();
    await p.locator('[data-inspection-lot="'+first+'"]').waitFor();
    await p.locator('[data-show-ticket-impact]').click();
    await p.locator('[data-corner-ticket][data-order-id="'+order+'"]').waitFor();
    return p;
  }
  const row = (p,lot)=>p.locator('[data-inspection-lot="'+lot+'"]');
  async function set(p,lot,decision) {
    await row(p,lot).getByRole('button',{name:decision,exact:true}).click();
    await row(p,lot).locator('[data-verdict]').filter({hasText:new RegExp('^'+decision+'$')}).waitFor();
  }
  async function check(p,changed,ready,currentLot) {
    const feature=p.locator('[data-corner-ticket]'), count=p.locator('[data-impact-count]'),
      before=feature.locator('[data-before]'), after=feature.locator('[data-after]');
    await count.filter({hasText:new RegExp('^'+changed+' of 200 tickets changed')}).waitFor();
    assert.match(await count.textContent(),new RegExp('92 before, '+ready+' now'));
    assert.match(await feature.innerText(),/Requested Dec 14.*Committed Dec 13/);
    for (const product of ['Fireside Snack Box','Peppermint Lovers Basket']) assert.ok((await feature.innerText()).includes(product));
    assert.match(await before.innerText(),/Can ship/);
    assert.ok((await before.innerText()).includes(first));
    if (currentLot) {
      const text=await after.innerText();
      assert.match(text,/Can ship/); assert.match(text,/1 × Peppermint Bark/);
      assert.ok(text.includes(currentLot));
      assert.match(text,currentLot===second?/Bin B02 · Expires Jan 27/:/Bin B01 · Expires Jan 9/);
    } else assert.match(await after.innerText(),/Short 1 × Peppermint Bark/);
    const select=p.locator('[data-changed-tickets] select');
    assert.equal(await select.locator('option').count(),changed);
    if (changed) {
      const last=await select.locator('option').last().getAttribute('value');
      assert.match(last,/^[a-f0-9-]{36}$/i); await select.selectOption(last);
      const selected=p.locator('[data-selected-ticket]');
      assert.ok((await selected.innerText()).includes(last));
      for (const side of ['[data-before]','[data-after]']) assert.ok(await selected.locator(side).isVisible());
    }
  }
  async function capture(p,width) {
    await p.setViewportSize({width,height:900});
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Horizontal scrolling at '+width+'px');
    if (!out) return;
    await fs.mkdir(out,{recursive:true});
    await p.locator('#inspection-ticket-impact').screenshot({path:path.join(out,(live?'iris':'offline')+'-ticket-comparison-'+width+'.png')});
  }
  try {
    let context=await browser.newContext({viewport:{width:1280,height:900}});
    let p=await show(context);
    // The existing handoff proof can leave B01 clear and B02 held before this comparison.
    const initial=[await row(p,first).locator('[data-verdict]').innerText(),await row(p,second).locator('[data-verdict]').innerText()];
    if (initial[0]==='Can ship' && initial[1]==='Hold') await check(p,14,82,first);
    else { assert.deepEqual(initial,['Awaiting inspection','Awaiting inspection']); await check(p,0,92,first); }
    await set(p,second,'Can ship'); await check(p,0,92,first);
    await set(p,first,'Hold'); await check(p,20,92,second);
    await capture(p,1280); await capture(p,390);
    await set(p,second,'Hold'); await check(p,66,83,null);
    await set(p,first,'Can ship'); await check(p,14,82,first);
    await p.close();
    if (live) { await context.close(); context=await browser.newContext(); }
    p=await show(context); await check(p,14,82,first);
    assert.deepEqual(errors,[]);
    console.log((live?'IRIS':'Offline replay')+' browser: viewed Corner Pantry’s Dec 14 requested-date ticket, committed Dec 13. B01 held substituted B02 (20 changed tickets), both held left one bark short (66), releasing B01 restored the original lot (14). Reopened the comparison, checked a changed warehouse ticket and verified desktop/phone layouts.');
  } finally { await browser.close(); }
}
main().catch(err=>{console.error(err);process.exitCode=1;});
