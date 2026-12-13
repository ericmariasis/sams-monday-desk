// Read-only after a counted release in a disposable --reader-review desk.
// node verify_monday_recheck.cjs http://127.0.0.1:<port>/warehouse [local evidence folder]
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const fs = require('node:fs/promises'), path = require('node:path');

async function run() {
  const url = new URL(process.argv[2]), out = process.argv[3];
  assert.equal(url.protocol,'http:');
  assert.ok(['localhost','127.0.0.1'].includes(url.hostname));
  if (out) await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined});
  try {
    for (const width of [1360,390,320]) {
      const context=await browser.newContext({viewport:{width,height:width>420?900:844}});
      const page=await context.newPage(), errors=[], requests=[];
      page.setDefaultTimeout(12000);
      page.on('pageerror',error=>errors.push(error.message));
      let fail=false;
      await page.route(/^https?:/,route=>{
        const request=route.request();
        if (new URL(request.url()).origin!==url.origin) {errors.push('Outside request');return route.abort();}
        if (request.url().endsWith('/monday-recheck')) {
          requests.push(request.method());
          if (fail) return route.fulfill({status:503,body:'{}'});
        }
        return route.continue();
      });
      const el=id=>page.locator('#mr-'+id);
      const checkLayout=async()=>{
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
        assert.ok(await el('panel').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
      };
      const screen=async name=>{
        if (out) await page.screenshot({path:path.join(out,name+'-'+width+'.png')});
      };
      await page.goto(url.href);
      await el('ready').getByText('91 ready').waitFor();
      assert.match(await el('scope').innerText(),/Monday with Friday’s backlog/);
      assert.match(await el('ready').innerText(),/91 ready · 109 short/);
      await el('open').focus();
      await page.keyboard.press('Enter');
      await el('plan').waitFor();
      assert.equal(await el('close').evaluate(e=>e===document.activeElement),true);
      assert.match(await el('dates').innerText(),/Friday, Dec 11 · 92 ready with the same B02 count.*22 at risk.*54 tickets change picks/s);
      assert.match(await el('count').innerText(),/Monday, Dec 14 · 91 of 200 ready.*82 ready before the B02 count.*10 gained.*1 lost/s);
      assert.match(await el('rule').innerText(),/dispatch on Dec 11.*backlog.*Dec 14.*22-day shelf-life minimum/);
      assert.ok((await el('count').boundingBox()).y < (await el('dates').boundingBox()).y);
      assert.match(await el('detail').innerText(),/Evergreen Grocers.*Dec 27.*78b20833.*Shipment unconfirmed.*Check dispatch record.*short 1 × Gingerbread Cookies.*can’t confirm shipment.*needs 3.*21 eligible.*leaves 2/s);
      await checkLayout();
      await screen('evergreen');
      const filter=key=>page.locator('#mr-panel [data-filter="'+key+'"]');
      await el('detail').locator('.mr-trace summary').click();
      assert.equal(await el('detail').locator('.mr-jump').count(),9);
      await el('detail').locator('.mr-jump').first().click();
      assert.match(await el('detail').innerText(),/Hilltop General Store.*9987.*B02.*Lot …f96d5adb.*Jan 27/s);
      for (const [key,n] of [['gained',10],['lost',1],['changed',54],['risk',22]]) {
        await filter(key).click();
        assert.equal(await el('tickets').locator('option').count(),n);
      }
      assert.match(await el('detail').innerText(),/Jan 2 · 22 days.*19 days on Dec 14.*B01.*Jan 9 · 26 days/s);
      await checkLayout();
      await el('panel').evaluate(e=>e.scrollTop=0);
      await screen('dated-picks');
      await el('stores').locator('summary').click();
      assert.equal(await el('by-store').getByRole('button').count(),10);
      assert.match(await el('by-store').innerText(),/Gingerbread Cookies \(10 ct\) · 2 units short across 2 orders/);
      await el('by-store').getByRole('button',{name:/Evergreen Grocers/}).click();
      assert.equal(await el('tickets').locator('option').count(),19);
      await el('query').fill('c861');
      assert.match(await el('detail').innerText(),/Dec 28.*Gingerbread Cookies.*Honey Roasted Cashews/s);
      for (const [id,expected] of [['a23e',/Riverbend Pharmacy.*Dec 20.*B02.*Jan 27 · 38 days/s],
         ['7de8',/Evergreen Grocers.*Dec 25.*Ready to pick/s],['9987',/Hilltop General Store.*B02.*39 days/s]]) {
        await el('query').fill(id);
        assert.match(await el('detail').innerText(),expected);
      }
      await el('query').fill('nonexistent');
      assert.match(await el('detail').innerText(),/No matching ticket/);
      await page.keyboard.press('Tab');
      await page.keyboard.press('Escape');
      assert.ok(await el('open').evaluate(e=>e===document.activeElement));
      fail=true;
      await el('open').click();
      await el('retry').waitFor();
      assert.equal(await el('plan').isVisible(),false);
      fail=false;
      await el('retry').click();
      await el('plan').waitFor();
      await el('close').click();
      assert.deepEqual(errors,[]);
      assert.ok(requests.length>=4 && requests.every(r=>r==='GET'));
      console.log('PASS',width,'px · keyboard, dated picks, Evergreen balance, nine earlier tickets, 10 gains, 1 loss, search, 503 retry, GET only');
      await context.close();
    }
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});

