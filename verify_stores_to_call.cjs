// node verify_stores_to_call.cjs <offline HTML or loopback /warehouse> [screenshot folder]
// In live mode the outgoing shift must already have saved B01 Can ship and B02 Hold.
// Live browser traffic is restricted to read-only requests to that local origin.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const b01='a19888ce-e9a9-4f0a-8783-a5829e81bd03';
const b02='bc683e3b-468c-4cfb-856b-35bcf96d5adb';
// Independently observed in the saved December 11 fixture using the IRIS shipping board.
const expected=[
  ['2026-12-19','Hilltop General Store','3760cbee-dbec-426d-b4cf-cfc5b3079987'],
  ['2026-12-19','Riverbend Pharmacy','5ee33ea8-8903-4e61-adf3-0bf496fd4991'],
  ['2026-12-20','Riverbend Pharmacy','952ac20e-b38a-42e7-b55b-53965b04a23e'],
  ['2026-12-21','Corner Pantry','c3c19dbb-4a0c-400b-969d-f3d26234c138'],
  ['2026-12-22','Giftly Online','70f9eb4f-19d8-4b8b-9276-5d42c2a2f53f'],
  ['2026-12-23','Northpoint Foods','bb7cbb4d-c763-4255-9a92-600acf976935'],
  ['2026-12-24','Hilltop General Store','acae8c74-591d-42b8-9944-dbdf97470e04'],
  ['2026-12-25','Evergreen Grocers','72578952-4f23-415e-bcbc-4cef7f837de8'],
  ['2026-12-25','Lakeview Supermarket','15de9d9c-1819-41fc-b581-713bf4e67bf8'],
  ['2026-12-27','Hearthside Gifts','9b68eb0d-76a4-4415-98f7-c99cc63ff0d1'],
];
const dates=[...new Set(expected.map(([day])=>day))];
const issueText='Open inspection and shift handoff';
const issueHelp='Check the bins and mark each lot for the next shift.';
const qRow=id=>'[data-inspection-lot="'+id+'"]';
const qGroup=day=>'[data-call-date="'+day+'"]';
const qOrder=id=>'[data-call-order="'+id+'"]';
const qLink=id=>'a[data-call-ticket="'+id+'"]';
const verdict=(p,id)=>p.locator(qRow(id)).locator('[data-verdict]');
const shortage=/1\s*(?:×|x)\s*Peppermint Bark \(8 oz\)/i;

