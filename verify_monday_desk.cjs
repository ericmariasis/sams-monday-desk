// Optional browser acceptance check. Requires Playwright and a Chromium browser.
// node verify_monday_desk.cjs <live /warehouse URL or offline HTML file> [screenshot directory]
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function run() {
  const input = process.argv[2];
  if (!input) throw new Error('Supply a local HTML file or a running warehouse URL.');
  const live = /^https?:/.test(input);
  const url = live ? new URL(input) : pathToFileURL(path.resolve(input));
  if (live && !['localhost', '127.0.0.1'].includes(url.hostname)) throw new Error('Use a local demo server.');
  const out = process.argv[3] && path.resolve(process.argv[3]);
  const browser = await chromium.launch({headless:true, executablePath: process.env.CHROME_PATH || undefined});
  try {
    for (const [name, width, height] of [['desktop',1360,900], ['phone',390,844]]) {
      const context = await browser.newContext({viewport:{width,height}});
      const page = await context.newPage();
      const pageErrors = [];
      const unexpected = [];
      page.on('pageerror', e=>pageErrors.push(e.message));
      await page.route(/^https?:\/\//, r=>{
        if (live && new URL(r.request().url()).origin === url.origin) return r.continue();
        unexpected.push(r.request().url());
        return r.abort();
      });
      await page.goto(url.href, {waitUntil:'load'});
      const desk = page.locator('#monday-desk');
      await desk.waitFor();
      const truckDates = desk.getByRole('link', {name:'Compare Golden Oven’s truck dates', exact:true});
      assert.equal(await truckDates.count(), live ? 1 : 0);
      assert.equal(await desk.locator('.md-grid > article:visible').count(), live ? 4 : 3);
      if (live) {
        const rect = await truckDates.boundingBox();
        assert.ok(rect && rect.y >= 0 && rect.y + rect.height <= height, 'Truck date entry is visible at ' + width);
      }
      const call = desk.locator('#monday-call'), pack = desk.locator('#monday-pack'), inspect = desk.locator('#monday-inspect');
      for (const [article, expected] of [[call,'Check the dock log first'],[pack,'Pull the January 9 lot'],[inspect,'Inspect aisle A3']]) {
        const heading=article.getByRole('heading',{name:expected,exact:true});
        await heading.waitFor();
        const rect=await heading.boundingBox();
        if (!live || width > 720 || article === call) {
          assert.ok(rect && rect.y>=0 && rect.y+rect.height<=height,'Heading should fit before scrolling at '+width+': '+expected);
        }
      }
      assert.equal(await call.locator('[data-value]').textContent(),'700');
      // Save the initial desk before moving focus down to the receipt scenarios.
      if (out) {
        await fs.mkdir(out,{recursive:true});
        await page.screenshot({path:path.join(out, (live?'live':'offline')+'-'+name+'.png')});
      }
      const weekend=call.locator('[data-weekend]');
      const toggle=weekend.locator('summary');
      const status=weekend.getByRole('status');
      const harvest=weekend.getByRole('textbox',{name:/Harvest Hollow.*280/});
      const prairie=weekend.getByRole('textbox',{name:/Prairie Crunch.*340/});
      const writes=[];
      const watch=req=>{ if(!['GET','HEAD'].includes(req.method())) writes.push(req.url()); };
      page.on('request',watch);
      await toggle.focus();
      await page.keyboard.press('Enter');
      const decision=async re=>{
        await status.filter({hasText:re}).waitFor({timeout:10000});
        assert.equal(await call.locator('[data-value]').textContent(),'700');
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      };
      await decision(/Check Harvest Hollow before calling/);
      await prairie.fill('0');await harvest.fill('0');
      await decision(/Call Harvest Hollow first.*2,860.*610 \+ 280 = 890.*700/s);
      if(out) await weekend.screenshot({path:path.join(out,'monday-pending-'+name+'.png')});
      await weekend.getByRole('button',{name:/All 280/}).focus();await page.keyboard.press('Enter');
      await decision(/Call Cocoa Ridge first.*2,580.*700.*610/s);
      if(out) await weekend.screenshot({path:path.join(out,'monday-received-'+name+'.png')});
      await prairie.fill('340');await decision(/Call Cocoa Ridge first.*2,240.*700.*610/s);
      await harvest.fill('0');await decision(/Call Harvest Hollow first.*2,520.*890.*700/s);
      await prairie.fill('0');
      for (const [qty,expected] of [['100',/Harvest Hollow first.*2,760.*790.*700/s],
          ['190',/tie at 700 each.*2,670/s],['191',/Call Cocoa Ridge first.*700.*699/s],
          ['200',/Call Cocoa Ridge first.*700.*690/s],['280',/Call Cocoa Ridge first.*700.*610/s],
          ['-1',/whole number/],['0.5',/whole number/],['281',/whole number/],['',/Check Harvest Hollow/]]) {
        await harvest.fill(qty);await decision(expected);
        assert.ok(await harvest.evaluate(el=>el===document.activeElement));
        if(out && qty==='191') await weekend.screenshot({path:path.join(out,'dock-switch-'+name+'.png')});
      }
      await prairie.fill('');await harvest.fill('190');
      await decision(/tie at 700 each.*Unknown receipt totals.*Prairie/s);
      await toggle.click();
      page.off('request',watch);
      assert.deepEqual(writes,[]);
      console.log('PASS '+name+' · four full-load scenarios, partial quantities, tie, unknowns, bad input, Friday unchanged, no writes');
      assert.equal(await pack.locator('[data-value]').innerText(),'880');
      assert.match(await pack.locator('[data-pick-bin]').innerText(),/A3.*B01/);
      assert.match(await inspect.locator('[data-note]').innerText(),/B01 and B02.*indoors/);
      assert.ok(await desk.evaluate(e=>e.getBoundingClientRect().top < window.innerHeight), 'Entry should open on the desk');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth+1), 'Horizontal overflow at '+width);
      let issueId = null;
      if (live) {
        const response = await context.request.get(new URL('/csp/holiday/warehouse/humidity', url).href);
        assert.equal(response.status(),200);
        const weather=await response.json();
        assert.equal(weather.relativeHumidityPct,89);
        assert.equal(weather.highEpisode,true);
        assert.ok(weather.issueUid);
        issueId=weather.issueUid;
      }
      for (const [article, patterns] of [
        [call,[/Cocoa Ridge/i,/2,240/,/Prairie Crunch/i,/Harvest Hollow/i,/340/,/280/,/153 of 267/,/160 of 259/]],
        [pack,[/a19888ce-e9a9-4f0a-8783-a5829e81bd03/i,/880/,/26/]],
        [inspect,[/KCXY/i,/89\s*%/,/outdoor/i,issueId ? new RegExp(issueId,'i') : /[a-f\d]{8}(-[a-f\d]{4}){3}-[a-f\d]{12}/i]]
      ]) {
        const details=article.locator('details:not([data-weekend])').first(), summary=details.locator(':scope > summary');
        // Exercise the keyboard interaction and verify the evidence becomes readable.
        if (await details.evaluate(e=>e.open)) await summary.click();
        await summary.focus();
        await page.keyboard.press('Enter');
        await article.locator('[data-records]').waitFor({state:'visible'});
        const text=await article.innerText();
        for (const pattern of patterns) assert.match(text,pattern);
        if (article===call) {
          assert.match(await call.locator('[data-past-call]').innerText(),/Friday.*Call Cocoa Ridge/);
          assert.match(await call.locator('[data-next-call]').innerText(),/December 12.*Call Prairie Crunch first/);
          assert.match(await call.locator('[data-next-note]').innerText(),/340.*Harvest Hollow.*280/);
          const past=call.locator('[data-past-comparison] tbody tr');
          assert.match(await past.first().innerText(),/Cocoa Ridge.*700/s);
          const next=call.locator('[data-supplier-comparison] tbody tr');
          assert.equal(await next.count(),2);
          assert.match(await next.first().innerText(),/Prairie Crunch.*340.*153 of 267/s);
          assert.match(await next.last().innerText(),/Harvest Hollow.*280.*160 of 259/s);
          assert.match(await call.locator('[data-records]').innerText(),/311be9a4-af9e-48b9-bca2-cd1cd3b9449c/i);
          if (out) await call.screenshot({path:path.join(out,(live?'live':'offline')+'-supplier-lines-'+name+'.png')});
        }
        if (article===inspect) {
          const disclosure=article.locator('[data-episode-trace]');
          await disclosure.locator('summary').click();
          const history=await disclosure.innerText();
          assert.match(history,/86% outdoors at KCXY.*Nov 29, 2026.*11:56 PM EST/);
          assert.match(history,/89% outdoors.*Nov 30, 2026.*12:56 AM EST/);
          if (issueId) assert.ok(history.includes(issueId));
          if (out) await disclosure.screenshot({path:path.join(out,(live?'live':'offline')+'-weather-trace-'+name+'.png')});
        }
        const link=details.locator('a');
        const hash=await link.getAttribute('href');
        assert.match(hash,/^#[\w-]+$/);
        await link.click();
        assert.equal(new URL(page.url()).hash,hash);
        await page.locator(hash).waitFor({state:'visible'});
        if (article===inspect && !live) assert.match(await page.locator(hash).innerText(),/89\s*%/);
        await summary.click();
      }
      assert.deepEqual(pageErrors,[], 'Page errors');
      assert.deepEqual(unexpected,[], 'Unexpected external requests');
      console.log((live?'Live':'Offline')+' '+name+' '+width+'px: opened all three records, checked supplier comparison, eligible lot and outdoor inspection, no horizontal overflow or external requests.');
      await context.close();
    }
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
