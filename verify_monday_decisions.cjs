// Writes practice receipts. Use a fresh local full desk only, never a shared session.
// node verify_monday_decisions.cjs <local /warehouse URL or offline replay file> <evidence folder>
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const fs = require('node:fs/promises'), path = require('node:path');
const {pathToFileURL} = require('node:url');

async function run() {
  const input=process.argv[2], out=path.resolve(process.argv[3]);
  const url=/^https?:/.test(input)?new URL(input):pathToFileURL(path.resolve(input));
  const live=url.protocol!=='file:';
  if(live) {
    assert.equal(url.origin,'http://127.0.0.1:'+url.port);
    assert.equal(url.pathname,'/warehouse');
  }
  await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || undefined});
  const errors=[], writes=[], observations={};
  const context=await browser.newContext({viewport:{width:390,height:844},locale:'en-US',serviceWorkers:'block'});
  const page=await context.newPage();
  const base='/csp/holiday/', ledger=base+'receiving/receipts', promises=base+'receiving/promises';
  const golden=promises+'?window=extended&shipmentId=a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0';
  const dates=base+'receiving/call-comparison';
  const shipmentId='f9cf1253-8c6c-4b4b-9218-20d123d66fe0', lineId=shipmentId+'-10';
  const lotId='MONDAY-CHECK';
  await context.route(/^https?:/,route=>{
    const req=route.request(), target=new URL(req.url());
    if(!live || target.origin!==url.origin){ errors.push('External request'); return route.abort(); }
    if(req.method()!=='GET')writes.push([target.pathname,req.postDataJSON()]);
    return route.continue();
  });
  page.on('pageerror',e=>errors.push(e.message));
  const el=s=>page.locator(s), wait=async(s,re)=>el(s).filter({hasText:re}).first().waitFor({state:'visible'});
  const get=async route=>{
    const r=await context.request.get(url.origin+route,{timeout:30000});
    assert.equal(r.status(),200,route);return r.json();
  };
  const post=async(route,data,status)=>{
    const r=await context.request.post(url.origin+route,{headers:{'X-Holiday-Receiving':'1'},data});
    const json=await r.json();
    assert.equal(r.status(),status,JSON.stringify(json).slice(0,180));return json;
  };
  const queue=()=>get(base+'receiving/queue?window=extended');
  const plan=key=>get(base+'recovery/plan?window='+key+'&packs=0&protect=&earlier=');
  const shot=(s,name)=>el(s).screenshot({path:path.join(out,name+'.png')});
  page.setDefaultTimeout(20000);
  try {
    await page.goto(url.href);
    await wait('#recovery-visible',/92 of 200/);
    const order=el('#recovery-ledger button[data-order$="71a3"]');
    await order.click();
    const id=await order.getAttribute('data-order');
    assert.match(id,/^91ed0913/);
    async function shortage() {
      await wait('#recovery-order-status',/Backlog included.*Short/);
      await wait('#recovery-store',/Hearthside/);
      await wait('#recovery-order-id',/71a3/);
      const s=await el('#recovery-shortages').innerText();
      assert.match(s,/candy cane/i);assert.match(s,/\b1\b/);
      return s;
    }
    const original=await shortage();
    await el('#recovery-date-filter').check();
    await wait('#recovery-visible',/37 of 77 ready/);
    assert.equal(await shortage(),original);
    assert.equal(await el('#recovery-ready').innerText(),'92');
    await shot('#recovery-order-status','backlog');
    await el('[data-recovery-window=week]').click();
    await wait('#recovery-visible',/59 of 77 covered/);
    await wait('#recovery-order-status',/earlier orders excluded.*Week scenario/);
    await wait('#recovery-scope',/earlier orders excluded/);
    assert.equal(await el('#recovery-date-filter').isVisible(),false);
    await el('#recovery-ticket-label').click();
    await wait('#recovery-sheet',/Scenario worksheet.*earlier orders excluded.*Planning only/s);
    await shot('#recovery-sheet','worksheet');
    await el('#recovery-promise').click();
    assert.equal(await shortage(),original);
    await wait('#rq-scope',/Earlier orders get stock first/);
    await el('[data-rq-window=week]').click();
    await wait('#rq-scope',/earlier orders excluded/);
    await el('[data-rq-window=extended]').click();
    await wait('#rq-scope',/Earlier orders get stock first/);
    await el('#pm-window').selectOption('week');
    await wait('#pm-baseline',/59 \/ 77/);
    await el('#pm-order').selectOption(id);
    await wait('#pm-save',/Check with backlog/);
    await el('#pm-save').click();
    await wait('#pm-baseline',/92 \/ 200/);
    const reviewed=await el('#pm-order').inputValue();
    assert.ok(reviewed===id || (!reviewed && await el('#pm-save').isDisabled()));
    await wait('#pm-register-status',/No store promises saved/);
    assert.equal(writes.length,0);
    observations.scope={id,original,backlog:37,weekOnly:59,total:77};
    if(live) {
      const full=await plan('extended'), week=await plan('week');
      const same=week.orders.map(x=>full.orders.find(y=>y.id===x.id));
      assert.equal(same.length,77);
      assert.equal(same.filter(x=>x.ready).length,37);
      const delta=week.orders.filter((x,i)=>x.ready!==same[i].ready);
      assert.equal(delta.length,22);
      observations.scope.changed=delta.map(x=>x.id);
      const blocked=await post(promises,{window:'week',orderId:id,shipmentId:''},409);
      assert.match(blocked.message,/backlog/i);
      assert.deepEqual(await plan('extended'),full);
    }
    console.log('PASS scope · 37 of 77 vs 59 of 77 · same Hearthside ticket · worksheet · no promise');
    const dock=el('#monday-call [data-weekend]');
    await dock.locator('summary').click();
    const harvest=dock.getByRole('textbox',{name:/Harvest Hollow/});
    const prairie=dock.getByRole('textbox',{name:/Prairie Crunch/});
    await prairie.fill('0');
    const status='#monday-call [data-scenario]';
    await wait(status,/Check Harvest Hollow/);
    // The receipt form must be reachable above the forecast even with the full store list open.
    await el('#rq-search').fill('a4d7b9fc');
    await el('[data-rq-shipment$="a34f44d0"]').click();
    await wait('#rq-balance',/430 remaining/);
    const delivery=page.getByRole('button',{name:'Record a delivery',exact:true});
    assert.ok(await delivery.evaluate(b=>{
      const title=document.getElementById('rq-supplier').getBoundingClientRect();
      const action=b.getBoundingClientRect();
      return title.top>=0 && action.height>=44 && action.bottom<=innerHeight;
    }), 'Show the selected supplier and the full delivery button together');
    await el('#rq-store-count').click();
    assert.ok(await delivery.evaluate(b=>b.getBoundingClientRect().bottom<=document.getElementById('rq-projection').getBoundingClientRect().top));
    await delivery.focus();
    await page.keyboard.press('Enter');
    assert.ok(await el('#rq-delivery-title').evaluate(t=>document.activeElement===t && t.getBoundingClientRect().top>=0 && t.getBoundingClientRect().top<innerHeight/2));
    await wait('#rq-delivery-shipment',/Golden Oven.*a34f44d0/);
    await page.keyboard.press('Tab');
    assert.ok(await el('#rq-line').evaluate(s=>document.activeElement===s));
    await el('#rq-lot').fill('TESTDATE');
    await delivery.click();
    assert.equal(await el('#rq-lot').inputValue(),'TESTDATE');
    assert.equal(await el('#rq-store-detail').evaluate(d=>d.open),true);
    assert.equal(writes.length,0);
    console.log('PASS delivery shortcut · expanded forecast · keyboard focus, shipment and draft preserved');
    const enter=async(qty,lot,date)=>{
      await el('#rq-filter').check();
      await el('#rq-search').fill('f9cf1253');
      await el('[data-rq-shipment="'+shipmentId+'"]').click();
      await el('#rq-line').selectOption(lineId);
      for(const [s,v] of Object.entries({qty:String(qty),lot,arrival:date,expiry:'2027-02-25'}))await el('#rq-'+s).fill(v);
    };
    const late={shipmentId,lineId,lotId,qty:1,receivedOn:'2027-01-15',expiry:'2027-02-25'};
    const before=live?await queue():null, compare=live?await get(golden):null;
    await enter(1,lotId,late.receivedOn);
    await wait('#rq-date-help',/Jan.*15.*after December 28.*pending trucks.*before anything is saved/);
    await wait('#rq-submit',/^Review late date$/);
    assert.equal(await el('#rq-submit').getAttribute('aria-haspopup'),'dialog');
    await shot('#rq-form','before-save');
    await el('#rq-preview').click();
    await el('#rq-preview-result').waitFor();
    await wait('#rq-date-help',/after December 28/);
    await wait('#rq-submit',/^Review late date$/);
    assert.ok(writes.every(([route])=>route===base+'receiving/expiry-preview'));
    writes.length=0;
    // Moving from the inline review to another field invalidates the previous approval.
    await el('#rq-submit').click();
    await wait('#rq-warning',/MONDAY-CHECK/);
    await el('#rq-lot').fill('REVISED-LOT');
    await el('#rq-warning').waitFor({state:'hidden'});
    await el('#rq-submit').click();
    await wait('#rq-warning',/REVISED-LOT/);
    await el('#rq-lot').fill(lotId);
    await el('#rq-warning').waitFor({state:'hidden'});
    for(const cancel of ['Escape','Enter','button']){
      await el('#rq-submit').click();
      await wait('#rq-warning',/Jan.*15.*December 28.*Golden Oven/s);
      assert.equal(await el('#rq-cancel-date').evaluate(e=>document.activeElement===e),true);
      if(cancel==='button')await el('#rq-cancel-date').click();
      else await page.keyboard.press(cancel);
      await wait('#rq-date-help',/No receipt saved.*draft is still here/);
      assert.equal(await el('#rq-lot').inputValue(),lotId);
      assert.equal(await el('#rq-arrival').inputValue(),late.receivedOn);
      await page.waitForFunction(()=>document.activeElement===document.querySelector('#rq-arrival'));
      await el('#rq-warning').waitFor({state:'hidden'});
      assert.equal(await el('#rq-arrival').getAttribute('aria-describedby'),'rq-draft-note');
      if(cancel==='button')await shot('#rq-date-help','canceled');
      await page.keyboard.type('12222026');
      assert.equal(await el('#rq-arrival').inputValue(),'2026-12-22');
      assert.equal(await el('#rq-qty').inputValue(),'1');
      assert.equal(await el('#rq-lot').inputValue(),lotId);
      assert.equal(await el('#rq-expiry').inputValue(),'2027-02-25');
      await wait('#rq-date-help',/110 pending trucks.*Dec 22.*Golden Oven/);
      assert.equal(await el('#rq-arrival').getAttribute('aria-describedby'),'rq-date-help');
      await wait('#rq-submit',/^Review forecast change$/);
      await el('#rq-arrival').fill(late.receivedOn);
    }
    const shift={...late,lotId:'DATE-CHECK',receivedOn:'2026-12-21'};
    await el('#rq-lot').fill(shift.lotId);
    // Two open trucks are already forecast for Dec 18 and another for Dec 19.
    // Do not count any of them until a receipt actually pushes it later.
    for(const day of [17,18,19,20,21,22,28,29]){
      await el('#rq-arrival').fill('2026-12-'+day);
      if(day===17){
        await wait('#rq-submit',/^Confirm receipt$/);
        assert.equal(await el('#rq-date-help').textContent(),'');
        assert.equal(await el('#rq-submit').getAttribute('aria-haspopup'),null);
        continue;
      }
      await wait('#rq-submit',day>28?/^Review late date$/:/^Review forecast change$/);
      const affected=day===18 ? 107 : day===19 ? 109 : 110;
      await wait('#rq-date-help',new RegExp(affected+' pending trucks.*Dec '+day+'.*Golden Oven.*December 17 and 18'));
      if(day!==21)continue;
      await el('#rq-submit').focus();
      await page.keyboard.press('Enter');
      await wait('#rq-warning',/DATE-CHECK.*110 pending trucks.*Dec 21.*Golden Oven.*December 17 and 18/s);
      assert.ok(await el('#rq-cancel-date').evaluate(e=>e===document.activeElement));
      await shot('#rq-warning','forecast-date');
      await page.keyboard.press('Escape');
      await el('#rq-warning').waitFor({state:'hidden'});
      await wait('#rq-date-help',/No receipt saved.*draft is still here/);
      assert.ok(await el('#rq-arrival').evaluate(e=>e===document.activeElement));
      for(const [field,value] of Object.entries({qty:'1',lot:shift.lotId,arrival:shift.receivedOn,expiry:shift.expiry})){
        assert.equal(await el('#rq-'+field).inputValue(),value);
      }
    }
    assert.equal(writes.length,0);
    if(live) {
      assert.equal(before.improving,26);assert.equal(before.shipments.length,110);
      assert.equal((await get(dates)).status,'available');
      assert.match((await post(ledger,shift,400)).message,/Golden Oven/);
      assert.match((await post(ledger,{...shift,confirmReceivedOn:'2026-12-18'},400)).message,/changed/);
      assert.match((await post(ledger,late,400)).message,/December 28/);
      assert.match((await post(ledger,{...late,confirmReceivedOn:'2027-01-14'},400)).message,/changed/);
      assert.deepEqual(await queue(),before);
      assert.deepEqual(await get(golden),compare);
      observations.rejected={status:[400,400,400,400],improving:before.improving,shipments:before.shipments.length,comparison:'unchanged'};
    }
    console.log('PASS date warning before preview or save · cancel, Esc and Enter retain the draft and leave December intact');
    let prev=0;
    for (const [total,re] of [[100,/Harvest Hollow first.*790/s],[190,/tie at 700 each/],
                              [191,/Call Cocoa Ridge first.*699/s],[200,/Call Cocoa Ridge first.*690/s]]) {
      await enter(total-prev,'MONDAY-'+total,'2026-12-12');
      await el('#rq-submit').click();
      await wait('#rq-feedback',new RegExp('Recorded .*MONDAY-'+total));
      await wait(status,re);
      assert.equal(await harvest.inputValue(),String(total));
      await wait('#rq-provenance',/Backlog included/);
      if(live){
        const q=await queue(), bill=q.shipments.find(s=>s.id===shipmentId).lines.find(l=>l.id===lineId);
        assert.equal(bill.remaining,280-total);assert.equal(bill.received,total);
        assert.equal(q.receipts.length,writes.length);
      }
      observations[total]=await el(status).innerText();
      if(total===191)await shot('#monday-call','dock');
      prev=total;
    }
    await harvest.fill('199');await wait(status,/whole number from 200/);
    await harvest.fill('280');await wait(status,/Cocoa Ridge first/);
    assert.equal(writes.length,live?4:0);
    await page.reload();
    if(!await dock.evaluate(e=>e.open))await dock.locator('summary').click();
    await wait(status,/Call Cocoa Ridge first.*690/s);
    assert.equal(await harvest.inputValue(),'200');
    console.log('PASS saved totals · 100, 190, 191, 200 · minimum, no double counting, reload');
    await enter(1,shift.lotId,shift.receivedOn);
    await el('#rq-submit').click();
    await wait('#rq-warning',/110 pending trucks.*Dec 21.*Golden Oven/s);
    const preview=await el('#rq-impact').innerText();
    const approval=live?page.waitForResponse(r=>r.url()===url.origin+ledger && r.request().method()==='POST'):null;
    await el('#rq-accept-date').click();
    await wait('#rq-feedback',/Recorded .*DATE-CHECK/);
    if(live){
      assert.equal((await approval).status(),201);
      const confirmed={...shift,confirmReceivedOn:shift.receivedOn,reviewedReceiptCount:4};
      assert.deepEqual(writes.at(-1),[ledger,confirmed]);
      const after=await queue();
      assert.equal(after.assumedReceiptFloor,shift.receivedOn);
      assert.equal(after.receipts.length,5);
      assert.equal(after.shipments.length,110);
      assert.ok(after.shipments.every(t=>t.availableOn>=shift.receivedOn));
      assert.equal((await get(dates)).status,'unavailable');
      assert.equal((await post(ledger,confirmed,200)).duplicate,true);
      assert.deepEqual(await queue(),after);
      observations.forecast={preview,floor:after.assumedReceiptFloor,pending:after.shipments.length,comparison:'unavailable',duplicate:200};
    }
    await enter(1,lotId,shift.receivedOn);
    await wait('#rq-submit',/^Confirm receipt$/);
    await el('#rq-arrival').fill('2026-12-22');
    await wait('#rq-date-help',/110 pending trucks.*Dec 22.*already unavailable/);
    console.log('PASS receipt preview · Dec 21 confirmed once · no repeated review for the same forecast date');
    await enter(1,lotId,late.receivedOn);
    await el('#rq-submit').click();
    await shot('#rq-warning','late-date');
    const accepted=live?page.waitForResponse(r=>r.url()===url.origin+ledger && r.request().method()==='POST'):null;
    await el('#rq-accept-date').click();
    await wait('#rq-feedback',/Recorded .*MONDAY-CHECK/);
    if(live){
      assert.equal((await accepted).status(),201);
      assert.deepEqual(writes.at(-1),[ledger,{...late,confirmReceivedOn:late.receivedOn,reviewedReceiptCount:5}]);
      const after=await queue();
      assert.equal(after.improving,0);
      assert.equal(after.assumedReceiptFloor,late.receivedOn);
      assert.equal(after.receipts.length,6);
      assert.equal((await post(ledger,late,200)).duplicate,true);
      assert.deepEqual(await queue(),after);
      observations.accepted={status:201,receipts:after.receipts.length,improving:after.improving,duplicate:200};
    }
    assert.deepEqual(errors,[]);
    console.log('PASS explicit late receipt accepted · no browser errors');
  } catch(e){
    await page.screenshot({path:path.join(out,'failure.png')}).catch(()=>{});
    console.error('Visible state',await Promise.all(['#recovery-visible','#recovery-order-status','#rq-feedback','#rq-status','#monday-call [data-scenario]'].map(s=>el(s).first().textContent({timeout:500}).catch(()=>''))));
    throw e;
  } finally {
    await fs.writeFile(path.join(out,'observations.json'),JSON.stringify(observations,null,2));
    await browser.close();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