async function run() {
  const input=process.argv[2], out=process.argv[3] && path.resolve(process.argv[3]);
  if (!input) throw Error('Supply the prepared loopback desk URL or offline walkthrough path.');
  const live=/^https?:/i.test(input);
  const target=live?new URL(input):pathToFileURL(path.resolve(input));
  if (live && (target.protocol!=='http:' || !['localhost','127.0.0.1','[::1]'].includes(target.hostname) || target.username || target.password))
    throw Error('Use the local warehouse desk.');
  if (out) await fs.mkdir(out,{recursive:true});
  const variant=live?'iris':'offline', errors=[], reads=new Set();
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH || undefined});
  try {
    for (const [device,width,height] of [['desktop',1360,900],['phone',390,844]]) {
      const context=await browser.newContext({viewport:{width,height},serviceWorkers:'block'});
      await context.route(/^https?:\/\//i, route=>{
        const req=route.request(), u=new URL(req.url());
        if (live && u.origin===target.origin && ['GET','HEAD'].includes(req.method())) {
          reads.add(u.pathname);
          return route.continue();
        }
        errors.push('Unexpected request '+req.method()+' '+u.origin+u.pathname);
        return route.abort();
      });
      const p=await context.newPage();
      p.on('pageerror', e=>errors.push(e.message));
      p.setDefaultTimeout(12000);
      await p.goto(target.href);
      await p.getByRole('heading',{name:'Check the dock log first',exact:true}).waitFor();
      const entry=p.locator('#monday-inspect');
      const issue=entry.getByLabel(issueText,{exact:true}).and(entry.locator('summary')), toggle=p.locator('[data-show-stores-to-call]');
      const calls=p.locator('[data-store-calls]'), tickets=p.locator('[data-show-ticket-impact]');
      const count=p.locator('[data-impact-count]');
      const states=async()=>[await verdict(p,b01).innerText(),await verdict(p,b02).innerText()];
      const checkExpanded=async(el,value)=>assert.equal(await el.getAttribute('aria-expanded'),String(value));
      const setOffline=async(id,decision)=>{
        if (live) throw Error('Refusing to change a live lot');
        await p.locator(qRow(id)).getByRole('button',{name:decision,exact:true}).click();
        await verdict(p,id).filter({hasText:new RegExp('^'+decision+'$')}).waitFor();
      };
      const noCalls=async()=>{
        await calls.getByText(/No orders became short/i).waitFor();
        assert.equal(await calls.locator('[data-call-ticket]').count(),0);
      };
      await entry.locator('[data-answer]').waitFor();
      await p.locator('#monday-inspect[data-ready="true"]').waitFor();
      await issue.getByText(issueText,{exact:true}).waitFor();
      await issue.getByText(issueHelp,{exact:true}).waitFor();
      assert.equal(await issue.evaluate(el=>el.parentElement.open),false,'Handoff should start closed');
      assert.equal(await issue.evaluate(el=>(el.getAttribute('aria-describedby') || '').trim().split(/\s+/)
        .map(id=>document.getElementById(id)?.textContent.trim() || '').join(' ')),issueHelp,'Accessible handoff description');
      if (out) {
        await issue.scrollIntoViewIfNeeded();
        await p.screenshot({path:path.join(out,variant+'-inspection-entry-'+device+'.png')});
      }
      await issue.focus(); await p.keyboard.press('Enter');
      assert.equal(await issue.evaluate(el=>el.parentElement.open),true,'Enter opens the handoff');
      await verdict(p,b02).waitFor();
      assert.equal(await toggle.innerText(),'Stores to call');
      await checkExpanded(toggle,false);
      await checkExpanded(tickets,false);
      await toggle.focus(); await p.keyboard.press('Enter');
      await checkExpanded(toggle,true);
      if (!live) {
        assert.deepEqual(await states(),['Awaiting inspection','Awaiting inspection']);
        await noCalls();
        await setOffline(b02,'Can ship');
        await setOffline(b01,'Hold');
        await noCalls();
        await tickets.click();
        await count.filter({hasText:/20 of 200 tickets changed/}).waitFor();
        await tickets.click();
        await setOffline(b01,'Can ship');
        await setOffline(b02,'Hold');
      }
      assert.deepEqual(await states(),['Can ship','Hold']);
      await calls.locator(qLink(expected[0][2])).waitFor();
      await checkExpanded(tickets,false);
      assert.deepEqual(await calls.locator('[data-call-date]').evaluateAll(nodes=>nodes.map(n=>n.dataset.callDate)),dates);
      assert.deepEqual(await calls.locator('a[data-call-ticket]').evaluateAll(nodes=>nodes.map(n=>n.dataset.callTicket)),expected.map(t=>t[2]));
      for (const [day,customer,id] of expected) {
        const group=calls.locator(qGroup(day));
        assert.match(await group.getByRole('heading').first().innerText(),new RegExp('Dec(?:ember)?\\s+'+Number(day.slice(-2))+'\\b','i'));
        const row=group.locator(qOrder(id));
        assert.ok((await row.innerText()).includes(customer),'Wrong store for '+id);
        assert.match(await row.innerText(),shortage);
        assert.equal(await row.getByRole('link',{name:new RegExp(customer)}).getAttribute('data-call-ticket'),id);
      }
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Horizontal overflow at '+width+'px');
      if (out) {
        // Show the list as a reader sees it before navigating into an individual ticket.
        await calls.evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));
        await p.screenshot({path:path.join(out,variant+'-stores-to-call-'+device+'.png')});
      }
      for (const [,customer,id] of expected.slice(0,2)) {
        const link=calls.locator(qLink(id));
        await link.focus(); await p.keyboard.press('Enter');
        await checkExpanded(tickets,true);
        const selected=p.locator('[data-selected-ticket][data-order-id="'+id+'"]');
        await selected.waitFor();
        assert.equal(await p.locator('[data-changed-tickets] select').inputValue(),id);
        assert.ok((await selected.innerText()).includes(id));
        assert.match(await selected.innerText(),/Dec(?:ember)? 19/);
        assert.equal(await selected.evaluate(el=>el===document.activeElement),true,'Ticket focus for '+customer);
        const before=await selected.locator('[data-before]').innerText(), after=await selected.locator('[data-after]').innerText();
        assert.match(before,/Can ship/); assert.match(before,shortage); assert.ok(before.includes(b02));
        assert.match(after,/Order short/); assert.match(after,shortage);
        await count.filter({hasText:/14 of 200 tickets changed/}).waitFor();
        assert.match(await count.innerText(),/92 before, 82 now/);
        if (out && device==='desktop') {
          // Preserve the ticket identity and the top of both sides, including the shortage.
          await selected.evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
          await p.screenshot({path:path.join(out,variant+'-'+customer.split(' ')[0].toLowerCase()+'-shortage.png')});
        }
        await selected.getByRole('link',{name:'Back to stores to call'}).focus();
        await p.keyboard.press('Enter');
        assert.equal(await link.evaluate(el=>el===document.activeElement),true,'Returned to the original call for '+customer);
      }
      // Reload the issue through its regular reader flow and check both saved decisions.
      await p.reload();
      await issue.click();
      await verdict(p,b02).waitFor();
      assert.deepEqual(await states(),['Can ship','Hold']);
      await context.close();
      console.log(variant+' '+device+': "'+issueText+'" and "'+issueHelp+'" visible while closed. Enter opened the handoff. 10 newly short orders in 8 date groups, 14 changed out of 200; Hilltop and Riverbend share Dec 19. Both links opened their exact original and current ticket by keyboard. B01 Can ship and B02 Hold survived reopening.');
    }
    assert.deepEqual(errors,[]);
    if (live) {
      assert.ok([...reads].some(p=>p.endsWith('/ticket-impact')),'Expected the live IRIS ticket comparison');
      assert.ok([...reads].some(p=>p.endsWith('/lots')),'Expected the live saved lot decisions');
    }
    console.log(live?'PASS: read-only live browser; zero external requests or writes.':'PASS: fresh offline browser; zero external requests, empty list with both zero and 20 changed tickets.');
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
