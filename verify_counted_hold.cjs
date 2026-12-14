// node verify_counted_hold.cjs <offline HTML or loopback /warehouse URL> <screenshot folder> [--disposable]
// A live run intentionally saves two crew reports, only in a prepared, unused disposable reader-review desk.
'use strict';
const assert=require('node:assert/strict'), fs=require('node:fs/promises'), path=require('node:path');
const {pathToFileURL}=require('node:url'), {chromium}=require('playwright');
const b01='a19888ce-e9a9-4f0a-8783-a5829e81bd03', b02='bc683e3b-468c-4cfb-856b-35bcf96d5adb';
const stores=[['Hilltop General Store','3760cbee-dbec-426d-b4cf-cfc5b3079987'],
              ['Riverbend Pharmacy','5ee33ea8-8903-4e61-adf3-0bf496fd4991']];
const [input,screens,...flags]=process.argv.slice(2);
const live=/^https?:/i.test(input||''), label=live?'iris':'offline';
const pauseForText=(locator,pattern)=>locator.filter({hasText:pattern}).waitFor({state:'visible'});
const keyClick=async locator=>{ await locator.focus(); await locator.press('Enter'); };
const row=(page,id)=>page.locator('[data-inspection-lot="'+id+'"]');
const goalPage=async page=>{
  await page.locator('#monday-inspect[data-ready="true"]').waitFor();
  const summary=page.locator('#monday-inspect > details > summary');
  if (!await summary.evaluate(e=>e.parentElement.open)) await keyClick(summary);
  await row(page,b02).waitFor();
};

