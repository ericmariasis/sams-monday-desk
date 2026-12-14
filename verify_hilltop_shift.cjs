// Disposable local --reader-review only. Saves both practice reports.
// node verify_hilltop_shift.cjs <local desk URL> [evidence directory] [--busy | --saved]
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const fs=require('node:fs/promises'),path=require('node:path');
async function run(){
  const url=new URL(process.argv[2]), out=process.argv[3], saved=process.argv.includes('--saved');
  assert.equal(url.origin,'http://127.0.0.1:'+url.port);
  assert.ok(['/warehouse','/'].includes(url.pathname));
  if(out)await fs.mkdir(out,{recursive:true});
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||undefined});
  const p=await browser.newPage({viewport:{width:1360,height:900}});
  const c=sel=>p.locator(sel), enter=async sel=>{await c(sel).focus();await p.keyboard.press('Enter')};
  const writes=[], errors=[]; let fail=false;
  const simulateBusy=process.argv.includes('--busy'),recovered=new Set(),busy=new Set();
  assert.ok(!simulateBusy || !saved);
  p.on('response',r=>{
    if(writes.length && r.status()===200 && r.url().endsWith('/ticket-impact'))recovered.add(writes.length);
  });
  p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(60000);
  await p.route(/^https?:/,r=>{
    const req=r.request(), key=new URL(req.url());
    if(key.origin!==url.origin){errors.push(key.origin);return r.abort()}
    if(req.method()==='POST' && !['/start','/study'].includes(key.pathname)){
      if(!key.pathname.endsWith('/crew-report')){errors.push(key.pathname);return r.abort()}
      writes.push(req.postDataJSON());
    }
    if(simulateBusy && writes.length && req.method()==='GET'){
      const part=key.pathname.split('/').pop(), step=writes.length+'-'+part;
      if(part==='monday-recheck' && !recovered.has(writes.length))errors.push('Overlapping inspection reads');
      if(['1-crew-report','1-ticket-impact','2-ticket-impact'].includes(step) && !busy.has(step)){
        busy.add(step);
        return r.fulfill({status:503,json:{error:'inspection_busy'}});
      }
    }
    if(fail && key.pathname.endsWith('/monday-recheck'))return r.fulfill({status:503,body:'{}'});
    return r.continue();
  });
  async function capture(label,selector){
    await c(selector).waitFor();
    for(const [width,height] of [[1360,900],[390,844],[320,770],[640,420]]){
      await p.setViewportSize({width,height});
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'page width at '+width);
      if(label==='opening'){
        const report=await c('.crew-evidence h4').boundingBox();
        assert.ok(report.y<height,'first report heading in view at '+width+' width');
        assert.doesNotMatch(await c('body').innerText(),/broken seal|1,529|10 gained|Call Evergreen/);
      }
      if(out)await p.screenshot({path:path.join(out,label+'-'+width+'.png'),fullPage:true});
    }
    await p.setViewportSize({width:1360,height:900});
  }
  try{
    await p.goto(url.href);
    if(url.pathname==='/')await p.getByRole('button',{name:'Try it',exact:true}).click();
    else {
      // The incoming handoff is asynchronous. A hidden link cannot receive focus.
      await c('#ht-enter').waitFor();
      await enter('#ht-enter');
    }
    const n=c('[data-crew-units]'),submit='[data-crew-submit]';
    if(!saved){
      await capture('opening','#ht-case [data-crew-report-id=precaution]');
      assert.match(await c('#ht-title').innerText(),/one bark pack short/);
      await enter('[data-bin="B01"]');
      assert.match(await c('#ht-label').innerText(),/21 days left.*1 day short/s);
      await enter('[data-bin="B02"]');
      assert.match(await c('#ht-label').innerText(),/39 days left.*22-day minimum.*on hold/s);
      for(const invalid of ['1','1531','-1','1.1','']){
        await n.fill(invalid);await enter(submit);
        assert.equal(await n.getAttribute('aria-invalid'),'true');assert.equal(writes.length,0);
      }
      await n.fill('1530');await n.press('Enter');
      await capture('crew','#ht-case [data-crew-report-id=counted]');
      const prompt='Will Hilltop’s December 19 order be ready to pick after this count?';
      const choices=p.getByRole('group',{name:prompt,exact:true});
      await choices.waitFor();
      assert.deepEqual(await choices.getByRole('button').allTextContents(),['Yes, ready to pick','No, still short']);
      assert.doesNotMatch(await c('#ht-case').innerText(),/Riverbend|both stores|both can ship/i);
      assert.equal(await c(submit).isDisabled(),true);
      await enter('[data-crew-predict=no]');
      assert.equal(await c('[data-crew-predict=no]').getAttribute('aria-pressed'),'true');
      await enter('[data-crew-predict=yes]');await n.fill('0');await enter(submit);
      assert.equal(await c('[data-crew-predict=no]').getAttribute('aria-pressed'),'false');
      assert.equal(await c('[data-crew-predict=yes]').getAttribute('aria-pressed'),'true');
      assert.equal(writes.length,1);
      await n.fill('1');await n.press('Enter');
    }
    await capture('outcome','#ht-outcome .ht-confirm');
    const result=await c('#ht-outcome').innerText();
    assert.match(result,/Count saved in IRIS · 1 held · 1,529 available.*Hilltop.*B02.*January 27.*Shipment unconfirmed.*Evergreen Grocers.*Dec 27.*Gingerbread.*needs 3.*only 2/s);
    assert.match(await c('#ht-score').innerText(),/82 → 91 of 200 ready.*10 gained · 1 lost/s);
    await enter('#ht-outcome [data-dispatch-order] button');
    await c('#tf-evidence').getByText(/No departure recorded/i).waitFor();
    await enter('#tf-done');
    await enter('.ht-ticket:not(.ht-loss) .ht-link');
    await c('#mr-detail h3').getByText(/Hilltop/).waitFor();
    assert.match(await c('#mr-detail').innerText(),/b3079987.*B02.*Jan 27/s);
    await enter('#mr-close');
    await p.waitForFunction(()=>document.activeElement.dataset.ticket?.endsWith('9987'));
    await enter('.ht-loss .ht-link');
    await c('#mr-detail h3').getByText(/Evergreen/).waitFor();
    await enter('#mr-detail .mr-trace summary');
    assert.equal(await c('#mr-detail .mr-jump').count(),9);
    await enter('#mr-close');
    await enter('#ht-log > summary');
    const log=await c('#ht-log').innerText();
    assert.match(log,/IRIS inspection ID.*6:45.*7:30/s);
    const uid=log.match(/IRIS inspection ID · ([a-f0-9-]+)/i)[1];
    await p.reload();await c('#ht-outcome .ht-confirm').waitFor();
    await enter('#ht-log > summary');assert.ok((await c('#ht-log').innerText()).includes(uid));
    await enter('#ht-full');await c('#mr-overview').waitFor();
    assert.match(await c('#mr-overview').innerText(),/91 ready/);
    assert.equal(await c('#inspection-quantity-challenge #crew-sheet').count(),1);
    await c('#monday-call').waitFor();
    await enter('#ht-enter');await c('#ht-outcome .ht-confirm').waitFor();
    fail=true;
    await enter('#ht-outcome [data-dispatch-order] button');
    await c('#tf-evidence').getByText('Dispatch unavailable',{exact:true}).waitFor();
    assert.doesNotMatch(await c('#tf-evidence').innerText(),/No departure recorded/i);
    await enter('#tf-done');
    await p.reload();await c('#ht-retry').waitFor();
    assert.equal(await c('#ht-outcome').isVisible(),false);
    fail=false;await enter('#ht-retry');
    await c('#ht-outcome .ht-confirm').waitFor();
    assert.deepEqual(writes,saved?[]:[{reportId:'precaution',heldUnits:1530},{reportId:'counted',heldUnits:1}]);
    if(simulateBusy){
      assert.deepEqual([...busy],['1-crew-report','1-ticket-impact','2-ticket-impact']);
      assert.deepEqual([...recovered],[1,2]);
      console.log('PASS · three busy reads recovered automatically, both comparisons waited for ticket impact');
    }
    assert.deepEqual(errors,[]);
    console.log('PASS · Hilltop, dispatch, Evergreen trace, full desk return, same inspection after reload, failed reads, four widths · saves',writes.length);
  }catch(e){
    if(out)await p.screenshot({path:path.join(out,'failure.png')});
    console.error('Page excerpt:',(await c('body').innerText()).slice(0,390));
    throw e;
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