async function run() {
  if (!input || !screens || screens.startsWith('--') || flags.some(x=>x!=='--disposable'))
    throw Error('Supply an offline file or a disposable loopback /warehouse URL, followed by a screenshot folder.');
  const target=live?new URL(input):pathToFileURL(path.resolve(input));
  if (live && (!flags.includes('--disposable') || target.protocol!=='http:' || !['localhost','127.0.0.1','[::1]'].includes(target.hostname)
      || target.username || target.password || target.pathname!=='/warehouse' || target.search || target.hash))
    throw Error('Live verification requires an explicitly disposable local /warehouse desk.');
  const out=path.resolve(screens); await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||undefined});
  const errors=[], posts=[], sizes={desktop:{width:1360,height:900},phone:{width:390,height:844}};
  let crewPath=null;

  async function newContext(device) {
    const c=await browser.newContext({viewport:sizes[device],serviceWorkers:'block'});
    c.on('page',p=>p.on('pageerror',err=>errors.push(String(err))));
    await c.route(/^https?:\/\//i, async route=>{
      const req=route.request(), u=new URL(req.url());
      if (live && u.origin===target.origin) {
        if (['GET','HEAD'].includes(req.method())) return route.continue();
        if (req.method()==='POST' && crewPath && u.pathname===crewPath) {
          const data=req.postDataJSON();
          const allowed=[{reportId:'precaution',heldUnits:1530},{reportId:'counted',heldUnits:1}];
          try { assert.deepEqual(data,allowed[posts.length]); }
          catch { errors.push('Unexpected crew-report write'); return route.abort(); }
          posts.push(data);
          return route.continue();
        }
      }
      errors.push('Unexpected '+req.method()+' request to '+u.origin+u.pathname); return route.abort();
    });
    return c;
  }
  async function json(c,route) {
    const res=await c.request.get(new URL(route,target).href,{maxRedirects:0});
    assert.equal(res.status(),200,route+' HTTP status'); return res.json();
  }
  async function verifyGuard(c) {
    const humidity=await json(c,'/csp/holiday/warehouse/humidity');
    assert.match(humidity.issueUid,/^[a-f0-9-]{36}$/i);
    const root='/csp/holiday/warehouse/inspections/'+humidity.issueUid;
    const sheet=await json(c,root+'/lots');
    assert.equal(sheet.lots.find(x=>x.lotId===b01)?.decision,'can_ship','B01 must be prepared by the launcher');
    assert.equal(sheet.lots.find(x=>x.lotId===b02)?.decision,'hold','B02 must be prepared by the launcher');
    const initial=await json(c,root+'/crew-report');
    assert.ok(initial.eligible && !initial.activeReport && initial.history.length===0,
      'Refusing to modify a previously used crew report or an unprepared inspection');
    crewPath=root+'/crew-report';
  }
  async function screenshot(page,node,name) {
    await node.scrollIntoViewIfNeeded();
    await node.evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Horizontal overflow on '+name);
    await page.screenshot({path:path.join(out,label+'-'+name+'.png')});
  }
  async function open(page,prepareOffline=false) {
    await page.goto(target.href);
    await goalPage(page);
    if (prepareOffline) {
      if (live) throw Error('Cannot change live bin decisions');
      for (const [id,value] of [[b01,'Can ship'],[b02,'Hold']]) {
        await keyClick(row(page,id).getByRole('button',{name:value,exact:true}));
        await pauseForText(row(page,id).locator('[data-verdict]'),new RegExp('^'+value+'$'));
      }
    }
    const button=page.locator('[data-open-counted-hold]');
    if (await button.getAttribute('aria-expanded')!=='true') await keyClick(button);
    return page.locator('[data-crew-challenge]');
  }
  async function checkTicket(p,scope,id,customer,nowReady) {
    const card=scope.locator('[data-crew-ticket][data-order-id="'+id+'"]');
    await card.waitFor();
    assert.match(await card.innerText(),new RegExp(customer));
    const toggle=card.locator('[data-crew-toggle-ticket]');
    if (await toggle.getAttribute('aria-expanded')!=='true') await keyClick(toggle);
    const text=await card.innerText();
    assert.match(text,/Dec(?:ember)?\s+19/);
    assert.ok(text.includes(id)||text.includes(id.slice(-8)), 'Ticket ID not shown for '+customer);
    assert.match(text,/Peppermint Bark/i,'Missing bark evidence for '+customer);
    assert.match(text,/Without this inspection’s hold · Can ship/);
    if (nowReady) {
      assert.match(text,/Current ticket · Can ship/);
      assert.equal(text.split(b02).length-1,2,'Both sides must allocate the same B02 bark to '+customer);
      assert.ok(text.includes(b02)||text.includes(b02.slice(-8)), 'The ready ticket must identify the actual picking lot');
    } else {
      assert.match(text,/Current ticket · Order short/);
      assert.match(text,/Short 1 × Peppermint Bark \(8 oz\)/);
    }
    await keyClick(toggle);
  }
  async function verifyBoardCalls(p,count) {
    const toggle=p.locator('[data-show-stores-to-call]'), list=p.locator('[data-store-calls]');
    if (await toggle.getAttribute('aria-expanded')!=='true') await keyClick(toggle);
    if (count) {
      for (const [,id] of stores) await list.locator('[data-call-ticket="'+id+'"]').waitFor();
      assert.equal(await list.locator('[data-call-ticket]').count(),count);
    } else {
      const comparison=list.locator('[data-friday-calls]');
      if (await comparison.count() && !(await comparison.evaluate(e=>e.open))) await keyClick(comparison.locator('summary'));
      await pauseForText(list,/No orders became short/);
      assert.equal(await list.locator('[data-call-ticket]').count(),0);
    }
    await keyClick(toggle);
  }
  async function checkImpact(p,panel,partial) {
    const impact=panel.locator('[data-crew-impact]');
    await pauseForText(impact,partial?/\b92\b/:/\b82\b/);
    assert.equal(await impact.locator('[data-crew-ticket]').count(),2);
    for (const [customer,id] of stores) await checkTicket(p,impact,id,customer,partial);
    await verifyBoardCalls(p,partial?0:10);
    // Independently rendered operational views must show the same stock, including on reload.
    await p.locator('[data-recovery-window="extended"]').click();
    await p.locator('#recovery-ready').filter({hasText:partial?/^92$/:/^82$/}).waitFor();
    await p.locator('#recovery-total').filter({hasText:/^200$/}).waitFor();
    if (!live && !await p.locator('#basket-answer').isVisible())
      await keyClick(p.locator('#basket-guesses [data-guess="PART001"]'));
    const evidence=p.locator('#basket-evidence');
    if (!await evidence.evaluate(el=>el.open)) await evidence.locator(':scope > summary').click();
    await p.locator('#basket-components summary').filter({hasText:partial
      ? /Peppermint Bark.*2,409 eligible units/i : /Peppermint Bark.*880 eligible units/i}).waitFor();
  }
  async function submit(panel,n) {
    const form=panel.locator('[data-crew-units]');
    await form.fill(String(n)); await keyClick(panel.locator('[data-crew-submit]'));
  }
  async function history(panel,n) {
    const list=panel.locator('[data-crew-history] li');
    await list.nth(n-1).filter({hasText:n===1?/1,?530 held/:/Count and release.*1 held/i}).waitFor();
    assert.equal(await list.count(),n);
    assert.match(await list.nth(0).innerText(),/1,?530/);
    if (n===2) assert.match(await list.nth(1).innerText(),/\b1\b/);
  }
  async function trial(c,device,answer) {
    const page=await c.newPage(); page.setDefaultTimeout(15000);
    const panel=await open(page,!live);
    await panel.locator('[data-crew-report-id="precaution"]').waitFor();
    await screenshot(page,page.locator('[data-open-counted-hold]'),device+'-precaution');
    await submit(panel,1);
    assert.equal(await panel.locator('[data-crew-units]').getAttribute('aria-invalid'),'true');
    await submit(panel,1530); await history(panel,1);
    await checkImpact(page,panel,false);
    const counted=panel.locator('[data-crew-report-id="counted"]');
    await counted.waitFor(); assert.match(await counted.innerText(),/1,?529/);
    assert.ok(await panel.locator('[data-crew-submit]').isDisabled(),'A prediction is required first.');
    await screenshot(page,counted,device+'-prediction');
    await keyClick(panel.locator('[data-crew-predict="'+answer+'"]'));
    await submit(panel,0);
    assert.equal(await panel.locator('[data-crew-units]').getAttribute('aria-invalid'),'true');
    await submit(panel,1); await history(panel,2);
    await checkImpact(page,panel,true);
    assert.match(await panel.locator('[data-crew-impact]').innerText(),/Hilltop is ready to pick/);
    assert.match(await panel.locator('[data-crew-impact]').innerText(),answer==='yes'?/predicted Hilltop would be ready to pick/:/predicted Hilltop would still be short/);
    assert.match(await panel.locator('[data-crew-work]').innerText(),/1,?530 physically in B02 · 1 held · 1,?529 available to pick/);
    const beforeReload=await panel.locator('[data-crew-history]').innerText();
    await screenshot(page,panel.locator('[data-crew-impact]'),device+'-result');
    const reopened=await open(page);
    await history(reopened,2);
    assert.equal(await reopened.locator('[data-crew-history]').innerText(),beforeReload);
    const heldLot=row(page,b02);
    assert.match(await heldLot.locator('[data-effective-stock]').innerText(),/1,529 available to pick · 1 held · 1,530 on hand/);
    assert.equal(await heldLot.locator('[data-hold-source]').count(),1);
    assert.ok(await heldLot.getByRole('button',{name:'Clear whole lot'}).isDisabled());
    assert.match(await heldLot.innerText(),/broken seal remains on hold/);
    await checkImpact(page,reopened,true);
    console.log(device+' '+label+': '+answer+' prediction; 1530 held -> 82/200 ready, 10 calls; 1 held -> 92/200 ready, zero new calls. Both December 19 tickets opened and the two reports survived reload.');
  }
  try {
    const c=await newContext('desktop');
    if (live) await verifyGuard(c);
    await trial(c,'desktop','yes'); await c.close();
    const mobile=await newContext('phone');
    if (live) {
      const p=await mobile.newPage(); p.setDefaultTimeout(15000);
      const panel=await open(p); await history(panel,2); await checkImpact(p,panel,true);
      await screenshot(p,panel.locator('[data-crew-impact]'),'phone-result');
      const saved=await json(mobile,crewPath);
      assert.deepEqual([saved.physicalUnits,saved.heldUnits,saved.availableUnits],[1530,1,1529]);
      assert.deepEqual(saved.history.map(e=>[e.reportId,e.heldUnits]),[['precaution',1530],['counted',1]]);
      assert.equal(posts.length,2);
      console.log('New phone browser session read the same saved IRIS result; both dated tickets can ship and 1529 units are pickable.');
    } else await trial(mobile,'phone','no');
    await mobile.close();
    assert.deepEqual(errors,[]);
    console.log('PASS. '+(live?'Exactly two authorized report writes to the disposable local inspection.':'Tested both prediction branches in separate offline profiles.')+' No external requests.');
  } finally { await browser.close(); }
}

run().catch(err=>{console.error(err);process.exitCode=1;});
